# Tune Longhorn Resilience Settings and Migrate Unnecessary `RWX` Volumes to `RWO`

- **Priority**: Medium
- **Category**: Storage / Longhorn
- **Type**: GitOps PR + Live Maintenance
- **Status**: Done (2026-12-06)
- **Related Files**:
  - [k8s/02_storage/02_longhorn-storage/longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml)
  - [k8s/10_apps/02_media-flix/values/plex.values.yaml](../k8s/10_apps/02_media-flix/values/plex.values.yaml)
  - [k8s/10_apps/02_media-flix/values/radarr.values.yaml](../k8s/10_apps/02_media-flix/values/radarr.values.yaml)
  - [k8s/10_apps/02_media-flix/values/sonarr.values.yaml](../k8s/10_apps/02_media-flix/values/sonarr.values.yaml)
  - [k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml)
  - [02-rebuild-postgres-3-replica.md](./02-rebuild-postgres-3-replica.md)

## Resolution (2026-12-06)

- Merged GitOps PR (`aaf6d947`) and synced `pihole-dns`, `media-flix`, and `longhorn-storage` (all `Synced` / `Healthy`).
- Updated [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml):
  - `replicaAutoBalance: "least-effort"` (`APPLIED: true`)
  - `nodeDownPodDeletionPolicy: "delete-both-statefulset-and-deployment-pod"` (`APPLIED: true`)
  - `orphanResourceAutoDeletion: "replica-data;instance"` (`APPLIED: true`)
  - `guaranteedInstanceManagerCPU: 5` (`{"v1":"5","v2":"5"}`, queued to apply automatically to each `instance-manager` pod on its next detach/reboot without disrupting live volumes).
- Intentionally deferred raising `homelab-0` `slower-ssd` `storageReserved` while `homelab-1` NVMe still has negative headroom ([01-ssd-endurance-and-btrfs-write-amplification.md](./01-ssd-endurance-and-btrfs-write-amplification.md)).
- Migrated all 4 single-replica `RWX` PVCs to `RWO` (`Retain`, `disableRevisionCounter: true`, StorageClass `longhorn`) via zero-data-loss `rsync` + PV rebind:
  - `media-flix/plex-cache` (`10Gi`, `pvc-093a04f0-4a41-40e1-b6d0-633d80f57843`)
  - `media-flix/radarr-config` (`5Gi`, `pvc-58c995ea-896e-4ec2-a823-e16e1da39875`)
  - `media-flix/sonarr-config` (`5Gi`, `pvc-ea62c14d-d1ce-47ab-bc98-34bf573f9818`) and updated commented `accessMode` in [sonarr.values.yaml](../k8s/10_apps/02_media-flix/values/sonarr.values.yaml)
  - `pihole-system/pihole` (`500Mi` -> `1Gi`, `pvc-ffb86118-7f48-4beb-834f-bb073266afdc`), and updated [pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml) to `strategyType: Recreate`, `accessModes: [ReadWriteOnce]`, `size: "1Gi"`, `storageClass: longhorn`.
- Verified `0` `share-manager` pods remain in `longhorn-system` and all 34 active Longhorn volumes are `rwo`, `attached`, and `healthy`.
- Deleted the 4 old `Released` `RWX` PVs and detached Longhorn volumes (`pvc-ea3508cb-ad05-47c2-aff7-3aae5c5d2767`, `pvc-317d66f4-7adb-4a9d-9242-fcc6beb0a703`, `pvc-43b5d5a5-57ce-4d18-b034-cb1a8cd97529`, `pvc-4a77af71-b23e-427f-897d-b095445d4dab`), reclaiming `10Gi` scheduled on `homelab-1` NVMe, `10.5Gi` on `homelab-1` `slower-ssd`, and `20.5Gi` on `homelab-0` `slower-ssd` (legacy NFS `BackupVolume`s remain on Synology for optional later pruning after the new `RWO` volumes run nightly backups).

## Problem & Observed Evidence

1. **4 Single-Replica Apps Use `RWX` Longhorn Volumes Unnecessarily**:
   - Observed `share-manager` NFS Ganesha pods (all 4 running on `homelab-0`):
     - `media-flix/plex-cache` (`10Gi`, `RWX`, `Retain`)
     - `media-flix/radarr-config` (`5Gi`, `RWX`, `Delete`)
     - `media-flix/sonarr-config` (`5Gi`, `RWX`, `Delete`)
     - `pihole-system/pihole` (`500Mi`, `RWX`, `Delete`)
   - All four workloads run with `replicas: 1` (`strategy: Recreate` for media-flix apps). Mounting `RWX` routes all config/DB I/O (including Pi-hole FTL SQLite and Radarr/Sonarr app files) through an in-cluster NFS Ganesha `share-manager` pod on `homelab-0`, adding latency, SPOF coupling to `homelab-0`, and extra failure modes.
   - Note also that `radarr-config`, `sonarr-config`, and `pihole` PVs have `RECLAIM POLICY: Delete` instead of `Retain`.
