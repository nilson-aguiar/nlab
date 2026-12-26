# PostgreSQL Backup & Restore Runbook (CloudNativePG)

This runbook documents routine backup operations, single-database recovery, full cluster disaster recovery, and bare-metal/NAS rebuild procedures for the shared PostgreSQL cluster managed by CloudNativePG (CNPG).

---

## Architecture & Invariants

* **Cluster**: `postgres` in namespace `cloudnative-pg` (`3` instances on `homelab-0`, `homelab-1`, `homelab-2`, PostgreSQL 17).
* **Storage**: `30Gi` per instance using `StorageClass/longhorn-strict-local` (`reclaimPolicy: Retain`, `volumeBindingMode: Immediate`, Longhorn `recurringJobSelector: no-snapshots`).
* **Hosted Application Databases (12)**: `affine`, `homeassistant`, `lidarr`, `linkwarden`, `n8n`, `nbot`, `paperless`, `prowlarr`, `radarr`, `romm`, `sonarr`, `vaultwarden`.
* **Daily Backup Schedule**: [scheduled-backup.yaml](./postgres-cluster/scheduled-backup.yaml) (`ScheduledBackup/postgres-daily`) runs daily at **`0 30 5 * * *` UTC** (`06:30 CET` / `07:30 CEST`), staggered outside the `01:00–06:00` Longhorn recurring-job window.
* **Backup Method & Consistency**: Cold `VolumeSnapshot` (`method: volumeSnapshot`, `online: false`, `target: prefer-standby`). CNPG briefly fences **one standby** (`postgres-2` or `postgres-3`), captures a clean, self-contained snapshot, and unfences the standby automatically — keeping the primary (`postgres-1`) 100% online with zero downtime.
* **Off-Cluster Destination**: [VolumeSnapshotClass.yaml](../../02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/storage-class/VolumeSnapshotClass.yaml) (`VolumeSnapshotClass/longhorn-backup-vsc` with `type: bak`, `backupTargetName: default`, `backupMode: incremental`, `deletionPolicy: Delete`) uploads backups off-cluster to the Synology NAS (`nfs://192.168.1.110:/volume1/k8s-backup/longhorn`). Longhorn `autoCleanupSnapshotAfterOnDemandBackupCompleted: "true"` automatically removes temporary local snapshots after NAS upload completes.
* **Ownership & Retention**:
  * `backupOwnerReference: none` on `ScheduledBackup` ensures `Backup` objects survive if `Cluster/postgres` or `ScheduledBackup` is deleted.
  * `snapshotOwnerReference: backup` in [cluster.yaml](./postgres-cluster/cluster.yaml) cascades cleanup to the `VolumeSnapshot` (and its NAS backup via `deletionPolicy: Delete`) when an expired `Backup` CR is deleted.
  * [backup-prune.yaml](./postgres-cluster/backup-prune.yaml) (`CronJob/postgres-backup-prune`) runs daily at **`08:00 Europe/Amsterdam`**, deleting `volumeSnapshot` `Backup` CRs older than **14 days** while always preserving at least `MIN_KEEP=3` completed backups.
* **RPO Note**: Because cold `VolumeSnapshot` backups run daily without an external WAL archive, recovery restores to the exact timestamp of the chosen snapshot (up to 24h RPO; no second-by-second PITR).

```mermaid
flowchart TD
    Q["What happened?"] --> A["Accidental drop / corruption in 1 DB or table (cluster healthy)"]
    Q --> B["Whole Postgres cluster corrupted / lost, VolumeSnapshots intact"]
    Q --> C["Total cluster / k3s rebuild, only NAS backups remain"]
    A --> SA["Scenario A: Isolated 1-instance restore + pg_dump / pg_restore (Zero primary downtime)"]
    B --> SB["Scenario B: Scale down apps + bootstrap new Cluster/postgres from VolumeSnapshot"]
    C --> SC["Scenario C: Pre-provision VolumeSnapshotContent from NAS bak:// handle, then Scenario A or B"]
```

