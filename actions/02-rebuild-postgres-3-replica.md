# Rebuild Diverged `postgres-3` Replica

- **Priority**: Critical
- **Category**: Database
- **Type**: Live Maintenance
- **Status**: Done (2026-12-03)
- **Related Files**:
  - [k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml)
  - [k8s/05_cluster-features/01_database/helmfile.yaml](../k8s/05_cluster-features/01_database/helmfile.yaml)
  - [03-enable-postgresql-backups.md](./03-enable-postgresql-backups.md)
  - [10-longhorn-tuning-and-rwx-to-rwo-migration.md](./10-longhorn-tuning-and-rwx-to-rwo-migration.md)
  - [14-cleanup-orphaned-resources-and-namespaces.md](./14-cleanup-orphaned-resources-and-namespaces.md)

## Resolution (2026-12-03)

- `postgres-3` was rebuilt cleanly on `homelab-0` (`10.42.0.43`) backed by a fresh 30Gi PVC (`pvc-5b562eb1-a183-4298-bf2c-f3df79ee82fd`).
- Live verification (`kubectl get cluster postgres -n cloudnative-pg -o yaml` & `kubectl logs`) confirms all 3 instances (`postgres-1`, `postgres-2`, `postgres-3`) report `healthy` on **Timeline 7**, with `postgres-3` streaming WAL cleanly (`started streaming WAL from primary at 27/F7000000 on timeline 7`).
- **Remaining follow-ups**:
  - Clean up the old diverged `30Gi` `Released` PV / detached Longhorn volume (`pvc-66601c55-92b6-40dd-becd-92128ebfdc74`), now tracked in [14-cleanup-orphaned-resources-and-namespaces.md](./14-cleanup-orphaned-resources-and-namespaces.md).
  - Note that the new `postgres-3` volume also scheduled onto `homelab-0`'s `slower-ssd` (`/data`) because `storageReserved` there is still `0`; see [10-longhorn-tuning-and-rwx-to-rwo-migration.md](./10-longhorn-tuning-and-rwx-to-rwo-migration.md).

## Problem & Observed Evidence

In `cloudnative-pg/postgres` (3 instances hosting 12 application databases including `vaultwarden`, `homeassistant`, `paperless`, `n8n`, `affine`, `linkwarden`, `romm`, `nbot`, `sonarr`, `radarr`, `lidarr`, `prowlarr`), `postgres-3` on `homelab-0` has been permanently diverged from the cluster since **2026-11-24**:

1. **Timeline split in `Cluster/postgres` status (`kubectl get cluster postgres -n cloudnative-pg -o yaml`)**:
   - `postgres-1` (Primary, `homelab-1`): `timeLineID: 7`
   - `postgres-2` (Replica, `homelab-2`): `timeLineID: 7`
   - `postgres-3` (Replica, `homelab-0`): `timeLineID: 6`
2. **Continuous WAL fatal loop in `postgres-3` logs (`kubectl logs -n cloudnative-pg postgres-3`)**:
   - Every ~5 seconds (`session_line_num` > 309,400):
     - `new timeline 7 forked off current database system timeline 6 before current recovery point 1D/A01CA8F0`
     - `FATAL: requested WAL segment 000000070000001D000000A0 has already been removed`
     - `wal-restore: Refusing to restore future timeline history file walName=00000008.history fileTimeline=8 clusterTimeline=7`
   - Continuously consumes ~`70m` CPU doing nothing useful.
3. **Replication slot error on `postgres-2`**:
   - Every 30 seconds: `ERROR: replication slot "_cnpg_postgres_3" cannot be advanced (SQLSTATE 55000): This slot has never previously reserved WAL, or it has been invalidated.`
4. **Stale read hazard**:
   - Despite being 9+ days behind, `postgres-3` still passes readiness (`1/1 Running`) and remains in `endpoints/postgres-r` and `endpoints/postgres-ro`, so any client querying the `-r` or `-ro` service can receive 9-day-old stale reads.
5. **Storage placement note**:
   - `postgres-3`'s 30Gi PVC (`pvc-66601c55-92b6-40dd-becd-92128ebfdc74`) was scheduled on `homelab-0`'s `slower-ssd` (`/data`, SATA) instead of the NVMe because `homelab-0`'s `slower-ssd` has `storageReserved: 0` while the NVMe has less free space.

## Proposed Changes / Step-by-Step Plan

> **Important**: Follow `AGENTS.md` stateful maintenance rules—confirm each step carefully, pause ArgoCD auto-sync before modifying live pods/PVCs, and verify a logical backup first.

1. **Take an immediate logical safety backup from the primary (`postgres-1`)**:
   ```bash
   kubectl exec -n cloudnative-pg postgres-1 -c postgres -- \
     pg_dumpall -U postgres | gzip > "postgres-emergency-$(date +%F).sql.gz"
   ```
   *(Note: `*.sql.gz` is ignored by `.gitignore`, and you should delete or move this file safely off the workstation once done.)*

