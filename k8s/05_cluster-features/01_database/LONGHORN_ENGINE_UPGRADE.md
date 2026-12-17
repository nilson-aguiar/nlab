# PostgreSQL Longhorn Engine Upgrade Runbook (CloudNativePG)

This runbook documents how to upgrade the Longhorn engine image on the `longhorn-strict-local` CloudNativePG (`postgres`) volumes with **zero database downtime** after a Longhorn upgrade.

---

## Why This Procedure Is Required

All standard `best-effort` multi-replica Longhorn volumes automatically live-upgrade to the new `default-engine-image` when Longhorn Manager upgrades (throttled by `concurrentAutomaticEngineUpgradePerNodeLimit: 1` in [longhorn.values.yaml](../../02_storage/02_longhorn-storage/longhorn.values.yaml)).

The 3 PostgreSQL volumes (`postgres-1`, `postgres-2`, `postgres-3`) use `StorageClass/longhorn-strict-local` (`dataLocality: strict-local`, `numberOfReplicas: 1`), which **Longhorn cannot live-upgrade** because a single-replica `strict-local` volume cannot temporarily spin up a second replica on the same node to switch engines while attached. As a result:

* After a Longhorn Manager upgrade, the 3 PostgreSQL volumes remain on the older engine image.
* The older `instance-manager` pods stay running on each node to serve those 3 volumes, causing recurring `guaranteed-instance-manager-cpu` sync errors in `longhorn-manager` logs until the volumes are upgraded.
* A full node reboot or cluster shutdown naturally detaches all PVCs and lets Longhorn auto-upgrade them on the next start. Use this runbook to perform the upgrade **without rebooting nodes or taking database downtime**.

---

## Architecture & Invariants

* **Cluster**: `postgres` in namespace `cloudnative-pg` (`3` instances across `homelab-0`, `homelab-1`, `homelab-2`).
* **Storage**: `30Gi` per instance on `StorageClass/longhorn-strict-local` (`reclaimPolicy: Retain`, `dataLocality: strict-local`, `numberOfReplicas: 1`).
* **Dynamic role discovery**: **Never assume which pod (`postgres-1`, `postgres-2`, `postgres-3`) is primary** or which node hosts which PVC — failovers, switchovers, or rebuilds change roles over time. Always inspect live roles and PV mappings in Pre-Flight before starting.
* **Why `kubectl cordon` (without `kubectl drain`) works cleanly**: Each Postgres `PersistentVolume` already has hard `nodeAffinity` pinned to its host node. Cordoning a single node holds *only* the recreated Postgres pod `Pending` long enough for its PVC to detach and upgrade, while leaving every other pod on that node running untouched.
* **Why NOT CNPG fencing or `nodeMaintenanceWindow`**:
  * **CNPG fencing (`cnpg.io/fencedInstances`)** shuts down PostgreSQL inside the container, but keeps the pod running and the PVC attached — Longhorn still cannot offline-upgrade the volume.
  * **`spec.nodeMaintenanceWindow`** is a manual node-drain toggle, not a scheduled rolling maintenance runner. Changing it live requires pausing ArgoCD auto-sync so self-heal does not revert `Cluster.spec`, and [cluster.yaml](./postgres-cluster/cluster.yaml) sets `nodeMaintenanceWindow.reusePVC: false`. Setting `inProgress: true` with `reusePVC: false` causes CNPG to **delete the evicted instance's PVC** and rebuild a brand-new instance elsewhere (also leaving a `30Gi` `Released` PV behind due to `reclaimPolicy: Retain`).
* **Alert thresholds**: [vmrule.yaml](./postgres-cluster/vmrule.yaml) alerts after `5m` (`CNPGInstanceDown`, `CNPGReplicaWALReceiverDown`) and `10m` (`CNPGMissingStreamingReplicas`). Each standby detach + engine upgrade + re-attach normally takes ~30–60 seconds, staying well below alert thresholds.
* **ArgoCD**: Option 1 does **not** modify `Cluster/postgres` `spec`, so no ArgoCD sync pause is needed. (Option 2 modifies Cluster annotations and requires pausing ArgoCD auto-sync on `database`.)

---

## Overview Workflow

