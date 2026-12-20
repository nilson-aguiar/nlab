# Tune Longhorn Eviction Buffer, NFS Mount Options & Snapshot Hygiene

- **Priority**: Medium
- **Category**: Storage / Longhorn / NFS
- **Type**: GitOps PR
- **Status**: Todo
- **Related Files**:
  - [k8s/02_storage/02_longhorn-storage/longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml)
  - [k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/storage-class/local.yml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/storage-class/local.yml)
  - [k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml)
  - [k8s/02_storage/01_nfs-storage/helmfile.yaml](../k8s/02_storage/01_nfs-storage/helmfile.yaml)
  - [k8s/02_storage/01_nfs-storage/values/](../k8s/02_storage/01_nfs-storage/values/)
  - [k8s/02_storage/03_volume-snapshot/helmfile.yaml](../k8s/02_storage/03_volume-snapshot/helmfile.yaml)

## Problem & Observed Evidence

1. **Longhorn `storageMinimalAvailablePercentage: 10` Collides With Kubelet Eviction (`nodefs.available<10%`)**:
   - [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml#L23-L33) allows Longhorn to schedule/grow replicas on `/var/lib/longhorn/` (same root Btrfs NVMe as containerd/etcd/kubelet) down to **10% free**, which is the exact threshold where kubelet triggers `DiskPressure` and hard-evicts pods (`eviction-hard=nodefs.available<10%`), and where Btrfs metadata/CoW degrades sharply.
2. **Longhorn Configuration Drift & Guardrail Gaps**:
   - `preUpgradeChecker.upgradeVersionCheck: false` ([longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml#L191)) disables Longhorn's guard against unsupported multi-minor-version jumps (`jobEnabled: false` is needed for ArgoCD, but `upgradeVersionCheck: true` should stay enabled).
   - [local.yml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/storage-class/local.yml#L32-L48) defines an unused, hazardous **1-replica** `longhorn-strict-slower-local` StorageClass targeting `slower` disks (even though `homelab-1/slower-ssd` is SMART-failed).
   - `persistence.defaultClassReplicaCount: 2` (line 161) vs `defaultSettings.defaultReplicaCount: ~` (line 41, defaults to `3` for UI-created volumes).
   - [backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml): `backup-monthly` keeps only `retain: 1` (1 month of history) and runs at `02:00` on the 1st (risking overlap with `03:00` daily/weekly); `backup-monthly` and `backup-weekly` omit explicit `metadata.namespace: longhorn-system`; `concurrency: 3` mismatches `backup-concurrent-limit (2)`.
   - `homelab-0/slower-ssd` has `storageReserved: 0` live vs `100 GiB` on `homelab-1`/`homelab-2` (review once `actions/01` runs).
   - Longhorn CSI sidecars and `rke2-snapshot-controller` omit explicit resource requests/limits (BestEffort QoS).
   - Note on `disableRevisionCounter: "true"` (line 91): speeds up writes, but disables exact revision-counter salvage after dual-replica failure — review whether keeping it enabled for write reduction is still preferred after replacing the QLC NVMe drives.
3. **Legacy NFS Provisioner Missing `mountOptions`, `reclaimPolicy` & Limits**:
   - `nfs-subdir-external-provisioner` (`v4.0.18`) is in maintenance mode (Kubernetes SIG Storage recommends `csi-driver-nfs`).
   - Neither [backup.yaml](../k8s/02_storage/01_nfs-storage/values/backup.yaml) nor [secondary-nobkp.yaml](../k8s/02_storage/01_nfs-storage/values/secondary-nobkp.yaml) sets `storageClass.mountOptions` (default NFS `hard` mounts can hang pods in uninterruptible D-state if the DS412+ reboots), explicit `reclaimPolicy`, or provisioner `resources` (both provisioners currently run BestEffort with 27–31 restarts).
4. **Unused `volume-snapshot` Webhook Certificate & Orphaned Values**:
   - [03_volume-snapshot/helmfile.yaml](../k8s/02_storage/03_volume-snapshot/helmfile.yaml#L8-L31) comments out `snapshot-validation-webhook` while still deploying an unused `ClusterIssuer/selfsigned-issuer` and `Certificate/snapshot-validation-webhook-tls` in `kube-system`, and leaves `values-webhook.yaml` orphaned.

## Proposed Changes / Step-by-Step Plan

1. **Harden Longhorn Settings ([longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml) & custom definitions)**:
   - Raise `defaultSettings.storageMinimalAvailablePercentage` from `10` to `15`–`20` and explicitly pin `storageReservedPercentageForDefaultDisk: 30` and `defaultReplicaCount: 2`.
   - Re-enable `preUpgradeChecker.upgradeVersionCheck: true` (keeping `jobEnabled: false`).
   - Add resource requests/limits for Longhorn CSI sidecars (`csi.*`, `longhornDriver`, `longhornRecoveryBackend`, `longhornUI`).
   - Remove unused `longhorn-strict-slower-local` from [local.yml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/storage-class/local.yml#L32-L48).
   - In [backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml): raise `backup-monthly` `retain` from `1` to `3` (or `6`), add explicit `namespace: longhorn-system` to `backup-monthly`/`backup-weekly`, align `concurrency: 2`, and stagger `backup-monthly` (`0 1 1 * ?` or `0 4 1 * ?`) away from `backup-daily`/`backup-weekly`.
   - *(Note: Remember `longhorn-storage` is intentionally manual-sync in ArgoCD — inspect the diff and sync manually after PR merge.)*
2. **Harden `01_nfs-storage` (and Optionally Plan `csi-driver-nfs`)**:
   - Add explicit `resources` requests/limits (e.g., `10m/32Mi` → `128Mi`), explicit `storageClass.reclaimPolicy: Retain` (or `Delete` with `archiveOnDelete: true` documented), and safe `storageClass.mountOptions` (`nfsvers=4.1`, `noatime`, `timeo=300`, `retrans=3` — test `nfsvers=4.1` support on Synology DS412+ first!).
   - Long-term: consider migrating from `nfs-subdir-external-provisioner` to `csi-driver-nfs` for CSI support and active maintenance.
3. **Clean Up `03_volume-snapshot`**:
   - Add resource requests/limits to `rke2-snapshot-controller` in [03_volume-snapshot/helmfile.yaml](../k8s/02_storage/03_volume-snapshot/helmfile.yaml).
   - Either re-enable `snapshot-validation-webhook` (for admission validation of `VolumeSnapshot` CRs) **or** remove the unused `webhook-certificate` release (`selfsigned-issuer`, `snapshot-validation-webhook-tls`) and `values-webhook.yaml`.

## Verification

- Verify updated Longhorn settings and recurring jobs after manual ArgoCD sync:
  ```bash
  kubectl get settings.longhorn.io storage-minimal-available-percentage default-replica-count -n longhorn-system
  kubectl get recurringjobs.longhorn.io -n longhorn-system
  kubectl get storageclass
  ```
- Verify NFS provisioner pods run with non-BestEffort QoS and new test PVC mounts cleanly with configured NFS options.

## Risks & Dependencies

- **StorageClass immutability**: Adding `mountOptions` or changing `reclaimPolicy` on existing Kubernetes `StorageClass` objects requires deleting and recreating the `StorageClass` resource (existing bound PVs are unaffected, only new PVCs use the updated SC). Coordinate carefully with ArgoCD (`Replace=true` or brief manual recreation).
- **Synology DS412+ NFSv4.1**: Verify NFSv4.1 is enabled in DSM Control Panel → File Services before setting `nfsvers=4.1` in `mountOptions`.
- **Longhorn `storageMinimalAvailablePercentage`**: Check live NVMe usage on `homelab-1` (currently ~101 GiB available / 500 GiB ≈ 20.2% free) before setting `20` — start with `15` so `homelab-1` NVMe stays schedulable until [actions/01](../actions/01-ssd-endurance-and-btrfs-write-amplification.md) reclaims/replaces disk space.
