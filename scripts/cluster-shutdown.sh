#!/usr/bin/env bash
set -euo pipefail

# Safely quiesce and shut down the 3-node nlab k3s cluster before physical
# relocation so Longhorn volumes detach cleanly, PostgreSQL (CloudNativePG)
# preserves all strict-local PVCs via hibernation, and etcd maintains quorum
# until all three NixOS nodes power off together.
#
# Shut down the Synology DS412+ NAS (192.168.1.110) LAST after all nodes are off.

# --- Constants (overridable via environment) ---
VIP_IP="${K8S_VIP:-192.168.1.121}"
API_PORT="${K8S_API_PORT:-6443}"
NAS_IP="${NAS_IP:-192.168.1.110}"
SSH_USER="${SSH_USER:-naguiar}"

EXPECTED_NODES=(
  "homelab-0:192.168.1.100"
  "homelab-1:192.168.1.101"
  "homelab-2:192.168.1.102"
)
# Power off nodes back-to-back, ending with homelab-0 (primary etcd snapshot host).
POWEROFF_ORDER=(
  "homelab-2:192.168.1.102"
  "homelab-1:192.168.1.101"
  "homelab-0:192.168.1.100"
)

STATE_FILE="${XDG_STATE_HOME:-$HOME/.local/state}/nlab/cluster-shutdown-replicas.tsv"

# Core infrastructure namespaces kept running until workloads and databases are quiescent.
PROTECTED_NAMESPACES=(
  "kube-system"
  "kube-public"
  "kube-node-lease"
  "default"
  "longhorn-system"
  "nfs-subdir-system"
  "cloudnative-pg"
  "argocd"
  "metallb-system"
  "cert-manager-system"
  "traefik-system"
  "reflector-system"
  "reloader-system"
  "tailscale"
  "cloudflare"
)

# --- CLI Options ---
DRY_RUN=false
AUTO_YES=false
FORCE_POWEROFF=false
SKIP_BACKUP=false
SKIP_ETCD_SNAPSHOT=false
SKIP_POWEROFF=false
K8S_SERVER=""
WAIT_TIMEOUT=300
RESOLVED_SERVER=""

usage() {
  cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Safely quiesce workloads, hibernate CloudNativePG PostgreSQL, detach Longhorn
volumes, snapshot etcd, and power off the 3 NixOS k3s nodes before moving hardware.

Options:
  --dry-run               Print planned mutating actions without executing them
  -y, --yes               Auto-confirm prompts (still prompts before poweroff unless --force-poweroff)
  --force-poweroff        Allow -y/--yes to also skip the final node poweroff confirmation
  --skip-backup           Skip the on-demand CloudNativePG backup to NAS
  --skip-etcd-snapshot    Skip saving a k3s etcd snapshot on homelab-0
  --skip-poweroff         Stop after detaching Longhorn volumes and saving etcd snapshot
  --state-file <path>     Path to store original replica counts (default: ${STATE_FILE})
  --ssh-user <user>       SSH username for NixOS nodes (default: ${SSH_USER})
  --server <url>          Override Kubernetes API server URL
  --wait-timeout <sec>    Timeout in seconds for wait loops (default: ${WAIT_TIMEOUT})
  -h, --help              Show this help message and exit

Shutdown sequence:
  1. Pre-flight checks (nodes, Longhorn volumes/backups, active jobs, PostgreSQL)
  2. Trigger on-demand CNPG VolumeSnapshot backup to Synology NAS (${NAS_IP})
  3. Pause ArgoCD application-controller (prevents self-heal)
  4. Save non-zero replica counts and scale down apps & monitoring (keeping pihole-system for step 6)
  5. Hibernate CloudNativePG Cluster/postgres (cnpg.io/hibernation=on)
  6. Scale down pihole-system last (all kubectl calls bypass DNS via ${VIP_IP}:${API_PORT})
  7. Verify all Longhorn volumes are detached & save an etcd snapshot on homelab-0
  8. Power off homelab-2, homelab-1, homelab-0 together (then power off NAS manually!)

Examples:
  $(basename "$0") --dry-run
  $(basename "$0") --skip-poweroff
  $(basename "$0") --yes
EOF
}