```mermaid
flowchart TD
    A["Pre-Flight: Discover primary, standbys, PVs, and target engine image"] --> B["Standby 1: Cordon node, delete pod, wait detach, upgrade engine, uncordon"]
    B --> C{"Gate 1: Cluster 3/3 healthy & Standby 1 on target engine?"}
    C -- Yes --> D["Standby 2: Cordon node, delete pod, wait detach, upgrade engine, uncordon"]
    D --> E{"Gate 2: Cluster 3/3 healthy & Standby 2 on target engine?"}
    E -- Yes --> F["Controlled Switchover: Promote an upgraded standby to primary"]
    F --> G["Former Primary (now standby): Cordon node, delete pod, wait detach, upgrade engine, uncordon"]
    G --> H["Final Verification: 3/3 healthy, all nodes uncordoned, old engine REFCOUNT=0"]
```

---

## Pre-Flight Discovery & Health Checks

Run these read-only checks first to populate `TARGET_IMAGE`, confirm node health, and map the live primary, standbys, nodes, and PV names:

```bash
# 1. Discover the target engine image from Longhorn's default-engine-image setting and EngineImage CRs
TARGET_IMAGE=$(kubectl get settings.longhorn.io default-engine-image -n longhorn-system -o jsonpath='{.value}')
echo "Target engine image: ${TARGET_IMAGE}"
kubectl get engineimages.longhorn.io -n longhorn-system -o custom-columns='NAME:.metadata.name,IMAGE:.spec.image,STATE:.status.state,REFCOUNT:.status.refCount'

# 2. Confirm all 3 nodes are Ready and schedulable (none SchedulingDisabled)
kubectl get nodes -o wide

# 3. Discover live CNPG primary/standby roles, pod->node mapping, and PVC->PV mapping
kubectl get cluster postgres -n cloudnative-pg -o custom-columns='NAME:.metadata.name,PHASE:.status.phase,READY:.status.readyInstances,PRIMARY:.status.currentPrimary'
kubectl get pods -n cloudnative-pg -l cnpg.io/cluster=postgres -o custom-columns='POD:.metadata.name,NODE:.spec.nodeName,ROLE:.metadata.labels.cnpg\.io/instanceRole,READY:.status.containerStatuses[0].ready'
kubectl get pvc -n cloudnative-pg -l cnpg.io/cluster=postgres -o custom-columns='PVC:.metadata.name,PV:.spec.volumeName,STATUS:.status.phase'

# 4. Verify Longhorn volume states and current engine images
kubectl get volumes.longhorn.io -n longhorn-system \
  -o custom-columns='PV:.metadata.name,PVC:.status.kubernetesStatus.pvcName,NODE:.status.currentNodeID,STATE:.status.state,ROBUST:.status.robustness,IMAGE:.status.currentImage,SCHED:.status.conditions[?(@.type=="Scheduled")].status,REASON:.status.conditions[?(@.type=="Scheduled")].reason' \
  | grep -E 'PV|postgres-'

# 5. Verify each Postgres volume has EXACTLY 1 running replica (no orphaned unscheduled stopped replicas)
kubectl get replicas.longhorn.io -n longhorn-system \
  -o custom-columns='NAME:.metadata.name,VOLUME:.spec.volumeName,NODE:.spec.nodeID,STATE:.status.currentState,IMAGE:.status.currentImage' \
  | grep -E 'NAME|'"$(kubectl get pvc -n cloudnative-pg -l cnpg.io/cluster=postgres -o jsonpath='{range .items[*]}{.spec.volumeName}|{end}' | sed 's/|$//')"
```