2. **Suboptimal Longhorn Global Settings in [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml)**:
   - `guaranteedInstanceManagerCPU: 0` (line 106): leaves `instance-manager` pods (~`140–167m` CPU / ~`850Mi` RAM each — top cluster consumers) as `BestEffort`, vulnerable to CPU starvation/throttling during contention.
   - `nodeDownPodDeletionPolicy: ~` (defaults to `do-nothing`): if a node dies hard, `StatefulSet`/`Deployment` pods with RWO volumes will hang indefinitely in `Terminating` instead of failing over to healthy nodes.
   - `replicaAutoBalance: ~` (defaults to `disabled`): replicas are never rebalanced across disks/nodes as usage drifts.
   - Line 114 has the `# Enables Longhorn to automatically delete orphaned resources...` comment without setting `orphanResourceAutoDeletion`.
   - `homelab-0` `slower-ssd` has `storageReserved: 0` (while `homelab-1` and `homelab-2` reserve `100Gi`), causing Longhorn to pull untagged replicas (including `postgres-3`) onto `homelab-0`'s SATA SSD.

## Proposed Changes / Step-by-Step Plan

### Part A: Tune Longhorn Global Settings (GitOps PR)
Update [k8s/02_storage/02_longhorn-storage/longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml):
1. Set `guaranteedInstanceManagerCPU: 5` (approx `180m` per node — adjust carefully against node CPU requests) or `10` if headroom allows.
2. Set `nodeDownPodDeletionPolicy: "delete-both-statefulset-and-deployment-pod"` so pods recover automatically if a node fails.
3. Set `replicaAutoBalance: "least-effort"` (or `"best-effort"` once disk capacities are healthy after [01-ssd-endurance-and-btrfs-write-amplification.md](./01-ssd-endurance-and-btrfs-write-amplification.md)).
4. Set `orphanResourceAutoDeletion: "replica-data;instance"` so stale orphaned replicas/instances clean up automatically.
5. Align `homelab-0` `slower-ssd` `storageReserved` in Longhorn UI/Node spec (`107374182400` / `100Gi` or higher so untagged volumes stay on NVMe unless explicitly tagged `slower`).
6. Commit via feature branch PR (remember `longhorn-storage` currently has `automated.enabled: false` — see [11-argocd-drift-pdb-and-dex-cleanup.md](./11-argocd-drift-pdb-and-dex-cleanup.md)).

### Part B: Migrate the 4 `RWX` PVCs to `RWO` (Maintenance Window)
Do these one app at a time during a brief maintenance window:
1. Verify fresh Longhorn backups exist on NFS for `plex-cache`, `radarr-config`, `sonarr-config`, and `pihole` (`kubectl get backupvolumes.longhorn.io -n longhorn-system`).
2. Temporarily disable ArgoCD auto-sync for `media-flix` (and ensure `pihole-dns` isn't auto-syncing):
   ```bash
   kubectl patch app media-flix -n argocd --type merge -p '{"spec":{"syncPolicy":null}}'
   ```
3. For each PVC (`pihole`, `radarr-config`, `sonarr-config`, and optionally `plex-cache`):
   - Create a fresh `RWO` PVC (using StorageClass `longhorn`, which has `ReclaimPolicy: Retain`), e.g. `radarr-config-rwo`.
   - Scale the target Deployment to `0` (`kubectl scale deploy/<name> -n <ns> --replicas=0`) so no writes occur.
   - Run a short one-off migration Job/Pod mounting the old `RWX` PVC at `/src` and the new `RWO` PVC at `/dst` with `rsync -aHAX /src/ /dst/` (or re-create the PVC cleanly under the original name from the Longhorn backup / volume clone as `RWO`, or migrate data into a `RWO` PVC with the expected name).
   - Update [pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml#L156-L157) (`accessModes: [ReadWriteOnce]`) and any Helm values comments/claims in `media-flix`.
4. Scale workloads back up, verify functionality, then re-enable ArgoCD auto-sync.

## Verification

- Verify no `share-manager-*` pods remain in `longhorn-system`:
  ```bash
  kubectl get pods -n longhorn-system | grep share-manager
  ```
- Verify migrated PVCs show `ACCESS MODES: RWO` and `RECLAIM POLICY: Retain`:
  ```bash
  kubectl get pvc -n media-flix
  kubectl get pvc -n pihole-system
  ```
- Verify updated Longhorn settings:
  ```bash
  kubectl get settings.longhorn.io -n longhorn-system \
    guaranteed-instance-manager-cpu node-down-pod-deletion-policy replica-auto-balance orphan-resource-auto-deletion
  ```

## Risks & Dependencies

- **Brief per-app downtime**: Each app (`pihole`, `radarr`, `sonarr`, `plex`) is down briefly during its `RWX -> RWO` data copy. Migrate `pihole` only when LAN DNS disruption is acceptable (or after adding backup DNS in [07-improve-dns-high-availability.md](./07-improve-dns-high-availability.md)).
- **CPU reservation check**: Setting `guaranteedInstanceManagerCPU` increases CPU `requests` across all 3 nodes (`homelab-1` is already at `74%` CPU requested), so check node CPU requests alongside [12-resource-requests-scheduling-and-app-fixes.md](./12-resource-requests-scheduling-and-app-fixes.md).
- **Do not change `homelab-0` `slower-ssd` `storageReserved`** while `homelab-1` NVMe has negative headroom until disk space is audited in [01-ssd-endurance-and-btrfs-write-amplification.md](./01-ssd-endurance-and-btrfs-write-amplification.md).