2. **Check `homelab-0` disk placement (optional but recommended)**:
   - Before destroying `postgres-3`'s PVC, check if you want the recreated `postgres-3` PVC on `homelab-0`'s NVMe instead of `slower-ssd`.
   - Look at `homelab-0` NVMe headroom (`209.0 GB` available vs `149.7 GB` reserved = `~59.3 GB` free for a `30 Gi` PVC) and set `storageReserved` on `homelab-0`'s `slower-ssd` (`100Gi` to match `homelab-1`/`homelab-2` — see [10-longhorn-tuning-and-rwx-to-rwo-migration.md](./10-longhorn-tuning-and-rwx-to-rwo-migration.md)) so Longhorn places `postgres-3` back on NVMe.

3. **Temporarily disable ArgoCD auto-sync on `database`**:
   ```bash
   kubectl patch app database -n argocd --type merge -p '{"spec":{"syncPolicy":null}}'
   ```

4. **Check replication slots on `postgres-1` (read-only check first)**:
   ```bash
   kubectl exec -n cloudnative-pg postgres-1 -c postgres -- \
     psql -U postgres -c "SELECT slot_name, active, wal_status FROM pg_replication_slots;"
   ```

5. **Destroy instance `postgres-3` and its diverged PVC using the CloudNativePG `cnpg` plugin** (preferred) — or delete the `postgres-3` Pod + PVC manually if `kubectl-cnpg` is not installed:
   - **If `kubectl-cnpg` is available**:
     ```bash
     kubectl cnpg destroy postgres 3 -n cloudnative-pg
     ```
   - **Without `kubectl-cnpg`** (confirm `postgres-1` and `postgres-2` are healthy first):
     ```bash
     kubectl delete pod -n cloudnative-pg postgres-3
     kubectl delete pvc -n cloudnative-pg postgres-3
     ```
   - Wait for the CloudNativePG operator to create a new `postgres-3` PVC and run `pg_basebackup` from `postgres-1` (`bootstrap-controller` / `join` job). Note that because `longhorn-strict-local` has `reclaimPolicy: Retain`, you may also want to clean up the old `Released` PV (`pvc-66601c55-92b6-40dd-becd-92128ebfdc74`) once `postgres-3` is healthy on its new PVC.

6. **Verify replication slot synchronization**:
   - Check `postgres-1` and `postgres-2` logs to ensure `_cnpg_postgres_3` is recreated/active and advancing without `SQLSTATE 55000` errors. If `_cnpg_postgres_3` on `postgres-1` or `postgres-2` remains invalidated, inspect `pg_replication_slots` and drop only the invalidated inactive slot on the standby/primary as needed.

7. **Re-enable ArgoCD auto-sync on `database`**:
   - Sync/restore the `database` Application's `syncPolicy` (`automated: { prune: true, selfHeal: true }`) via GitOps or `argocd` UI (`argo-apps` manages the `Application` spec, so refreshing/syncing `argo-cd` restores it cleanly).

## Verification

- All 3 instances report `timeLineID: 7` and healthy streaming status:
  ```bash
  kubectl get cluster postgres -n cloudnative-pg -o yaml
  ```
- If `kubectl-cnpg` is installed:
  ```bash
  kubectl cnpg status postgres -n cloudnative-pg
  ```
- Replication slots show `active: t` and `wal_status: reserved` (or `extended`), and `postgres-3` / `postgres-2` logs show zero `FATAL` or `SQLSTATE 55000` errors:
  ```bash
  kubectl exec -n cloudnative-pg postgres-1 -c postgres -- \
    psql -U postgres -c "SELECT application_name, state, sync_state, write_lag, replay_lag FROM pg_stat_replication;"
  kubectl logs -n cloudnative-pg postgres-3 --tail=20
  kubectl logs -n cloudnative-pg postgres-2 --tail=20
  ```

## Risks & Dependencies

- **Risk during rebuild**: While `postgres-3` is rebuilding, `postgres-1` and `postgres-2` remain up (`postgres-1` handles RW traffic). Do **not** drain or reboot `homelab-1` or `homelab-2` until `postgres-3` is completely caught up and streaming on Timeline 7.
- **Retained PV cleanup**: Because `longhorn-strict-local` uses `reclaimPolicy: Retain`, deleting `pvc/postgres-3` leaves the old `30Gi` Longhorn volume behind until its `Released` PV and Longhorn volume are explicitly deleted (after verifying the rebuilt `postgres-3` works).
- **Follow-up**: Immediately implement [03-enable-postgresql-backups.md](./03-enable-postgresql-backups.md) so future timeline splits can recover via WAL archiving/PITR instead of manual rebuilds.