> [!NOTE]
> * Do **not** proceed if `Cluster/postgres` is not `3/3` `Cluster in healthy state`, if any node is `NotReady` or `SchedulingDisabled`, or if any Postgres volume shows `SCHED=False` / `2` replicas (see [Troubleshooting](#troubleshooting-localreplicaschedulingfailure--bug-replica-should-be-1-for-strict-local-volume) first).
> * Optionally trigger a fresh on-demand backup before starting by following [BACKUP_AND_RESTORE.md](./BACKUP_AND_RESTORE.md#trigger-a-manual-on-demand-backup-before-risky-changes).

---

## Option 1 (Recommended): Zero-Downtime Rolling Offline Upgrade

### Reusable Single-Standby Upgrade Cycle

Run this 6-step sequence on **one standby at a time** (first **Standby 1**, then **Standby 2**). Set `POD`, `NODE`, and `PV` from the Pre-Flight output above:

```bash
POD="<standby-pod-name>"    # e.g. postgres-2
NODE="<pod-node-name>"      # e.g. homelab-2
PV="<pvc-volume-name>"      # e.g. pvc-c01c3090-3441-4542-9120-b58d0b261ecd
```

1. **Cordon only that instance's node** (no other workloads on the node are evicted):
   ```bash
   kubectl cordon "${NODE}"
   ```
2. **Delete only that standby Postgres pod** so PostgreSQL shuts down cleanly and CSI detaches the PVC:
   ```bash
   kubectl delete pod "${POD}" -n cloudnative-pg
   ```
3. **Wait for Longhorn to detach the volume**:
   ```bash
   kubectl wait --for=jsonpath='{.status.state}'=detached "volumes.longhorn.io/${PV}" -n longhorn-system --timeout=120s
   ```
4. **Upgrade the detached volume's engine image** (check first whether Longhorn's automatic engine upgrader already updated `spec.image` while detached; if not, patch `spec.image` directly or use **Longhorn UI → Volume → Update Engine Image**):
   ```bash
   kubectl get volumes.longhorn.io "${PV}" -n longhorn-system -o custom-columns='NAME:.metadata.name,STATE:.status.state,SPEC_IMG:.spec.image,CUR_IMG:.status.currentImage'
   kubectl patch volumes.longhorn.io "${PV}" -n longhorn-system --type=merge \
     -p "{\"spec\":{\"image\":\"${TARGET_IMAGE}\"}}"

   # Confirm both spec.image and status.currentImage match TARGET_IMAGE (~2 seconds, no data copy)
   kubectl wait --for=jsonpath="{.status.currentImage}=${TARGET_IMAGE}" "volumes.longhorn.io/${PV}" -n longhorn-system --timeout=60s
   ```
5. **Uncordon the node** so the recreated pod schedules back onto `${NODE}` and attaches on the upgraded `instance-manager`:
   ```bash
   kubectl uncordon "${NODE}"
   ```
6. **Mandatory recovery gate before moving to the next instance**:
   ```bash
   kubectl wait --for=condition=Ready cluster.postgresql.cnpg.io/postgres -n cloudnative-pg --timeout=180s
   kubectl get pod "${POD}" -n cloudnative-pg -o custom-columns='NAME:.metadata.name,NODE:.spec.nodeName,ROLE:.metadata.labels.cnpg\.io/instanceRole,READY:.status.containerStatuses[0].ready'
   kubectl get volumes.longhorn.io "${PV}" -n longhorn-system -o custom-columns='NAME:.metadata.name,STATE:.status.state,ROBUST:.status.robustness,IMAGE:.status.currentImage,SCHED:.status.conditions[?(@.type=="Scheduled")].status'
   kubectl get replicas.longhorn.io -n longhorn-system -l "longhornvolume=${PV}" -o custom-columns='NAME:.metadata.name,NODE:.spec.nodeID,STATE:.status.currentState,IMAGE:.status.currentImage'
   ```
   Confirm `${POD}` is `READY=true`, `Cluster/postgres` is `3/3` `Cluster in healthy state`, and `${PV}` is `attached`, `healthy`, `SCHED=True`, `${TARGET_IMAGE}`, with `1` running replica before continuing.

Now repeat Steps 1–6 for **Standby 2**.

---

### Controlled Primary Switchover

Once **both standbys** are upgraded to `${TARGET_IMAGE}` and `Cluster/postgres` is `3/3` healthy, switch the primary role to one of the upgraded standbys (`NEW_PRIMARY`):

```bash
NEW_PRIMARY="<upgraded-standby-pod>"   # e.g. postgres-2
OLD_PRIMARY="<current-primary-pod>"    # e.g. postgres-1

# Option A: Using standard kubectl (no plugin required)
TS="$(date -u +%Y-%m-%dT%H:%M:%S.000000Z)"
kubectl patch cluster postgres -n cloudnative-pg --subresource=status --type=merge \
  -p "{\"status\":{\"targetPrimary\":\"${NEW_PRIMARY}\",\"targetPrimaryTimestamp\":\"${TS}\"}}"

# Option B: If the kubectl-cnpg plugin is installed
# kubectl cnpg promote postgres "${NEW_PRIMARY}" -n cloudnative-pg
```

Wait for the switchover to finish and verify that `${OLD_PRIMARY}` is now a standby replica:

```bash
kubectl wait --for=jsonpath="{.status.currentPrimary}=${NEW_PRIMARY}" cluster.postgresql.cnpg.io/postgres -n cloudnative-pg --timeout=120s
kubectl wait --for=condition=Ready cluster.postgresql.cnpg.io/postgres -n cloudnative-pg --timeout=120s
kubectl get pods -n cloudnative-pg -l cnpg.io/cluster=postgres -o custom-columns='POD:.metadata.name,NODE:.spec.nodeName,ROLE:.metadata.labels.cnpg\.io/instanceRole,READY:.status.containerStatuses[0].ready'
```

---

### Upgrade the Former Primary (Now Standby)

Run the exact same **6-step Single-Standby Upgrade Cycle** against `${OLD_PRIMARY}`, its node, and its PV.

*(Switching the primary back to `${OLD_PRIMARY}` afterward is optional; leaving `${NEW_PRIMARY}` as primary avoids an unnecessary second switchover.)*

---

## Option 2: Full Cluster Hibernation (~2 min DB Downtime)

If brief database downtime across all applications is acceptable and you prefer upgrading all 3 volumes simultaneously without cordoning or switchover:

1. **Pause ArgoCD auto-sync on `database`** so self-heal does not remove the hibernation annotation:
   ```bash
   kubectl patch app database -n argocd --type merge -p '{"spec":{"syncPolicy":null}}'
   ```
2. **Hibernate `Cluster/postgres`** (cleanly stops all 3 Postgres pods and detaches all 3 PVCs):
   ```bash
   kubectl annotate cluster postgres -n cloudnative-pg cnpg.io/hibernation=on --overwrite
   ```
3. **Wait for all 3 Postgres volumes to detach and upgrade to `${TARGET_IMAGE}`** (patch `spec.image` if Longhorn's auto-upgrader has not already bumped them):
   ```bash
   kubectl get volumes.longhorn.io -n longhorn-system \
     -o custom-columns='PV:.metadata.name,PVC:.status.kubernetesStatus.pvcName,STATE:.status.state,SPEC_IMG:.spec.image,CUR_IMG:.status.currentImage' \
     | grep -E 'PV|postgres-'
   ```
4. **Wake `Cluster/postgres` and re-enable ArgoCD auto-sync**:
   ```bash
   kubectl annotate cluster postgres -n cloudnative-pg cnpg.io/hibernation-
   kubectl wait --for=condition=Ready cluster.postgresql.cnpg.io/postgres -n cloudnative-pg --timeout=180s
   kubectl patch app database -n argocd --type merge \
     -p '{"spec":{"syncPolicy":{"automated":{"prune":true,"selfHeal":true}}}}'
   ```

---

## Post-Upgrade Verification & Cleanup

Confirm the cluster, Longhorn volumes, and stale engine-image resources are completely clean:

```bash
# 1. All 3 nodes Ready and schedulable (no SchedulingDisabled)
kubectl get nodes -o wide

# 2. CNPG cluster healthy (3/3 ready)
kubectl get cluster postgres -n cloudnative-pg -o wide
kubectl get pods -n cloudnative-pg -l cnpg.io/cluster=postgres -o wide

# 3. Zero non-running or old-engine replicas cluster-wide
kubectl get volumes.longhorn.io -n longhorn-system \
  -o custom-columns='PV:.metadata.name,PVC:.status.kubernetesStatus.pvcName,STATE:.status.state,ROBUST:.status.robustness,IMAGE:.status.currentImage,SCHED:.status.conditions[?(@.type=="Scheduled")].status' \
  | grep -E 'PV|postgres-'
kubectl get replicas.longhorn.io -n longhorn-system \
  -o custom-columns='NAME:.metadata.name,VOLUME:.spec.volumeName,NODE:.spec.nodeID,STATE:.status.currentState,IMAGE:.status.currentImage' \
  | grep -v "running.*${TARGET_IMAGE}" || true

# 4. Old EngineImage has REFCOUNT=0 and stale instance-manager pods have retired
kubectl get engineimages.longhorn.io,instancemanagers.longhorn.io -n longhorn-system -o wide
```

Once the old `EngineImage` CR shows **`REFCOUNT=0`** (confirming zero volumes or replicas still reference it), Longhorn will either retire it automatically or you can remove its DaemonSet pods immediately:

```bash
# Replace <OLD_ENGINE_IMAGE> with the EngineImage name that has REFCOUNT=0 (e.g. ei-2f3240cb)
kubectl delete engineimage.longhorn.io <OLD_ENGINE_IMAGE> -n longhorn-system
```

---

## Safety Guardrails & Troubleshooting

### Safety Guardrails

* **Never cordon more than 1 node or delete more than 1 Postgres pod at a time.**
* **Never run `kubectl drain`** for this procedure — draining evicts unrelated workloads across the node unnecessarily.
* **If any detach or engine upgrade stalls**: immediately run `kubectl uncordon "${NODE}"` so the standby pod can reschedule and rejoin the cluster before you investigate.
* **Never delete a running Longhorn `Replica` CR** or strip finalizers without verifying which replica actually holds the volume's `dataDirectoryName` on disk.

### Troubleshooting `LocalReplicaSchedulingFailure` / `BUG: replica should be 1 for strict-local volume`

After unexpected node pressure, salvages, or unclean shutdowns, a `longhorn-strict-local` volume can sometimes accumulate an extra **unscheduled stopped** `Replica` CR (`nodeID: ""`, `diskID: ""`, `dataDirectoryName: ""`, `currentState: stopped`). When 2 `Replica` CRs exist on a `strict-local` volume:

* Longhorn marks the volume `Scheduled: False (LocalReplicaSchedulingFailure)`.
* Longhorn's validating admission webhook blocks **every** `VolumeAttachment` update for that volume (including CSI `VolumeSnapshot` backups and re-attachments) with:
  `admission webhook "validator.longhorn.io" denied the request: BUG: replica should be 1 for strict-local volume <pv-name>`

To recover safely:

1. **Delete any failed/stuck snapshot artifacts FIRST** — if a `VolumeSnapshot` or Longhorn `Snapshot` CR is retrying in the background, deleting the ghost replica first would let Longhorn capture an unfenced snapshot once the webhook unblocks:
   ```bash
   # Delete any failed CNPG Backup CR (cascades to VolumeSnapshot)
   kubectl get backups.postgresql.cnpg.io -n cloudnative-pg
   kubectl delete backup.postgresql.cnpg.io <FAILED_BACKUP_NAME> -n cloudnative-pg

   # Ensure the Longhorn Snapshot CR is also gone or has deletionTimestamp set
   kubectl get snapshots.longhorn.io -n longhorn-system -l "longhornvolume=${PV}"
   # If a stuck Snapshot CR remains without deletionTimestamp:
   # kubectl delete snapshots.longhorn.io <STUCK_SNAPSHOT_NAME> -n longhorn-system --wait=false
   ```
2. **Inspect replicas for the affected PV** and confirm **which** replica is the empty ghost (`NODE=""`, `DISK=""`, `DATADIR=""`, `STATE=stopped`) vs. the real `running` replica:
   ```bash
   kubectl get replicas.longhorn.io -n longhorn-system -l "longhornvolume=${PV}" \
     -o custom-columns='NAME:.metadata.name,NODE:.spec.nodeID,DISK:.spec.diskID,DATADIR:.spec.dataDirectoryName,STATE:.status.currentState'
   ```
3. **Delete ONLY the unscheduled `stopped` replica** (never delete the `running` replica):
   ```bash
   kubectl delete replica.longhorn.io <ORPHANED_STOPPED_REPLICA_NAME> -n longhorn-system
   ```
4. **Verify** the volume returns to `Scheduled: True` with `1` running replica, then verify standby snapshots work cleanly using [BACKUP_AND_RESTORE.md](./BACKUP_AND_RESTORE.md#trigger-a-manual-on-demand-backup-before-risky-changes).

---

## Related Docs

* **Daily backups & restore runbook**: [BACKUP_AND_RESTORE.md](./BACKUP_AND_RESTORE.md)
* **Major PostgreSQL version upgrades (`pg_dumpall`)**: [MAJOR_UPGRADE.md](./MAJOR_UPGRADE.md)
* **Disk-full / replication-slot WAL exhaustion recovery**: [database_troubleshooting_guide.md](../../../docs/database_troubleshooting_guide.md)
