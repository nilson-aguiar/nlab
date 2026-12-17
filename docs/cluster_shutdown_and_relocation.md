# Cluster Shutdown & Physical Relocation Runbook

This runbook documents the safe procedure and automation scripts for shutting down, physically moving, and restarting the `nlab` Kubernetes cluster (3 NixOS nodes + Synology DS412+ NAS).

---

## Quick Start (Recommended Scripts)

Run both scripts from your workstation (outside the cluster) using the repository root:

```bash
# 1. Preview every shutdown step without changing anything
./scripts/cluster-shutdown.sh --dry-run

# 2. Run the safe shutdown (backs up Postgres, pauses ArgoCD, scales down apps,
#    hibernates CNPG, detaches Longhorn volumes, snapshots etcd, powers off all 3 PCs)
./scripts/cluster-shutdown.sh

# Optional: quiesce the cluster and detach storage without running sudo poweroff yet
./scripts/cluster-shutdown.sh --skip-poweroff
```

After all 3 PCs are completely off, **power off the Synology NAS (`192.168.1.110`) last**, wait 30–60 seconds for HDDs to spin down, and relocate your hardware.

When you are ready to power back on (**Router/Switch + NAS first, then all 3 PCs together**):

```bash
# Preview startup steps
./scripts/cluster-startup.sh --dry-run

# Verify NAS & nodes, wake Postgres, restore saved replicas, and re-enable ArgoCD
./scripts/cluster-startup.sh
```

> [!NOTE]
> * **Saved replica state**: [cluster-shutdown.sh](../scripts/cluster-shutdown.sh) records non-zero Deployment/StatefulSet replica counts in `~/.local/state/nlab/cluster-shutdown-replicas.tsv` before scaling down. [cluster-startup.sh](../scripts/cluster-startup.sh) restores `pihole-system` first, then monitoring and application workloads, and archives the TSV file once done.
> * **Pi-hole DNS bypass**: If your kubeconfig targets `https://k8s-api.local.naguiar.dev:6443`, both scripts automatically pass `--server=https://192.168.1.121:6443` so `kubectl` continues working even while Pi-hole is stopped.

---

## Shutdown & Startup Order Overview

```mermaid
flowchart LR
    subgraph Shutdown["Shutdown Order (Run Before Unplugging)"]
        S1["1. Pre-flight + CNPG Backup"] --> S2["2. Pause ArgoCD Controller"]
        S2 --> S3["3. Scale Apps & Monitoring to 0"]
        S3 --> S4["4. Hibernate Postgres (cnpg.io/hibernation=on)"]
        S4 --> S5["5. Stop Pi-hole & Verify Longhorn Detached"]
        S5 --> S6["6. Save etcd Snapshot on homelab-0"]
        S6 --> S7["7. Power Off 3 PCs Together"]
        S7 --> S8["8. Power Off NAS Last (Wait 30-60s)"]
    end

    subgraph Startup["Startup Order (After Relocation)"]
        U1["1. Boot Network + NAS First (NFS Ready)"] --> U2["2. Boot All 3 PCs Together (etcd Quorum)"]
        U2 --> U3["3. Verify Nodes, kube-vip (enp2s0) & Longhorn"]
        U3 --> U4["4. Un-hibernate Postgres (3/3 Ready)"]
        U4 --> U5["5. Restore Pi-hole First, Then Apps"]
        U5 --> U6["6. Re-enable ArgoCD & Verify DNS / LAN"]
    end
```

### Why Not `kubectl drain` Nodes One by One?

Draining nodes sequentially triggers unnecessary churn in this cluster:

* `nodeDownPodDeletionPolicy: "delete-both-statefulset-and-deployment-pod"` in [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml#L78) and pod rescheduling push Longhorn replicas onto the remaining nodes.
* CloudNativePG uses `longhorn-strict-local` (`numberOfReplicas: "1"`, `nodeMaintenanceWindow.reusePVC: false` in [cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml#L31-L88)), so draining forces pod/PVC churn and still stalls on the last node.
* Because [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml#L91) sets `disableRevisionCounter: "true"`, cleanly scaling workloads down and verifying all Longhorn volumes reach `detached` before powering the 3 PCs off together avoids unclean ext4 unmounts and post-boot rebuild storms.

---

## Hardware, IP & Port Reference

| Component | Host / Endpoint | Storage / NIC Notes | Source Manifest |
| :--- | :--- | :--- | :--- |
| `homelab-0` | `192.168.1.100` | NVMe `/` + SATA `/data`, active NIC **`enp2s0`** | [configuration.nix](../nixos/configuration.nix#L145-L148) |
| `homelab-1` | `192.168.1.101` | NVMe `/` + SATA `/data`, active NIC **`enp2s0`** | [hardware-configuration.nix](../nixos/hardware-configuration.nix#L21-L22) |
| `homelab-2` | `192.168.1.102` | NVMe `/` + SATA `/data`, active NIC **`enp2s0`** | [disko-config.nix](../nixos/disko-config.nix#L3-L70) |
| Kubernetes API VIP | `192.168.1.121:6443` | `kube-vip` ARP VIP bound to **`enp2s0`** (`k8s-api.local.naguiar.dev`) | [configuration.nix](../nixos/configuration.nix#L31-L40) |
| Synology DS412+ NAS | `192.168.1.110` | NFS `/volume1/k8s-backup` (`backup`), `/volume1/k8s-nobkp` (`secondary`), Longhorn backup target | [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml#L13) |
| Pi-hole DNS (Primary / Secondary) | `192.168.1.250` / `192.168.1.249` | Namespace `pihole-system`; LAN DHCP DNS1/DNS2 | [07-improve-dns-high-availability.md](../actions/07-improve-dns-high-availability.md) |
| Home Assistant / ESPHome / Z2M | `192.168.1.231` / `.232` / `.233` | Multus `lan-bridge` macvlan bound to **`enp2s0`** | [multus-config.values.yaml](../k8s/01_setup/01_networking/multus-config.values.yaml#L21-L23) |
| Zigbee Network Coordinator | `192.168.1.22:6638` | External TCP coordinator used by `zigbee2mqtt` | [deployment.yaml](../k8s/10_apps/01_home-assistant/base/zigbee2mqtt/deployment.yaml#L53) |

---

## Physical Relocation Checklist

1. **Label every PC and tape/mark the `enp2s0` port** before unplugging cables:
   Each node has two Ethernet ports (`enp1s0` and `enp2s0`), and both `kube-vip` and Multus `lan-bridge` are hardcoded to `enp2s0`. Plugging into `enp1s0` breaks the API VIP (`192.168.1.121`), Multus LAN IPs (`192.168.1.231–233`), and port-specific DHCP reservations.
2. **Plan for LAN DNS downtime**:
   Both Pi-hole pods run inside the cluster (`192.168.1.250` and `192.168.1.249`). Optionally point your router's DHCP DNS temporarily to `1.1.1.1` / `9.9.9.9` while the cluster is offline, then revert once startup checks pass. (NixOS nodes already pin `1.1.1.1` / `9.9.9.9` and static `/etc/hosts` for `homelab-0/1/2`, so nodes do not deadlock on Pi-hole at boot.)
3. **Avoid the nightly backup window**:
   Longhorn recurring snapshot/backup/trim jobs run between **`01:00–06:00 UTC`** ([backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml)) and `ScheduledBackup/postgres-daily` runs at **`05:30 UTC`** ([scheduled-backup.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/scheduled-backup.yaml)).
4. **Protect Synology spinning disks**:
   Shut down the Synology NAS **last** via DSM UI (`Power Off`) or its power button, then wait **30–60 seconds after all LEDs and fans stop** before moving it so disk heads park cleanly.

---

## Manual Shutdown & Startup Reference

Use these commands if you prefer to run steps manually or resume a partial run. Target the VIP directly (`--server=https://192.168.1.121:6443`) so `kubectl` does not depend on Pi-hole DNS.

### Manual Shutdown

```bash
export KCTL="kubectl --server=https://192.168.1.121:6443"

# 1. Pre-flight check
$KCTL get nodes -o wide
$KCTL get volumes.longhorn.io -n longhorn-system
$KCTL get cluster postgres -n cloudnative-pg

# 2. Optional on-demand CNPG PostgreSQL backup to Synology NAS
BACKUP_NAME="postgres-pre-move-$(date +%Y%m%d-%H%M)"
cat <<EOF | $KCTL apply -f -
apiVersion: postgresql.cnpg.io/v1
kind: Backup
metadata:
  name: ${BACKUP_NAME}
  namespace: cloudnative-pg
spec:
  cluster:
    name: postgres
  method: volumeSnapshot
  online: false
  target: prefer-standby
EOF
$KCTL wait --for=jsonpath='{.status.phase}'=completed "backup.postgresql.cnpg.io/${BACKUP_NAME}" -n cloudnative-pg --timeout=600s

# 3. Pause ArgoCD application-controller (disables self-heal)
$KCTL scale statefulset -n argocd -l app.kubernetes.io/component=application-controller --replicas=0

# 4. Stop VictoriaMetrics operator first, then scale down app & monitoring namespaces
$KCTL scale deploy -n monitoring -l app.kubernetes.io/name=victoria-metrics-operator --replicas=0
for ns in actual affine gaming home-assistant it-tools linkwarden media-flix monitoring n8n nbot netalertx paperless reader stash stirling-pdf tinfoil-hat vaultwarden will-be-done; do
  $KCTL scale deploy,sts --all -n "$ns" --replicas=0
done

# 5. Hibernate CloudNativePG PostgreSQL (stops primary then standbys, keeps all 3 PVCs)
$KCTL annotate cluster postgres -n cloudnative-pg --overwrite cnpg.io/hibernation=on
$KCTL get pods -n cloudnative-pg -w   # Wait until postgres-1/2/3 pods are gone

# 6. Scale down pihole-system last & confirm all Longhorn volumes are detached
$KCTL scale deploy,sts --all -n pihole-system --replicas=0
$KCTL get volumes.longhorn.io -n longhorn-system   # Confirm STATE=detached for every volume

# 7. Save an etcd snapshot on homelab-0 and power off all 3 nodes together
ssh -t naguiar@192.168.1.100 "sudo k3s etcd-snapshot save --name pre-move-\$(date +%Y%m%d-%H%M)"
ssh -t naguiar@192.168.1.102 "sudo poweroff"
ssh -t naguiar@192.168.1.101 "sudo poweroff"
ssh -t naguiar@192.168.1.100 "sudo poweroff"

# 8. Once all 3 PCs are completely off, power off Synology NAS (192.168.1.110) via DSM UI.
```

### Manual Startup

```bash
export KCTL="kubectl --server=https://192.168.1.121:6443"

# 1. Boot router/switch + Synology NAS (192.168.1.110) first; wait for NFS:
showmount -e 192.168.1.110

# 2. Power on homelab-0, homelab-1, homelab-2 together (~15-30s apart) and verify core infra:
$KCTL get nodes -o wide
$KCTL get pods -n kube-system | grep -E "kube-vip|coredns"
$KCTL get pods -n nfs-subdir-system
$KCTL get nodes.longhorn.io,backuptargets.longhorn.io -n longhorn-system

# 3. Wake PostgreSQL & wait for 3/3 instances Ready:
$KCTL annotate cluster postgres -n cloudnative-pg cnpg.io/hibernation-
$KCTL wait --for=condition=Ready cluster.postgresql.cnpg.io/postgres -n cloudnative-pg --timeout=300s

# 4. Restore Pi-hole first, then remaining workloads (or re-enable ArgoCD to reconcile Git replicas):
$KCTL scale deploy -n pihole-system --all --replicas=1
$KCTL scale statefulset -n argocd -l app.kubernetes.io/component=application-controller --replicas=1

# 5. Final checks:
$KCTL get pods -A | grep -vE 'Running|Completed'
$KCTL get volumes.longhorn.io -n longhorn-system
dig @192.168.1.250 argocd.local.naguiar.dev +short
dig @192.168.1.249 argocd.local.naguiar.dev +short
ping -c 2 192.168.1.231
```

---

## Troubleshooting

* **`kube-vip` missing, VIP (`192.168.1.121`) unreachable, or Multus LAN IPs (`192.168.1.231–233`) dead**:
  The Ethernet cable on one or more PCs was likely plugged into `enp1s0` instead of `enp2s0`. SSH directly to the node IP (or attach a monitor/keyboard) and run `ip -br link` to verify `enp2s0` has `UP` carrier.
* **API server refuses connections after power-on (`etcd` waiting for quorum)**:
  At least 2 of the 3 NixOS nodes (`homelab-0`, `homelab-1`, `homelab-2`) must be powered on together to form `etcd` quorum. Check `sudo systemctl status k3s` on any node that failed to boot.
* **`kubectl` fails with DNS lookup error for `k8s-api.local.naguiar.dev` during shutdown/startup**:
  Pi-hole (`192.168.1.250` / `.249`) is scaled to `0`. Pass `--server=https://192.168.1.121:6443` (handled automatically by both scripts).
* **A Longhorn volume stays `attached` during Step 7 of shutdown**:
  Inspect `.status.kubernetesStatus` on that `volumes.longhorn.io` object (or check `kubectl get pods -A -o wide`) to find any remaining Job/Pod holding the PVC, delete or wait for that pod to terminate, and re-check until `STATE` is `detached`.
* **PostgreSQL recovery / disk issues after an unclean power loss**:
  See [BACKUP_AND_RESTORE.md](../k8s/05_cluster-features/01_database/BACKUP_AND_RESTORE.md) and [database_troubleshooting_guide.md](./database_troubleshooting_guide.md).