---

## Routine Operations

### Inspect Available Backups & NAS Handles

```bash
# List CNPG ScheduledBackup, Backup CRs, and VolumeSnapshots
kubectl get scheduledbackups.postgresql.cnpg.io,backups.postgresql.cnpg.io,volumesnapshots -n cloudnative-pg -o wide

# Inspect the NAS backup handle (bak://<longhorn-volume>/<backup-id>) for a VolumeSnapshot
kubectl get volumesnapshotcontent -o custom-columns=NAME:.metadata.name,SNAPSHOT:.spec.volumeSnapshotRef.name,READY:.status.readyToUse,HANDLE:.status.snapshotHandle
```

### Trigger a Manual On-Demand Backup (Before Risky Changes)

```bash
BACKUP_NAME="postgres-manual-$(date +%Y%m%d-%H%M)"
cat <<EOF | kubectl apply -f -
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

# Wait for completion (typically ~1 minute)
kubectl wait --for=jsonpath='{.status.phase}'=completed "backup.postgresql.cnpg.io/${BACKUP_NAME}" -n cloudnative-pg --timeout=600s
```

### Inspect or Run Retention Pruning Manually

```bash
# Inspect recent prune jobs and logs
kubectl get jobs -n cloudnative-pg
kubectl logs -n cloudnative-pg job/<PRUNE_JOB_NAME> --tail=30

# Trigger a one-off prune check manually
kubectl create job --from=cronjob/postgres-backup-prune postgres-backup-prune-manual -n cloudnative-pg
kubectl wait --for=condition=complete job/postgres-backup-prune-manual -n cloudnative-pg --timeout=120s
kubectl logs -n cloudnative-pg job/postgres-backup-prune-manual
kubectl delete job postgres-backup-prune-manual -n cloudnative-pg
```

---

## Scenario A — Recover a Single Database or Table (Zero Primary Downtime)

Use this procedure when one application database or table was corrupted or accidentally deleted while the production `postgres` cluster is healthy.

### Step 1: Boot an Isolated Temporary 1-Instance Cluster

