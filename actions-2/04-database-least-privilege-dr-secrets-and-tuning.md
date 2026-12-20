# Harden PostgreSQL Least Privilege, DR Secrets & Sizing

- **Priority**: High
- **Category**: Database / Security / Disaster Recovery
- **Type**: GitOps PR + Maintenance
- **Status**: Todo
- **Related Files**:
  - [k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml)
  - [k8s/05_cluster-features/01_database/postgres-cluster/superuser-secret.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/superuser-secret.yaml)
  - [k8s/05_cluster-features/01_database/values/pg.values.yaml](../k8s/05_cluster-features/01_database/values/pg.values.yaml)
  - [k8s/05_cluster-features/01_database/BACKUP_AND_RESTORE.md](../k8s/05_cluster-features/01_database/BACKUP_AND_RESTORE.md)
  - [k8s/05_cluster-features/01_database/MAJOR_UPGRADE.md](../k8s/05_cluster-features/01_database/MAJOR_UPGRADE.md)
  - [k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/storage-class/VolumeSnapshotClass.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/storage-class/VolumeSnapshotClass.yaml)

## Problem & Observed Evidence

1. **`postgres-superuser` Reflected Into 10 Application Namespaces (Verified Live)**:
   - [cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml#L6-L11) (`spec.inheritedMetadata.annotations`) and [superuser-secret.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/superuser-secret.yaml#L7-L10) mirror both `postgres-superuser` and `postgres-app` into 10 namespaces (`n8n`, `media-flix`, `affine`, `vaultwarden`, `nbot`, `home-assistant`, `monitoring`, `paperless`, `linkwarden`, `gaming`).
   - Verified live via `kubectl get secrets -n n8n` (both `postgres-superuser` and `postgres-app` exist in `n8n`). Compromising any single pod in any of those 10 namespaces grants full PostgreSQL **`SUPERUSER`** access to **Vaultwarden** and all 11 other databases.
2. **Broken Bare-Metal DR Assumption on `postgres-superuser`**:
   - [BACKUP_AND_RESTORE.md](../k8s/05_cluster-features/01_database/BACKUP_AND_RESTORE.md#L247) states: *"postgres-superuser is also SOPS-encrypted in `postgres-cluster/superuser-secret.yaml`"*.
   - In reality, [superuser-secret.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/superuser-secret.yaml#L1-L10) is **unencrypted** and has **no `data`/`stringData` keys at all** — only metadata annotations! On a fresh bare-metal DR rebuild, applying it creates an empty `Secret/postgres-superuser` before CNPG generates credentials, breaking bootstrap/recovery.
3. **Mutable Image Tag, Memory/Connection Sizing & Disabled Operator Monitoring**:
   - [cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml#L14) uses mutable `ghcr.io/cloudnative-pg/postgresql:17-minimal-trixie` with `primaryUpdateStrategy: unsupervised` (line 29), allowing unplanned minor upgrades or version skew across pods.
   - Direct connections (no PgBouncer) with `max_connections: 200`, `shared_buffers: 512MB`, `work_mem: 16MB`, `maintenance_work_mem: 128MB` on a `2Gi` memory limit (`requests.memory` omitted) risk primary OOMKill under concurrent query bursts.
   - [pg.values.yaml](../k8s/05_cluster-features/01_database/values/pg.values.yaml#L4) sets `monitoring.podMonitorEnabled: false`, leaving CNPG operator reconcile errors unmonitored.
4. **Stale `MAJOR_UPGRADE.md` Runbook**:
   - [MAJOR_UPGRADE.md](../k8s/05_cluster-features/01_database/MAJOR_UPGRADE.md) only freezes/scales down 6 apps — it **misses active DB writers `paperless`, `linkwarden`, and `gaming` (`romm`)** and hardcodes `postgres-1` instead of dynamically resolving `currentPrimary`.
5. **24h RPO (No PITR/WAL Archiving) & Asymmetric `postgres-3` Disk Placement**:
   - Daily cold `VolumeSnapshot` backups (`05:30 UTC`) have up to 24h RPO (`CNPGWALArchivingFailed` alert in `vmrule.yaml` is dormant), and `longhorn-backup-vsc` uses `deletionPolicy: Delete`.
   - Live cluster inspection shows `postgres-3` (`pvc-5b562eb1`, 30Gi `strict-local`) is currently on `homelab-0`'s SATA `slower-ssd` (`/data`), while `postgres-1` and `postgres-2` run on NVMe (will create asymmetric write latency if `postgres-3` becomes primary).

## Proposed Changes / Step-by-Step Plan

### Part A: Fix DR Secret Claim & Eliminate `postgres-superuser` Reflection (Least Privilege)
1. **Back up `postgres-superuser` & `postgres-app` safely**: Store them in your off-cluster password vault (or a SOPS-encrypted secret rendered by Helmfile — never committed unencrypted) and update [BACKUP_AND_RESTORE.md](../k8s/05_cluster-features/01_database/BACKUP_AND_RESTORE.md#L247) so bare-metal DR instructions match reality.
2. **Migrate consumer DB/role provisioning to CNPG-native declarative CRDs**:
   - Define each app's role under `spec.managed.roles` in [cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml) (referencing per-app `passwordSecret`s) and declare CNPG `Database` CRDs (`postgresql.cnpg.io/v1`) for each database (`n8n`, `sonarr`, `radarr`, `lidarr`, `prowlarr`, `affine`, `vaultwarden`, `nbot`, `homeassistant`, `paperless`, `linkwarden`, `romm`, `grafana`).
   - Remove the `postgres-init` initContainers and `postgres-superuser` env refs from the 10 consumer apps once CNPG manages their roles/databases.
   - Remove Reflector annotations from `cluster.yaml:6-11` (`spec.inheritedMetadata.annotations`) and `superuser-secret.yaml` (keeping `postgres-app` reflected only to `monitoring` if Grafana still needs `pg_monitor`, or giving Grafana its own read-only role).
   - Delete stale reflected `postgres-superuser` secrets from all 10 app namespaces.

### Part B: Pin Image, Tune Resources & Enable Operator Monitoring
1. Pin `spec.imageName` in [cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml#L14) to an explicit minor version/digest (e.g., `17.x-minimal-trixie@sha256:...`, tracked by Renovate).
2. Add explicit `requests.memory: 1Gi` (or `2Gi`) and either:
   - Deploy a CNPG `Pooler` (PgBouncer in `transaction` mode) and lower PostgreSQL `max_connections` to `100` / `work_mem` to `8MB`, **or**
   - Tune `max_connections: 100` and `work_mem: 8MB` (or raise `limits.memory` to `3Gi`) so `shared_buffers + connections * work_mem` stays comfortably within limits.
3. Enable `monitoring.podMonitorEnabled: true` in [pg.values.yaml](../k8s/05_cluster-features/01_database/values/pg.values.yaml#L4).
4. Update [MAJOR_UPGRADE.md](../k8s/05_cluster-features/01_database/MAJOR_UPGRADE.md) to include `paperless`, `linkwarden`, and `gaming` (`romm`), and use dynamic `currentPrimary` discovery (matching `BACKUP_AND_RESTORE.md`).

### Part C: Optional Future Enhancements (PITR & `postgres-3` Placement)
1. **WAL Archiving / PITR**: When an S3-compatible off-site target is chosen (Action `01`, e.g. Cloudflare R2 / Backblaze B2 / MinIO), consider adding CNPG's `plugin-barman-cloud` for continuous WAL archiving (sub-minute RPO for Vaultwarden/Paperless/Actual/n8n), which also activates the existing `CNPGWALArchivingFailed` alert.
2. **`postgres-3` Disk Placement**: After replacing/reclaiming NVMe capacity on `homelab-0` ([actions/01](../actions/01-ssd-endurance-and-btrfs-write-amplification.md)), rebuild `postgres-3` onto `homelab-0`'s NVMe disk (or add disk tags so `longhorn-strict-local` excludes `slower` disks) for symmetric performance across all 3 replicas.

## Verification

- Verify `postgres-superuser` exists **only** in `cloudnative-pg`:
  ```bash
  kubectl get secrets -A --field-selector metadata.name=postgres-superuser
  ```
- Verify CNPG cluster health, operator scrape target `up`, and all 12 app databases connecting cleanly:
  ```bash
  kubectl get cluster,database -n cloudnative-pg
  ```

## Risks & Dependencies

- **Role migration care**: Existing databases and owners already exist in PostgreSQL. Before enabling `spec.managed.roles` and `Database` CRDs, verify exact existing role names, database names, and ownership (`\du` and `\l` in `psql`) so CNPG adopts existing roles without password drift or permission changes.
- **Rollback safety**: Migrate one low-risk app first (e.g., `linkwarden` or `romm`) to confirm the CNPG `Database` + `managed.roles` pattern before removing `postgres-superuser` reflection cluster-wide.
