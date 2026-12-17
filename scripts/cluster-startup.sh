#!/usr/bin/env bash
set -euo pipefail

# Safely verify and bring the 3-node nlab k3s cluster back online after a
# physical move (with Synology NAS 192.168.1.110 powered on FIRST and all 3
# NixOS nodes powered on TOGETHER for etcd quorum).

# --- Constants (overridable via environment) ---
VIP_IP="${K8S_VIP:-192.168.1.121}"
API_PORT="${K8S_API_PORT:-6443}"
NAS_IP="${NAS_IP:-192.168.1.110}"
HA_LAN_IP="${HA_LAN_IP:-192.168.1.231}"
PIHOLE_PRIMARY_IP="${PIHOLE_PRIMARY_IP:-192.168.1.250}"
PIHOLE_SECONDARY_IP="${PIHOLE_SECONDARY_IP:-192.168.1.249}"
TEST_DNS_HOST="${TEST_DNS_HOST:-argocd.local.naguiar.dev}"

EXPECTED_NODES=(
  "homelab-0"
  "homelab-1"
  "homelab-2"
)

STATE_FILE="${XDG_STATE_HOME:-$HOME/.local/state}/nlab/cluster-shutdown-replicas.tsv"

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
SKIP_NAS_CHECK=false
K8S_SERVER=""
WAIT_TIMEOUT=300
RESOLVED_SERVER=""