> [!IMPORTANT]
> * Include **all 3 nodes** (`homelab-0`, `homelab-1`, `homelab-2`) in `nodeAffinity` because `longhorn-strict-local` uses `volumeBindingMode: Immediate` (the PV's node is picked at provision time).
> * Do **not** copy `inheritedMetadata` Reflector annotations, `superuserSecret`, `managed.roles`, or `spec.backup` onto the temporary cluster so it stays completely isolated from consumer namespaces and production secrets.

Replace `<SNAPSHOT_NAME>` with the target `VolumeSnapshot` name (e.g., `postgres-daily-20261207053000`):

```bash
cat <<'EOF' | kubectl apply -f -
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata:
  name: postgres-restore-temp
  namespace: cloudnative-pg
spec:
  instances: 1
  imageName: ghcr.io/cloudnative-pg/postgresql:17
  affinity:
    nodeAffinity:
      requiredDuringSchedulingIgnoredDuringExecution:
        nodeSelectorTerms:
          - matchExpressions:
              - key: kubernetes.io/hostname
                operator: In
                values:
                  - homelab-0
                  - homelab-1
                  - homelab-2
  storage:
    size: 30Gi
    storageClass: longhorn-strict-local
  postgresql:
    shared_preload_libraries:
      - "pg_stat_statements"
  resources:
    requests:
      cpu: 250m
      memory: 256Mi
    limits:
      memory: 1Gi
  monitoring:
    enablePodMonitor: false
  bootstrap:
    recovery:
      volumeSnapshots:
        storage:
          name: <SNAPSHOT_NAME>
          kind: VolumeSnapshot
          apiGroup: snapshot.storage.k8s.io
EOF
```

### Step 2: Wait for Ready & Verify Restored Data

```bash
# Longhorn restores blocks from the NAS (~2-3 minutes for ~7 GiB)
kubectl wait --for=condition=Ready cluster.postgresql.cnpg.io/postgres-restore-temp -n cloudnative-pg --timeout=600s

# Record the temporary PV name immediately for Step 4 cleanup
RESTORE_PV=$(kubectl get pvc postgres-restore-temp-1 -n cloudnative-pg -o jsonpath='{.spec.volumeName}')
echo "Temporary PV: ${RESTORE_PV}"

# Confirm promoted read-write primary (pg_is_in_recovery = f) and list DBs
kubectl exec -n cloudnative-pg postgres-restore-temp-1 -c postgres -- psql -U postgres -d postgres -c "SELECT pg_is_in_recovery();"
kubectl exec -n cloudnative-pg postgres-restore-temp-1 -c postgres -- psql -U postgres -d postgres -c "\l+"
```

### Step 3: Export Target Database/Table & Restore into Production

```bash
DB="<target_db_name>"

# 1. Dump the affected database inside the temporary pod, then copy locally
kubectl exec -n cloudnative-pg postgres-restore-temp-1 -c postgres -- \
  pg_dump -U postgres -Fc -d "${DB}" -f "/var/lib/postgresql/data/${DB}.dump"
kubectl cp "cloudnative-pg/postgres-restore-temp-1:var/lib/postgresql/data/${DB}.dump" "./${DB}.dump"

# 2. Pause ArgoCD auto-sync for ONLY the affected app, then scale it down
APP_NAME="<argocd_app_name>"
APP_NS="<app_namespace>"
WORKLOAD="<deployment/name or statefulset/name>"

kubectl patch app "${APP_NAME}" -n argocd --type merge -p '{"spec":{"syncPolicy":null}}'
kubectl scale -n "${APP_NS}" "${WORKLOAD}" --replicas=0
sleep 15

# 3. Copy dump into the current production primary and restore
PRIMARY_POD=$(kubectl get cluster postgres -n cloudnative-pg -o jsonpath='{.status.currentPrimary}')
kubectl cp "./${DB}.dump" "cloudnative-pg/${PRIMARY_POD}:var/lib/postgresql/data/${DB}.dump"

# Use --clean --if-exists for full DB replacement (add -t <table> for a single table)
kubectl exec -n cloudnative-pg "${PRIMARY_POD}" -c postgres -- \
  pg_restore -U postgres -d "${DB}" --clean --if-exists --no-owner --role="${DB}" "/var/lib/postgresql/data/${DB}.dump"
kubectl exec -n cloudnative-pg "${PRIMARY_POD}" -c postgres -- rm -f "/var/lib/postgresql/data/${DB}.dump"
rm -f "./${DB}.dump"

# 4. Scale the app back up and re-enable ArgoCD auto-sync
kubectl scale -n "${APP_NS}" "${WORKLOAD}" --replicas=1
kubectl patch app "${APP_NAME}" -n argocd --type merge \
  -p '{"spec":{"syncPolicy":{"automated":{"prune":true,"selfHeal":true}}}}'
```

### Step 4: Mandatory Teardown of Temporary Cluster & `Retain` Storage

> [!WARNING]
> Because `longhorn-strict-local` has `reclaimPolicy: Retain`, deleting the `Cluster` and `PVC` leaves the temporary `30Gi` PV in `Released` state and keeps the Longhorn volume on disk until explicitly deleted.

```bash
# Verify RESTORE_PV is NOT a production PV (never delete postgres-1/2/3 PVs!)
kubectl get pvc -n cloudnative-pg -l cnpg.io/cluster=postgres -o custom-columns=PVC:.metadata.name,PV:.spec.volumeName
echo "Deleting temporary restore PV: ${RESTORE_PV}"

# Delete temporary cluster and wait for PVC deletion & Longhorn detach
kubectl delete cluster.postgresql.cnpg.io postgres-restore-test postgres-restore-temp -n cloudnative-pg --ignore-not-found --wait=true
kubectl wait --for=delete pvc/postgres-restore-temp-1 -n cloudnative-pg --timeout=120s
kubectl wait --for=jsonpath='{.status.state}'=detached "volumes.longhorn.io/${RESTORE_PV}" -n longhorn-system --timeout=120s

# Delete the Released PV and Longhorn volume
kubectl delete pv "${RESTORE_PV}"
kubectl delete volumes.longhorn.io "${RESTORE_PV}" -n longhorn-system --ignore-not-found

# Confirm zero non-Bound PVs remain and production cluster is 3/3 healthy
kubectl get pv | grep -v Bound
kubectl get cluster postgres -n cloudnative-pg -o wide
```

---

## Scenario B — Full Disaster Recovery of Production `Cluster/postgres`

Use this procedure if the entire `postgres` cluster must be rolled back in place from a `VolumeSnapshot`.

### Phase 1: Pause ArgoCD Auto-Sync & Scale Down All Consumer Workloads

```bash
# 1. Disable automated sync on database and all 9 consumer ArgoCD Applications
for app in database affine gaming home-assistant linkwarden media-flix n8n nbot paperless vaultwarden; do
  kubectl patch app "${app}" -n argocd --type merge -p '{"spec":{"syncPolicy":null}}'
done

# 2. Scale down every consumer workload writing to PostgreSQL
kubectl scale deployment affine -n affine --replicas=0
kubectl scale deployment romm -n gaming --replicas=0
kubectl scale deployment home-assistant -n home-assistant --replicas=0
kubectl scale deployment linkwarden -n linkwarden --replicas=0
kubectl scale deployment sonarr radarr prowlarr lidarr -n media-flix --replicas=0
kubectl scale deployment n8n -n n8n --replicas=0
kubectl scale deployment nbot -n nbot --replicas=0
kubectl scale deployment paperless -n paperless --replicas=0
kubectl scale statefulset vaultwarden -n vaultwarden --replicas=0

# 3. Wait 20s to ensure ArgoCD self-heal is paused and all consumer pods stay down
sleep 20
kubectl get pods -A | grep -E "affine|romm|home-assistant|linkwarden|sonarr|radarr|prowlarr|lidarr|n8n|nbot|paperless|vaultwarden"
```

### Phase 2: Protect Secrets & Verify Target `VolumeSnapshot`

```bash
# Back up cluster secrets locally (postgres-superuser is also SOPS-encrypted in postgres-cluster/superuser-secret.yaml)
kubectl get secret postgres-superuser -n cloudnative-pg -o yaml > ./secret_postgres_superuser_backup.yaml
kubectl get secret postgres-app -n cloudnative-pg -o yaml > ./secret_postgres_app_backup.yaml

# Strip any ownerReferences so Kubernetes GC will not delete secrets when Cluster/postgres is deleted
kubectl patch secret postgres-superuser -n cloudnative-pg --type json -p '[{"op":"remove","path":"/metadata/ownerReferences"}]' 2>/dev/null || true
kubectl patch secret postgres-app -n cloudnative-pg --type json -p '[{"op":"remove","path":"/metadata/ownerReferences"}]' 2>/dev/null || true

# Verify the target VolumeSnapshot exists and readyToUse is true (it survives Cluster deletion)
kubectl get volumesnapshot <SNAPSHOT_NAME> -n cloudnative-pg -o wide
```

### Phase 3: Delete Broken `Cluster/postgres` & PVCs

Record the old PV names first so you can clean them up **after** recovery is verified:

```bash
OLD_PVS=$(kubectl get pvc postgres-1 postgres-2 postgres-3 -n cloudnative-pg -o jsonpath='{.items[*].spec.volumeName}' 2>/dev/null || \
  kubectl get pvc -n cloudnative-pg -l cnpg.io/cluster=postgres -o jsonpath='{.items[*].spec.volumeName}')
echo "Old PVs to clean up AFTER recovery succeeds: ${OLD_PVS}"

kubectl delete cluster.postgresql.cnpg.io postgres -n cloudnative-pg
kubectl delete pvc postgres-1 postgres-2 postgres-3 -n cloudnative-pg --ignore-not-found --wait=false
```

### Phase 4: Recover `Cluster/postgres` from `VolumeSnapshot`

Temporarily add `bootstrap.recovery` to [cluster.yaml](./postgres-cluster/cluster.yaml) (a commented template already exists at the bottom of the file, or apply a temporary copy while `database` ArgoCD auto-sync is paused):

```yaml
  bootstrap:
    recovery:
      volumeSnapshots:
        storage:
          name: <SNAPSHOT_NAME>
          kind: VolumeSnapshot
          apiGroup: snapshot.storage.k8s.io
```

Apply and wait for all 3 instances to recover and sync:

```bash
kubectl apply -k k8s/05_cluster-features/01_database/postgres-cluster -n cloudnative-pg
kubectl wait --for=condition=Ready cluster.postgresql.cnpg.io/postgres -n cloudnative-pg --timeout=900s

# Verify 3/3 instances healthy and all 12 databases present
kubectl get cluster,pods,pvc -n cloudnative-pg -o wide
PRIMARY_POD=$(kubectl get cluster postgres -n cloudnative-pg -o jsonpath='{.status.currentPrimary}')
kubectl exec -n cloudnative-pg "${PRIMARY_POD}" -c postgres -- psql -U postgres -d postgres -c "\l+"
```

### Phase 5: Reconcile GitOps, Restore Workloads & Clean Up Old PVs

1. **Remove `bootstrap.recovery`** from [cluster.yaml](./postgres-cluster/cluster.yaml) (if edited in Git, push/merge PR so Git matches the running cluster's immutable `bootstrap` spec).
2. **Scale up consumer workloads** and re-enable ArgoCD auto-sync:
   ```bash
   kubectl scale deployment affine -n affine --replicas=1
   kubectl scale deployment romm -n gaming --replicas=1
   kubectl scale deployment home-assistant -n home-assistant --replicas=1
   kubectl scale deployment linkwarden -n linkwarden --replicas=1
   kubectl scale deployment sonarr radarr prowlarr lidarr -n media-flix --replicas=1
   kubectl scale deployment n8n -n n8n --replicas=1
   kubectl scale deployment nbot -n nbot --replicas=1
   kubectl scale deployment paperless -n paperless --replicas=1
   kubectl scale statefulset vaultwarden -n vaultwarden --replicas=1

   for app in database affine gaming home-assistant linkwarden media-flix n8n nbot paperless vaultwarden; do
     kubectl patch app "${app}" -n argocd --type merge \
       -p '{"spec":{"syncPolicy":{"automated":{"prune":true,"selfHeal":true}}}}'
   done
   ```
3. **Clean up old `Released` PVs & Longhorn volumes** from the broken cluster (only after confirming apps are healthy):
   ```bash
   for pv in ${OLD_PVS}; do
     kubectl delete pv "${pv}"
     kubectl delete volumes.longhorn.io "${pv}" -n longhorn-system --ignore-not-found
   done
   rm -f ./secret_postgres_superuser_backup.yaml ./secret_postgres_app_backup.yaml
   ```

---

## Scenario C — Total Cluster Rebuild (Restore Directly from Synology NAS)

Use this procedure if Kubernetes/etcd was rebuilt from scratch and no `VolumeSnapshot` objects exist in the cluster, while backups remain on the NAS (`nfs://192.168.1.110:/volume1/k8s-backup/longhorn`).

### Step 1: Verify Longhorn NAS Connection & `VolumeSnapshotClass`

```bash
kubectl get backuptargets.longhorn.io default -n longhorn-system -o wide
kubectl get volumesnapshotclass longhorn-backup-vsc
```

Confirm `backuptarget/default` shows `AVAILABLE: true` and `URL: nfs://192.168.1.110:/volume1/k8s-backup/longhorn`.

### Step 2: Locate the PostgreSQL Backup Handle on NAS

```bash
# List backup volumes synced from the NAS and find the PostgreSQL volume (30Gi = 32212254720 bytes)
kubectl get backupvolumes.longhorn.io -n longhorn-system -o wide

# List backups for that BackupVolume to pick <LONGHORN_VOLUME_NAME> and <BACKUP_ID>
kubectl get backups.longhorn.io -n longhorn-system -l backup-volume=<LONGHORN_VOLUME_NAME> --sort-by=.status.snapshotCreatedAt
```

Your CSI `snapshotHandle` is `bak://<LONGHORN_VOLUME_NAME>/<BACKUP_ID>` (for example, `bak://pvc-c01c3090-3441-4542-9120-b58d0b261ecd/backup-71eef21be97c4353`).

### Step 3: Statically Import the NAS Backup as a Kubernetes `VolumeSnapshot`

> [!WARNING]
> Always set `deletionPolicy: Retain` on a manually imported `VolumeSnapshotContent`. If `Delete` were used here, deleting the `VolumeSnapshot` after recovery would also delete the backup from the NAS.

```bash
cat <<'EOF' | kubectl apply -f -
apiVersion: snapshot.storage.k8s.io/v1
kind: VolumeSnapshotContent
metadata:
  name: snapcontent-postgres-nas-import
spec:
  deletionPolicy: Retain
  driver: driver.longhorn.io
  source:
    snapshotHandle: bak://<LONGHORN_VOLUME_NAME>/<BACKUP_ID>
  volumeSnapshotClassName: longhorn-backup-vsc
  volumeSnapshotRef:
    apiVersion: snapshot.storage.k8s.io/v1
    kind: VolumeSnapshot
    name: postgres-nas-import
    namespace: cloudnative-pg
---
apiVersion: snapshot.storage.k8s.io/v1
kind: VolumeSnapshot
metadata:
  name: postgres-nas-import
  namespace: cloudnative-pg
spec:
  source:
    volumeSnapshotContentName: snapcontent-postgres-nas-import
  volumeSnapshotClassName: longhorn-backup-vsc
EOF
```

### Step 4: Wait for Ready & Proceed with Recovery

```bash
kubectl wait --for=jsonpath='{.status.readyToUse}'=true volumesnapshot/postgres-nas-import -n cloudnative-pg --timeout=120s
```

Now use `postgres-nas-import` as `<SNAPSHOT_NAME>` in **Scenario A** or **Scenario B**. Afterward, delete `volumesnapshot/postgres-nas-import` and `volumesnapshotcontent/snapcontent-postgres-nas-import` (safe because `deletionPolicy: Retain` leaves the NAS backup intact).

---

## Troubleshooting & Related Docs

* **Temporary restore PVC stuck in `cnpg.io/pvcStatus: initializing` while Longhorn restores large data blocks**: see [backup-restore/README.md](./backup-restore/README.md).
* **Major PostgreSQL version upgrades (`pg_dumpall`)**: see [MAJOR_UPGRADE.md](./MAJOR_UPGRADE.md).
* **Upgrading the Longhorn engine image on `strict-local` PostgreSQL volumes (zero downtime)**: see [LONGHORN_ENGINE_UPGRADE.md](./LONGHORN_ENGINE_UPGRADE.md).
* **Disk-full / replication-slot WAL exhaustion recovery**: see [database_troubleshooting_guide.md](../../../docs/database_troubleshooting_guide.md).
* **Full NAS & off-site Hyper Backup schedule/scope**: see [backup_architecture.md](../../../docs/backup_architecture.md).
* **Why `no-snapshots` is set on `longhorn-strict-local` and `volume-backup-policy: "disabled"` on `system-backup-monthly`**: prevents Longhorn from taking raw, uncoordinated snapshots of running PostgreSQL instances and avoids a Longhorn `v1.13.0` `SystemBackup` deadlock (`isVolumeLastBackupSynced`) when `autoCleanupSnapshotAfterOnDemandBackupCompleted` is enabled.