log_step() {
  printf '\n\033[1;34m==> %s\033[0m\n' "$*"
}

log_info() {
  printf '[INFO] %s\n' "$*"
}

log_warn() {
  printf '\033[1;33m[WARN]\033[0m %s\n' "$*" >&2
}

log_error() {
  printf '\033[1;31m[ERROR]\033[0m %s\n' "$*" >&2
}

confirm() {
  local prompt="$1"
  if [[ "${AUTO_YES}" == "true" || "${DRY_RUN}" == "true" ]]; then
    return 0
  fi
  local reply=""
  read -r -p "${prompt} [y/N] " reply
  [[ "${reply}" =~ ^[Yy]([Ee][Ss])?$ ]]
}

confirm_poweroff() {
  local prompt="$1"
  if [[ "${DRY_RUN}" == "true" ]]; then
    return 0
  fi
  if [[ "${AUTO_YES}" == "true" && "${FORCE_POWEROFF}" == "true" ]]; then
    return 0
  fi
  local reply=""
  read -r -p "${prompt} [y/N] " reply
  [[ "${reply}" =~ ^[Yy]([Ee][Ss])?$ ]]
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --dry-run)
        DRY_RUN=true
        shift
        ;;
      -y|--yes)
        AUTO_YES=true
        shift
        ;;
      --force-poweroff)
        FORCE_POWEROFF=true
        shift
        ;;
      --skip-backup)
        SKIP_BACKUP=true
        shift
        ;;
      --skip-etcd-snapshot)
        SKIP_ETCD_SNAPSHOT=true
        shift
        ;;
      --skip-poweroff)
        SKIP_POWEROFF=true
        shift
        ;;
      --state-file)
        [[ $# -ge 2 ]] || { log_error "--state-file requires a path argument"; exit 1; }
        STATE_FILE="$2"
        shift 2
        ;;
      --ssh-user)
        [[ $# -ge 2 ]] || { log_error "--ssh-user requires a username argument"; exit 1; }
        SSH_USER="$2"
        shift 2
        ;;
      --server)
        [[ $# -ge 2 ]] || { log_error "--server requires a URL argument"; exit 1; }
        K8S_SERVER="$2"
        shift 2
        ;;
      --wait-timeout)
        [[ $# -ge 2 ]] || { log_error "--wait-timeout requires a seconds argument"; exit 1; }
        if ! [[ "$2" =~ ^[0-9]+$ ]] || [[ "$2" -le 0 ]]; then
          log_error "--wait-timeout must be a positive integer"
          exit 1
        fi
        WAIT_TIMEOUT="$2"
        shift 2
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        log_error "Unknown option: $1"
        usage >&2
        exit 1
        ;;
    esac
  done
}

check_dependencies() {
  local missing=()
  local cmd
  for cmd in kubectl awk ssh ping; do
    if ! command -v "${cmd}" >/dev/null 2>&1; then
      missing+=("${cmd}")
    fi
  done
  if [[ ${#missing[@]} -gt 0 ]]; then
    log_error "Missing required command(s): ${missing[*]}"
    exit 1
  fi
}

resolve_k8s_server() {
  if [[ -n "${K8S_SERVER}" ]]; then
    RESOLVED_SERVER="${K8S_SERVER}"
    log_info "Using explicit Kubernetes API server: ${RESOLVED_SERVER}"
    return 0
  fi

  local current_server=""
  current_server=$(kubectl config view --minify -o jsonpath='{.clusters[0].cluster.server}' 2>/dev/null || true)
  if [[ -z "${current_server}" ]]; then
    log_warn "Could not read kubeconfig server URL; falling back to https://${VIP_IP}:${API_PORT}"
    RESOLVED_SERVER="https://${VIP_IP}:${API_PORT}"
    return 0
  fi

  local host_port="${current_server#https://}"
  host_port="${host_port#http://}"
  host_port="${host_port%%/*}"
  local host="${host_port%%:*}"

  if [[ "${host}" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
    RESOLVED_SERVER=""
    log_info "Using kubeconfig IP API endpoint: ${current_server}"
  else
    RESOLVED_SERVER="https://${VIP_IP}:${API_PORT}"
    log_info "Kubeconfig uses hostname (${current_server}); bypassing Pi-hole DNS via --server=${RESOLVED_SERVER}"
  fi
}

kctl() {
  if [[ -n "${RESOLVED_SERVER}" ]]; then
    kubectl --server="${RESOLVED_SERVER}" "$@"
  else
    kubectl "$@"
  fi
}

run_mutating_kctl() {
  if [[ "${DRY_RUN}" == "true" ]]; then
    if [[ -n "${RESOLVED_SERVER}" ]]; then
      log_info "[DRY-RUN] kubectl --server=${RESOLVED_SERVER} $*"
    else
      log_info "[DRY-RUN] kubectl $*"
    fi
    return 0
  fi
  kctl "$@"
}

is_protected_ns() {
  local target="$1"
  local ns
  for ns in "${PROTECTED_NAMESPACES[@]}"; do
    if [[ "${ns}" == "${target}" ]]; then
      return 0
    fi
  done
  return 1
}

record_namespace_replicas() {
  local ns="$1"
  local raw=""
  raw=$(kctl get deploy,sts -n "${ns}" \
    -o jsonpath='{range .items[*]}{.metadata.namespace}{"\t"}{.kind}/{.metadata.name}{"\t"}{.spec.replicas}{"\n"}{end}' 2>/dev/null || true)

  if [[ -z "${raw}" ]]; then
    return 0
  fi

  local formatted=""
  formatted=$(printf '%s\n' "${raw}" | awk -F'\t' '
    NF >= 3 && $3 ~ /^[0-9]+$/ && ($3 + 0) > 0 {
      kind_name = $2
      slash = index(kind_name, "/")
      if (slash > 0) {
        kind = tolower(substr(kind_name, 1, slash - 1))
        name = substr(kind_name, slash + 1)
        printf "%s\t%s/%s\t%s\n", $1, kind, name, $3
      }
    }
  ')

  if [[ -z "${formatted}" ]]; then
    return 0
  fi

  if [[ "${DRY_RUN}" == "true" ]]; then
    log_info "[DRY-RUN] Would record non-zero replicas for ${ns} into ${STATE_FILE}:"
    printf '%s\n' "${formatted}" | sed 's/^/  /'
    return 0
  fi

  mkdir -p "$(dirname "${STATE_FILE}")"
  touch "${STATE_FILE}"

  # Preserve previously captured non-zero replica counts if re-running after a partial shutdown.
  local row_ns row_wl row_rep existing
  while IFS=$'\t' read -r row_ns row_wl row_rep; do
    [[ -n "${row_ns}" ]] || continue
    existing=$(awk -F'\t' -v ns="${row_ns}" -v wl="${row_wl}" '$1 == ns && $2 == wl { found=1 } END { print (found ? 1 : 0) }' "${STATE_FILE}")
    if [[ "${existing}" == "0" ]]; then
      printf '%s\t%s\t%s\n' "${row_ns}" "${row_wl}" "${row_rep}" >> "${STATE_FILE}"
      log_info "Saved state: ${row_ns} ${row_wl} replicas=${row_rep}"
    else
      log_info "Keeping existing saved state for ${row_ns} ${row_wl}"
    fi
  done <<< "${formatted}"
}

wait_for_no_pods() {
  local ns="$1"
  local selector="$2"
  local exclude_daemonset="$3"
  local timeout="$4"

  if [[ "${DRY_RUN}" == "true" ]]; then
    log_info "[DRY-RUN] Would wait up to ${timeout}s for pods in namespace '${ns}'${selector:+ (-l ${selector})} to terminate"
    return 0
  fi

  local elapsed=0
  local remaining=0
  local raw=""
  while true; do
    if [[ -n "${selector}" ]]; then
      raw=$(kctl get pods -n "${ns}" -l "${selector}" --no-headers \
        -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{range .metadata.ownerReferences}{.kind}{","}{end}{"\n"}{end}' 2>/dev/null || true)
    else
      raw=$(kctl get pods -n "${ns}" --no-headers \
        -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{range .metadata.ownerReferences}{.kind}{","}{end}{"\n"}{end}' 2>/dev/null || true)
    fi

    if [[ -z "${raw}" ]]; then
      remaining=0
    elif [[ "${exclude_daemonset}" == "true" ]]; then
      remaining=$(printf '%s\n' "${raw}" | awk -F'\t' '$1 != "" && $2 !~ /DaemonSet/ { c++ } END { print c + 0 }')
    else
      remaining=$(printf '%s\n' "${raw}" | awk -F'\t' '$1 != "" { c++ } END { print c + 0 }')
    fi

    if [[ "${remaining}" -eq 0 ]]; then
      return 0
    fi

    if [[ "${elapsed}" -ge "${timeout}" ]]; then
      log_warn "Timed out after ${timeout}s waiting for ${remaining} pod(s) in '${ns}' to terminate"
      return 1
    fi

    log_info "Waiting for ${remaining} pod(s) in '${ns}' to terminate (${elapsed}/${timeout}s)..."
    sleep 5
    elapsed=$((elapsed + 5))
  done
}

# --- Main Steps ---

step_preflight() {
  log_step "Step 1/8: Pre-flight checks"
  log_info "Relocation reminders:"
  log_info "  - Mark each PC hostname and active NIC port (enp2s0) before unplugging."
  log_info "  - Avoid running during 01:00-06:00 UTC Longhorn / 05:30 UTC CNPG backup windows."
  log_info "  - Synology NAS (${NAS_IP}) MUST remain on until all 3 PCs are powered off."

  log_info "Checking node readiness..."
  kctl get nodes -o wide

  local not_ready=0
  local entry node_name
  for entry in "${EXPECTED_NODES[@]}"; do
    node_name="${entry%%:*}"
    local status=""
    status=$(kctl get node "${node_name}" -o jsonpath='{range .status.conditions[?(@.type=="Ready")]}{.status}{end}' 2>/dev/null || true)
    if [[ "${status}" != "True" ]]; then
      log_warn "Expected node '${node_name}' is not Ready (status='${status:-missing}')"
      not_ready=$((not_ready + 1))
    fi
  done
  if [[ "${not_ready}" -gt 0 ]]; then
    confirm "Not all 3 nodes are Ready. Continue anyway?" || exit 1
  fi

  log_info "Checking Longhorn volumes and active backups..."
  local unhealthy_vols=""
  unhealthy_vols=$(kctl get volumes.longhorn.io -n longhorn-system \
    -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.state}{"\t"}{.status.robustness}{"\n"}{end}' 2>/dev/null \
    | awk -F'\t' '$3 == "degraded" || $3 == "faulted" { print }' || true)
  if [[ -n "${unhealthy_vols}" ]]; then
    log_warn "Degraded or faulted Longhorn volumes detected:"
    printf '%s\n' "${unhealthy_vols}" >&2
    confirm "Longhorn volumes are not all healthy. Continue anyway?" || exit 1
  fi

  local active_backups=""
  active_backups=$(kctl get backups.longhorn.io -n longhorn-system \
    -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.state}{"\n"}{end}' 2>/dev/null \
    | awk -F'\t' 'tolower($2) == "inprogress" || tolower($2) == "in_progress" { print }' || true)
  if [[ -n "${active_backups}" ]]; then
    log_warn "Longhorn backup(s) currently in progress:"
    printf '%s\n' "${active_backups}" >&2
    confirm "Wait for Longhorn backups before shutting down! Continue anyway?" || exit 1
  fi

  log_info "Checking active Jobs across application namespaces..."
  local active_jobs=""
  local all_ns
  all_ns=$(kctl get ns -o jsonpath='{.items[*].metadata.name}' 2>/dev/null || true)
  local ns jobs_out
  for ns in ${all_ns}; do
    if is_protected_ns "${ns}"; then
      continue
    fi
    jobs_out=$(kctl get pods -n "${ns}" \
      -o jsonpath='{range .items[*]}{.metadata.namespace}{"\t"}{.metadata.name}{"\t"}{.status.phase}{"\t"}{range .metadata.ownerReferences}{.kind}{","}{end}{"\n"}{end}' 2>/dev/null \
      | awk -F'\t' '$4 ~ /Job/ && ($3 == "Running" || $3 == "Pending") { print $1 "/" $2 " (" $3 ")" }' || true)
    if [[ -n "${jobs_out}" ]]; then
      active_jobs+="${jobs_out}"$'\n'
    fi
  done
  if [[ -n "${active_jobs}" ]]; then
    log_warn "Active Job pod(s) found:"
    printf '%s' "${active_jobs}" >&2
    confirm "Active Jobs are running. Continue anyway?" || exit 1
  fi

  log_info "Checking CloudNativePG Cluster/postgres..."
  kctl get cluster postgres -n cloudnative-pg -o wide
}

step_backup_postgres() {
  log_step "Step 2/8: On-demand CloudNativePG backup to NAS (${NAS_IP})"
  if [[ "${SKIP_BACKUP}" == "true" ]]; then
    log_info "Skipping on-demand CNPG backup (--skip-backup)."
    return 0
  fi

  local hibernation=""
  hibernation=$(kctl get cluster postgres -n cloudnative-pg -o jsonpath='{.metadata.annotations.cnpg\.io/hibernation}' 2>/dev/null || true)
  if [[ "${hibernation}" == "on" ]]; then
    log_info "Cluster/postgres is already hibernated; skipping on-demand backup."
    return 0
  fi

  if ! confirm "Trigger an on-demand CNPG VolumeSnapshot backup of postgres to Synology NAS?"; then
    log_info "Skipping backup at user request."
    return 0
  fi

  local backup_name="postgres-pre-move-$(date +%Y%m%d-%H%M)"
  if [[ "${DRY_RUN}" == "true" ]]; then
    log_info "[DRY-RUN] Would apply Backup/${backup_name} in namespace cloudnative-pg and wait for completion"
    return 0
  fi

  kctl apply -f - <<EOF
apiVersion: postgresql.cnpg.io/v1
kind: Backup
metadata:
  name: ${backup_name}
  namespace: cloudnative-pg
spec:
  cluster:
    name: postgres
  method: volumeSnapshot
  online: false
  target: prefer-standby
EOF

  log_info "Waiting for Backup/${backup_name} to complete (timeout ${WAIT_TIMEOUT}s)..."
  kctl wait --for=jsonpath='{.status.phase}'=completed "backup.postgresql.cnpg.io/${backup_name}" \
    -n cloudnative-pg --timeout="${WAIT_TIMEOUT}s"
  log_info "Backup/${backup_name} completed."
}

step_pause_argocd() {
  log_step "Step 3/8: Pause ArgoCD reconciliation"
  if ! confirm "Scale ArgoCD application-controller to 0 to disable self-heal during shutdown?"; then
    log_error "Cannot safely scale workloads down while ArgoCD self-heal is active."
    exit 1
  fi

  run_mutating_kctl scale statefulset -n argocd -l app.kubernetes.io/component=application-controller --replicas=0
  wait_for_no_pods "argocd" "app.kubernetes.io/component=application-controller" "false" "${WAIT_TIMEOUT}"
  log_info "ArgoCD application-controller stopped."
}

step_scale_down_workloads() {
  log_step "Step 4/8: Save replica counts and scale down apps & monitoring"

  local all_ns=""
  all_ns=$(kctl get ns -o jsonpath='{.items[*].metadata.name}')

  local target_namespaces=()
  local has_pihole=false
  local has_monitoring=false
  local ns
  for ns in ${all_ns}; do
    if is_protected_ns "${ns}"; then
      continue
    fi
    target_namespaces+=("${ns}")
    if [[ "${ns}" == "pihole-system" ]]; then
      has_pihole=true
    elif [[ "${ns}" == "monitoring" ]]; then
      has_monitoring=true
    fi
  done

  log_info "Recording non-zero Deployment/StatefulSet replicas to ${STATE_FILE}..."
  for ns in "${target_namespaces[@]}"; do
    record_namespace_replicas "${ns}"
  done

  if ! confirm "Scale down monitoring and all non-infrastructure apps (pihole-system waits until Step 6)?"; then
    log_error "Aborted before scaling down workloads."
    exit 1
  fi

  # Stop VictoriaMetrics operator first so it does not recreate vmsingle/vmalertmanager/vmagent.
  if [[ "${has_monitoring}" == "true" ]]; then
    log_info "Stopping victoria-metrics-operator first..."
    run_mutating_kctl scale deploy -n monitoring -l app.kubernetes.io/name=victoria-metrics-operator --replicas=0
    wait_for_no_pods "monitoring" "app.kubernetes.io/name=victoria-metrics-operator" "false" "${WAIT_TIMEOUT}"
  fi

  local scale_namespaces=()
  for ns in "${target_namespaces[@]}"; do
    if [[ "${ns}" == "pihole-system" ]]; then
      continue
    fi
    scale_namespaces+=("${ns}")
    log_info "Scaling Deployments and StatefulSets in '${ns}' to 0..."
    run_mutating_kctl scale deploy,sts --all -n "${ns}" --replicas=0
  done

  for ns in "${scale_namespaces[@]}"; do
    wait_for_no_pods "${ns}" "" "true" "${WAIT_TIMEOUT}" || confirm "Continue despite remaining pods in '${ns}'?" || exit 1
  done

  if [[ "${has_pihole}" == "true" ]]; then
    log_info "pihole-system kept online for now; it will be scaled down in Step 6."
  fi
}

step_hibernate_postgres() {
  log_step "Step 5/8: Gracefully hibernate CloudNativePG Cluster/postgres"
  if ! confirm "Annotate Cluster/postgres with cnpg.io/hibernation=on (preserves all 3 PVCs)?"; then
    log_error "Aborted before hibernating PostgreSQL."
    exit 1
  fi

  run_mutating_kctl annotate cluster postgres -n cloudnative-pg --overwrite cnpg.io/hibernation=on
  wait_for_no_pods "cloudnative-pg" "cnpg.io/cluster=postgres" "false" "${WAIT_TIMEOUT}"

  log_info "PostgreSQL pods terminated; confirming PVCs remain Bound:"
  kctl get pvc -n cloudnative-pg
}

step_stop_pihole() {
  log_step "Step 6/8: Scale down pihole-system (last workload)"
  if ! kctl get ns pihole-system >/dev/null 2>&1; then
    log_info "Namespace pihole-system not present; skipping."
    return 0
  fi

  if ! confirm "Scale pihole-system to 0? (LAN DNS on 192.168.1.249/250 will pause until startup)"; then
    log_warn "Leaving pihole-system scaled as-is; its Longhorn volumes may remain attached."
    return 0
  fi

  run_mutating_kctl scale deploy,sts --all -n pihole-system --replicas=0
  wait_for_no_pods "pihole-system" "" "true" "${WAIT_TIMEOUT}" || confirm "Continue despite remaining pods in pihole-system?" || exit 1
}

step_verify_detached_and_etcd() {
  log_step "Step 7/8: Verify Longhorn volumes detached & save etcd snapshot"

  if [[ "${DRY_RUN}" == "true" ]]; then
    log_info "[DRY-RUN] Would poll volumes.longhorn.io until all volumes are detached"
  else
    local elapsed=0
    local attached=""
    while true; do
      attached=$(kctl get volumes.longhorn.io -n longhorn-system \
        -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.kubernetesStatus.namespace}{"\t"}{.status.kubernetesStatus.pvcName}{"\t"}{.status.state}{"\n"}{end}' 2>/dev/null \
        | awk -F'\t' '$1 != "" && $4 != "detached" { print }' || true)

      if [[ -z "${attached}" ]]; then
        log_info "All Longhorn volumes are detached."
        break
      fi

      if [[ "${elapsed}" -ge "${WAIT_TIMEOUT}" ]]; then
        log_warn "The following Longhorn volume(s) did not reach 'detached' within ${WAIT_TIMEOUT}s:"
        printf '%s\n' "${attached}" >&2
        confirm "Proceed despite non-detached Longhorn volume(s)?" || exit 1
        break
      fi

      log_info "Waiting for Longhorn volume(s) to detach (${elapsed}/${WAIT_TIMEOUT}s)..."
      sleep 5
      elapsed=$((elapsed + 5))
    done
  fi

  if [[ "${SKIP_ETCD_SNAPSHOT}" == "true" ]]; then
    log_info "Skipping k3s etcd snapshot (--skip-etcd-snapshot)."
    return 0
  fi

  local snap_name="pre-move-$(date +%Y%m%d-%H%M)"
  local primary_ip="192.168.1.100"
  if [[ "${DRY_RUN}" == "true" ]]; then
    log_info "[DRY-RUN] ssh -t ${SSH_USER}@${primary_ip} sudo k3s etcd-snapshot save --name ${snap_name}"
  else
    log_info "Saving etcd snapshot '${snap_name}' on homelab-0 (${primary_ip}) (sudo password may be prompted)..."
    ssh -t "${SSH_USER}@${primary_ip}" "sudo k3s etcd-snapshot save --name ${snap_name}"
  fi
}

step_poweroff_nodes() {
  log_step "Step 8/8: Power off all 3 NixOS nodes together"
  if [[ "${SKIP_POWEROFF}" == "true" ]]; then
    log_info "Skipping OS poweroff (--skip-poweroff). Cluster workloads and Longhorn volumes are quiesced."
    return 0
  fi

  if ! confirm_poweroff "Power off homelab-2, homelab-1, and homelab-0 back-to-back now?"; then
    log_info "Poweroff skipped. Nodes remain online with quiesced workloads."
    return 0
  fi

  local entry node_name node_ip rc
  for entry in "${POWEROFF_ORDER[@]}"; do
    node_name="${entry%%:*}"
    node_ip="${entry##*:}"
    if [[ "${DRY_RUN}" == "true" ]]; then
      log_info "[DRY-RUN] ssh -t ${SSH_USER}@${node_ip} sudo poweroff  # (${node_name})"
    else
      log_info "Sending sudo poweroff to ${node_name} (${node_ip})..."
      rc=0
      ssh -t "${SSH_USER}@${node_ip}" "sudo poweroff" || rc=$?
      # SSH exits 255 when the remote host drops the socket mid-shutdown.
      if [[ "${rc}" -ne 0 && "${rc}" -ne 255 ]]; then
        log_warn "ssh to ${node_name} (${node_ip}) exited with status ${rc}"
      fi
    fi
  done

  if [[ "${DRY_RUN}" == "true" ]]; then
    return 0
  fi

  log_info "Waiting for all 3 nodes to stop responding to ping (up to 120s)..."
  local elapsed=0
  local still_up=0
  while [[ "${elapsed}" -lt 120 ]]; do
    still_up=0
    for entry in "${POWEROFF_ORDER[@]}"; do
      node_ip="${entry##*:}"
      if ping -c 1 -W 2 "${node_ip}" >/dev/null 2>&1; then
        still_up=$((still_up + 1))
      fi
    done
    if [[ "${still_up}" -eq 0 ]]; then
      log_info "All 3 NixOS nodes are unreachable (powered off)."
      return 0
    fi
    sleep 5
    elapsed=$((elapsed + 5))
  done

  log_warn "${still_up} node(s) still responded to ping after 120s; verify LEDs/fans are off before unplugging."
}

print_final_checklist() {
  log_step "Shutdown Complete — Final Physical Move Checklist"
  cat <<EOF
1. Confirm all 3 PCs (homelab-0/1/2) are completely powered off (fans/LEDs off).
2. Power off Synology NAS (${NAS_IP}) LAST via DSM UI -> Power Off (or power button beep).
3. Wait 30-60 seconds after NAS LEDs/fans stop for HDDs to spin down before lifting it.
4. Label each PC and tape/mark the active Ethernet port (enp2s0, NOT enp1s0).
5. After moving:
   - Power on router/switch + Synology NAS (${NAS_IP}) FIRST and wait until NFS is ready.
   - Power on homelab-0, homelab-1, homelab-2 TOGETHER (within ~15-30s) for etcd quorum.
   - Run: ./scripts/cluster-startup.sh
EOF
}

main() {
  parse_args "$@"
  check_dependencies
  resolve_k8s_server

  step_preflight
  step_backup_postgres
  step_pause_argocd
  step_scale_down_workloads
  step_hibernate_postgres
  step_stop_pihole
  step_verify_detached_and_etcd
  step_poweroff_nodes
  print_final_checklist
}

main "$@"