usage() {
  cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Verify NAS/NFS and k3s node health after power-on, un-hibernate CloudNativePG
PostgreSQL, restore saved workload replicas, and re-enable ArgoCD reconciliation.

Options:
  --dry-run               Print planned mutating actions without executing them
  -y, --yes               Auto-confirm prompts
  --state-file <path>     Path to saved replica counts (default: ${STATE_FILE})
  --server <url>          Override Kubernetes API server URL
  --skip-nas-check        Skip pre-flight Synology NAS (${NAS_IP}) ping/NFS check
  --wait-timeout <sec>    Timeout in seconds for wait loops (default: ${WAIT_TIMEOUT})
  -h, --help              Show this help message and exit

Startup sequence:
  1. Verify Synology NAS (${NAS_IP}) is online and serving NFS
  2. Verify k3s API, 3 NixOS nodes, kube-vip (enp2s0), CoreDNS, and nfs-subdir-system
  3. Verify Longhorn nodes and NAS BackupTarget availability
  4. Un-hibernate CloudNativePG Cluster/postgres and wait for 3/3 Ready instances
  5. Restore saved workload replicas (pihole-system first, then monitoring & apps)
  6. Re-enable ArgoCD application-controller
  7. Run post-startup pod, Longhorn, PostgreSQL, Pi-hole DNS, and Multus checks

Examples:
  $(basename "$0") --dry-run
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
      --state-file)
        [[ $# -ge 2 ]] || { log_error "--state-file requires a path argument"; exit 1; }
        STATE_FILE="$2"
        shift 2
        ;;
      --server)
        [[ $# -ge 2 ]] || { log_error "--server requires a URL argument"; exit 1; }
        K8S_SERVER="$2"
        shift 2
        ;;
      --skip-nas-check)
        SKIP_NAS_CHECK=true
        shift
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
  for cmd in kubectl awk ping; do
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

check_nfs_reachable() {
  if command -v showmount >/dev/null 2>&1; then
    showmount -e "${NAS_IP}" >/dev/null 2>&1
  else
    timeout 3 bash -c "exec 3<>/dev/tcp/${NAS_IP}/2049" >/dev/null 2>&1
  fi
}

# --- Main Steps ---

step_verify_nas() {
  log_step "Step 1/7: Verify Synology NAS (${NAS_IP}) & NFS reachability"
  if [[ "${SKIP_NAS_CHECK}" == "true" ]]; then
    log_info "Skipping NAS reachability check (--skip-nas-check)."
    return 0
  fi

  local elapsed=0
  while true; do
    if ping -c 1 -W 3 "${NAS_IP}" >/dev/null 2>&1 && check_nfs_reachable; then
      log_info "Synology NAS (${NAS_IP}) is online and serving NFS."
      return 0
    fi

    if [[ "${elapsed}" -ge "${WAIT_TIMEOUT}" ]]; then
      log_error "Synology NAS (${NAS_IP}) / NFS port 2049 is unreachable after ${WAIT_TIMEOUT}s."
      log_error "Ensure the NAS is powered on and booted before bringing cluster workloads online."
      exit 1
    fi

    log_info "Waiting for Synology NAS (${NAS_IP}) NFS service (${elapsed}/${WAIT_TIMEOUT}s)..."
    sleep 5
    elapsed=$((elapsed + 5))
  done
}

step_verify_nodes_and_core() {
  log_step "Step 2/7: Verify k3s API, 3 NixOS nodes, kube-vip, CoreDNS & NFS"

  local elapsed=0
  local ready_count=0
  local node_name status
  while true; do
    if kctl get nodes >/dev/null 2>&1; then
      ready_count=0
      for node_name in "${EXPECTED_NODES[@]}"; do
        status=$(kctl get node "${node_name}" -o jsonpath='{range .status.conditions[?(@.type=="Ready")]}{.status}{end}' 2>/dev/null || true)
        if [[ "${status}" == "True" ]]; then
          ready_count=$((ready_count + 1))
        fi
      done
      if [[ "${ready_count}" -eq "${#EXPECTED_NODES[@]}" ]]; then
        log_info "All 3 NixOS nodes (homelab-0, homelab-1, homelab-2) are Ready."
        break
      fi
    fi

    if [[ "${elapsed}" -ge "${WAIT_TIMEOUT}" ]]; then
      log_warn "Only ${ready_count}/${#EXPECTED_NODES[@]} nodes Ready after ${WAIT_TIMEOUT}s:"
      kctl get nodes -o wide 2>/dev/null || log_warn "Kubernetes API server is still unreachable (check etcd quorum: at least 2/3 nodes must boot)."
      confirm "Continue anyway? (etcd quorum and Longhorn replicas require healthy nodes)" || exit 1
      break
    fi

    log_info "Waiting for k3s API and 3/3 Ready nodes (${ready_count}/${#EXPECTED_NODES[@]}, ${elapsed}/${WAIT_TIMEOUT}s)..."
    sleep 5
    elapsed=$((elapsed + 5))
  done

  kctl get nodes -o wide

  log_info "Checking kube-vip static pods (enp2s0 check)..."
  local vip_issue=false
  local pod_phase
  for node_name in "${EXPECTED_NODES[@]}"; do
    pod_phase=$(kctl get pod "kube-vip-${node_name}" -n kube-system -o jsonpath='{.status.phase}' 2>/dev/null || true)
    if [[ "${pod_phase}" != "Running" ]]; then
      log_warn "kube-vip-${node_name} is '${pod_phase:-missing}' (expected Running)."
      vip_issue=true
    fi
  done
  if [[ "${vip_issue}" == "true" ]]; then
    log_warn "Verify each node's Ethernet cable is plugged into enp2s0 (NOT enp1s0)."
    confirm "Continue despite kube-vip warning?" || exit 1
  else
    log_info "All 3 kube-vip static pods are Running."
  fi

  log_info "Checking CoreDNS and nfs-subdir-system pods..."
  local coredns_running nfs_running
  coredns_running=$(kctl get pods -n kube-system -l k8s-app=kube-dns --no-headers 2>/dev/null \
    | awk '$3 == "Running" { c++ } END { print c + 0 }')
  if [[ "${coredns_running}" -lt 1 ]]; then
    log_warn "No Running CoreDNS pods detected in kube-system."
    kctl get pods -n kube-system -l k8s-app=kube-dns || true
  else
    log_info "CoreDNS has ${coredns_running} Running pod(s)."
  fi

  nfs_running=$(kctl get pods -n nfs-subdir-system --no-headers 2>/dev/null \
    | awk '$3 == "Running" { c++ } END { print c + 0 }')
  if [[ "${nfs_running}" -lt 1 ]]; then
    log_warn "No Running pods detected in nfs-subdir-system."
    kctl get pods -n nfs-subdir-system || true
    confirm "NFS provisioner pods are not Ready. Continue anyway?" || exit 1
  else
    log_info "nfs-subdir-system has ${nfs_running} Running pod(s)."
  fi
}

step_verify_longhorn() {
  log_step "Step 3/7: Verify Longhorn nodes & NAS BackupTarget"

  local elapsed=0
  local lh_ready=0
  local bt_avail=""
  local node_name lh_status
  while true; do
    lh_ready=0
    for node_name in "${EXPECTED_NODES[@]}"; do
      lh_status=$(kctl get nodes.longhorn.io "${node_name}" -n longhorn-system \
        -o jsonpath='{range .status.conditions[?(@.type=="Ready")]}{.status}{end}' 2>/dev/null || true)
      if [[ "${lh_status}" == "True" ]]; then
        lh_ready=$((lh_ready + 1))
      fi
    done

    bt_avail=$(kctl get backuptargets.longhorn.io default -n longhorn-system \
      -o jsonpath='{.status.available}' 2>/dev/null || true)

    if [[ "${lh_ready}" -eq "${#EXPECTED_NODES[@]}" && "${bt_avail}" == "true" ]]; then
      log_info "All 3 Longhorn nodes are Ready and BackupTarget 'default' is available."
      return 0
    fi

    if [[ "${elapsed}" -ge "${WAIT_TIMEOUT}" ]]; then
      log_warn "Longhorn check incomplete after ${WAIT_TIMEOUT}s (ready nodes: ${lh_ready}/${#EXPECTED_NODES[@]}, BackupTarget available: '${bt_avail:-unknown}')."
      kctl get nodes.longhorn.io,backuptargets.longhorn.io -n longhorn-system || true
      confirm "Continue anyway?" || exit 1
      return 0
    fi

    log_info "Waiting for Longhorn nodes (${lh_ready}/${#EXPECTED_NODES[@]}) and BackupTarget (available=${bt_avail:-false}) (${elapsed}/${WAIT_TIMEOUT}s)..."
    sleep 5
    elapsed=$((elapsed + 5))
  done
}

step_wake_postgres() {
  log_step "Step 4/7: Wake CloudNativePG Cluster/postgres"

  local hibernation=""
  hibernation=$(kctl get cluster postgres -n cloudnative-pg -o jsonpath='{.metadata.annotations.cnpg\.io/hibernation}' 2>/dev/null || true)
  if [[ "${hibernation}" == "on" ]]; then
    log_info "Removing cnpg.io/hibernation annotation from Cluster/postgres..."
    run_mutating_kctl annotate cluster postgres -n cloudnative-pg cnpg.io/hibernation-
  else
    log_info "Cluster/postgres is not hibernated (annotation='${hibernation:-none}')."
  fi

  if [[ "${DRY_RUN}" == "true" ]]; then
    log_info "[DRY-RUN] Would wait for Cluster/postgres to become Ready with 3/3 instances"
    return 0
  fi

  log_info "Waiting for Cluster/postgres to report Ready (timeout ${WAIT_TIMEOUT}s)..."
  kctl wait --for=condition=Ready cluster.postgresql.cnpg.io/postgres -n cloudnative-pg --timeout="${WAIT_TIMEOUT}s"

  local elapsed=0
  local ready_instances=0
  while true; do
    ready_instances=$(kctl get cluster postgres -n cloudnative-pg -o jsonpath='{.status.readyInstances}' 2>/dev/null || echo "0")
    ready_instances="${ready_instances:-0}"
    if [[ "${ready_instances}" =~ ^[0-9]+$ && "${ready_instances}" -ge 3 ]]; then
      log_info "Cluster/postgres is Ready with ${ready_instances}/3 instances."
      break
    fi

    if [[ "${elapsed}" -ge "${WAIT_TIMEOUT}" ]]; then
      log_warn "Cluster/postgres has ${ready_instances}/3 ready instances after ${WAIT_TIMEOUT}s."
      kctl get cluster,pods -n cloudnative-pg -o wide
      confirm "Continue despite fewer than 3 ready PostgreSQL instances?" || exit 1
      break
    fi

    log_info "Waiting for 3/3 PostgreSQL instances (${ready_instances}/3 ready, ${elapsed}/${WAIT_TIMEOUT}s)..."
    sleep 5
    elapsed=$((elapsed + 5))
  done

  kctl get cluster,pods -n cloudnative-pg -o wide
}

step_restore_workloads() {
  log_step "Step 5/7: Restore saved workload replicas"

  if [[ -s "${STATE_FILE}" ]]; then
    log_info "Found saved replica state at ${STATE_FILE}"
    local rows=()
    local line
    while IFS= read -r line; do
      [[ -n "${line}" ]] && rows+=("${line}")
    done < "${STATE_FILE}"

    if ! confirm "Restore ${#rows[@]} saved Deployment/StatefulSet replica count(s) (pihole-system first)?"; then
      log_warn "Skipped restoring saved replicas from ${STATE_FILE}."
      return 0
    fi

    local row ns wl rep
    # Pass 1: Restore pihole-system first so LAN DNS recovers immediately.
    for row in "${rows[@]}"; do
      IFS=$'\t' read -r ns wl rep <<< "${row}"
      if [[ "${ns}" == "pihole-system" ]]; then
        log_info "Restoring ${ns} ${wl} -> replicas=${rep}"
        run_mutating_kctl scale "${wl}" -n "${ns}" --replicas="${rep}"
      fi
    done

    # Pass 2: Restore remaining workloads (monitoring, apps, etc.).
    for row in "${rows[@]}"; do
      IFS=$'\t' read -r ns wl rep <<< "${row}"
      if [[ "${ns}" == "pihole-system" ]]; then
        continue
      fi
      log_info "Restoring ${ns} ${wl} -> replicas=${rep}"
      run_mutating_kctl scale "${wl}" -n "${ns}" --replicas="${rep}"
    done

    if [[ "${DRY_RUN}" == "true" ]]; then
      log_info "[DRY-RUN] Would archive ${STATE_FILE} after restoring replicas"
    else
      local archived="${STATE_FILE}.restored.$(date +%Y%m%d-%H%M%S)"
      mv "${STATE_FILE}" "${archived}"
      log_info "Archived state file to ${archived}"
    fi
  else
    log_warn "No saved replica state file found at ${STATE_FILE} (or file is empty)."
    log_warn "Step 6 (re-enabling ArgoCD) will reconcile Git-declared replicas; checking for any workloads still at 0 replicas:"
    local all_ns ns zero_out
    all_ns=$(kctl get ns -o jsonpath='{.items[*].metadata.name}' 2>/dev/null || true)
    for ns in ${all_ns}; do
      if is_protected_ns "${ns}"; then
        continue
      fi
      zero_out=$(kctl get deploy,sts -n "${ns}" \
        -o jsonpath='{range .items[*]}{.metadata.namespace}{"\t"}{.kind}/{.metadata.name}{"\t"}{.spec.replicas}{"\n"}{end}' 2>/dev/null \
        | awk -F'\t' '$1 != "" && ($3 + 0) == 0 { print "  " $1 " " $2 " (replicas=" $3 ")" }' || true)
      if [[ -n "${zero_out}" ]]; then
        printf '%s\n' "${zero_out}"
      fi
    done
  fi
}

step_reenable_argocd() {
  log_step "Step 6/7: Re-enable ArgoCD reconciliation"
  if ! confirm "Scale ArgoCD application-controller back to 1?"; then
    log_warn "ArgoCD application-controller left at current replica count."
    return 0
  fi

  run_mutating_kctl scale statefulset -n argocd -l app.kubernetes.io/component=application-controller --replicas=1
  if [[ "${DRY_RUN}" == "true" ]]; then
    log_info "[DRY-RUN] Would wait for ArgoCD application-controller pod to become Ready"
  else
    log_info "Waiting for ArgoCD application-controller pod to become Ready..."
    kctl wait --for=condition=Ready pod -n argocd -l app.kubernetes.io/component=application-controller --timeout="${WAIT_TIMEOUT}s"
    log_info "ArgoCD application-controller is Ready."
  fi
}

step_post_checks() {
  log_step "Step 7/7: Post-startup health verification"

  log_info "Checking for pods not in Running/Completed phase (newly scaled workloads may take 1-2 min to pull/boot)..."
  local non_running=""
  non_running=$(kctl get pods -A --no-headers 2>/dev/null \
    | awk '$4 != "Running" && $4 != "Completed" && $4 != "Succeeded" { print }' || true)
  if [[ -n "${non_running}" ]]; then
    log_warn "Pods currently outside Running/Completed:"
    printf '%s\n' "${non_running}"
  else
    log_info "All pods across all namespaces are Running or Completed."
  fi

  log_info "Checking Longhorn volumes for degraded/faulted state..."
  local unhealthy_vols=""
  unhealthy_vols=$(kctl get volumes.longhorn.io -n longhorn-system \
    -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.state}{"\t"}{.status.robustness}{"\n"}{end}' 2>/dev/null \
    | awk -F'\t' '$3 == "degraded" || $3 == "faulted" { print }' || true)
  if [[ -n "${unhealthy_vols}" ]]; then
    log_warn "Degraded or faulted Longhorn volume(s):"
    printf '%s\n' "${unhealthy_vols}"
  else
    log_info "No degraded or faulted Longhorn volumes detected."
  fi

  log_info "Checking PostgreSQL cluster summary..."
  kctl get cluster postgres -n cloudnative-pg -o wide

  log_info "Checking Pi-hole DNS (${PIHOLE_PRIMARY_IP}, ${PIHOLE_SECONDARY_IP}) for ${TEST_DNS_HOST}..."
  local ip dns_out
  if command -v dig >/dev/null 2>&1; then
    for ip in "${PIHOLE_PRIMARY_IP}" "${PIHOLE_SECONDARY_IP}"; do
      dns_out=$(dig @"${ip}" "${TEST_DNS_HOST}" +short +time=2 +tries=1 2>/dev/null || true)
      if [[ -n "${dns_out}" ]]; then
        log_info "  Pi-hole ${ip} resolved ${TEST_DNS_HOST} -> ${dns_out}"
      else
        log_warn "  Pi-hole ${ip} did not resolve ${TEST_DNS_HOST} yet (pod may still be booting)"
      fi
    done
  elif command -v nslookup >/dev/null 2>&1; then
    for ip in "${PIHOLE_PRIMARY_IP}" "${PIHOLE_SECONDARY_IP}"; do
      if nslookup -timeout=2 "${TEST_DNS_HOST}" "${ip}" >/dev/null 2>&1; then
        log_info "  Pi-hole ${ip} answered ${TEST_DNS_HOST}"
      else
        log_warn "  Pi-hole ${ip} did not answer ${TEST_DNS_HOST} yet (pod may still be booting)"
      fi
    done
  else
    log_info "dig/nslookup not installed; verify manually with: dig @${PIHOLE_PRIMARY_IP} ${TEST_DNS_HOST} +short"
  fi

  log_info "Checking Home Assistant Multus lan-bridge IP (${HA_LAN_IP}, verifies enp2s0 macvlan)..."
  if ping -c 1 -W 2 "${HA_LAN_IP}" >/dev/null 2>&1; then
    log_info "Home Assistant LAN IP (${HA_LAN_IP}) is reachable."
  else
    log_warn "Home Assistant LAN IP (${HA_LAN_IP}) is not reachable yet (if HA is still starting, re-check in 1-2 minutes; otherwise verify enp2s0)."
  fi

  printf '\n[INFO] Reminder: If you temporarily pointed router DHCP DNS away from %s / %s during the move, switch it back once both Pi-hole checks pass.\n' \
    "${PIHOLE_PRIMARY_IP}" "${PIHOLE_SECONDARY_IP}"
}

main() {
  parse_args "$@"
  check_dependencies
  resolve_k8s_server

  step_verify_nas
  step_verify_nodes_and_core
  step_verify_longhorn
  step_wake_postgres
  step_restore_workloads
  step_reenable_argocd
  step_post_checks
}

main "$@"
