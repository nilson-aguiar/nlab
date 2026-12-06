# Enable PostgreSQL Backups and Fix Longhorn SystemBackups

- **Priority**: Critical
- **Category**: Database / Storage / Disaster Recovery
- **Type**: GitOps PR + Live Verification
- **Status**: Done (2026-12-06)
- **Related Files**:
  - [k8s/05_cluster-features/01_database/BACKUP_AND_RESTORE.md](../k8s/05_cluster-features/01_database/BACKUP_AND_RESTORE.md)
  - [k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml)
  - [k8s/05_cluster-features/01_database/postgres-cluster/scheduled-backup.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/scheduled-backup.yaml)
  - [k8s/05_cluster-features/01_database/postgres-cluster/backup-prune.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/backup-prune.yaml)
  - [k8s/05_cluster-features/01_database/helmfile.yaml](../k8s/05_cluster-features/01_database/helmfile.yaml)
  - [k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/](../k8s/02_storage/02_longhorn-storage/)
  - [k8s/02_storage/02_longhorn-storage/longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml)
  - [k8s/02_storage/03_volume-snapshot/helmfile.yaml](../k8s/02_storage/03_volume-snapshot/helmfile.yaml)
  - [02-rebuild-postgres-3-replica.md](./02-rebuild-postgres-3-replica.md)

## Resolution (2026-12-06)

- **GitOps Deployment (`2fb774f` + Renovate `bd486ff` `alpine/k8s:1.37.3`)**:
  - Added `VolumeSnapshotClass/longhorn-backup-vsc` (`type: bak`, `backupTargetName: default`, `backupMode: incremental`, `deletionPolicy: Delete`) in [VolumeSnapshotClass.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/storage-class/VolumeSnapshotClass.yaml) alongside `longhorn-snapshot-vsc` (`type: snap`).
  - Configured `spec.backup` in [cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml) (`target: prefer-standby`, `className: longhorn-backup-vsc`, `online: false`, `snapshotOwnerReference: backup`), [scheduled-backup.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/scheduled-backup.yaml) (`ScheduledBackup/postgres-daily` at `0 30 5 * * *` UTC, `immediate: false`, `backupOwnerReference: none`), and [backup-prune.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/backup-prune.yaml) (`CronJob/postgres-backup-prune` at `08:00 Europe/Amsterdam`, 14-day retention with `MIN_KEEP=3`).
  - Replaced nonexistent `postgres-replica-storage` selector on `StorageClass/longhorn-strict-local` with `no-snapshots` (`argocd.argoproj.io/sync-options: Force=true,Replace=true`) in [local.yml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/storage-class/local.yml), enabled `autoCleanupSnapshotAfterOnDemandBackupCompleted: "true"` in [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml), and staggered `RecurringJob/system-backup-monthly` to `0 6 1 * ?` in [system-backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/system-backups.yaml).
  - Synced `database` (automated) and `longhorn-storage` (manual sync after deleting immutable `StorageClass/longhorn-strict-local`) in ArgoCD (`Synced` / `Healthy`).
- **Live Backup, Restore Drill & Prune Verification**:
  - `Backup/postgres-initial-verify` completed in 56s (`18:01:52Z`–`18:02:48Z`) by fencing standby `postgres-2` (`postgres-1` primary online uninterrupted), producing `VolumeSnapshot/postgres-initial-verify` (`longhorn-backup-vsc`, `readyToUse: true`) backed by NAS backup `backup-71eef21be97c4353` (`7491026944` bytes on `nfs://192.168.1.110:/volume1/k8s-backup/longhorn`), with temporary local snapshot `snapshot-bdfc63da-e566-4c72-9da7-396c16cb9a6c` automatically marked `REMOVED: true`.
  - Restored `VolumeSnapshot/postgres-initial-verify` into a temporary 1-instance `Cluster/postgres-restore-test` (`2m32s`, `pg_is_in_recovery = f`, PostgreSQL 17.11), verified all 12 application databases (`affine`, `homeassistant`, `lidarr`, `linkwarden`, `n8n`, `nbot`, `paperless`, `prowlarr`, `radarr`, `romm`, `sonarr`, `vaultwarden`), and cleanly tore down the temporary cluster plus `Retain` PV and Longhorn volume `pvc-daa4ccc0-7bbb-4b70-8ad2-02c187f32dda`.
  - Verified `CronJob/postgres-backup-prune` via `job/postgres-backup-prune-verify` (`25s`, `Total completed volumeSnapshot backups: 1`, `No expired backups to prune.`), preserving `postgres-initial-verify`.
- **Longhorn `SystemBackup` Investigation & Fix**:
  - Live `SystemBackup` testing exposed a Longhorn `v1.13.0` interaction bug: `volumeBackupPolicy: if-not-present` deadlocks in `CreatingVolumeBackups` (`SystemBackupController.isVolumeLastBackupSynced` snapshot-not-found loop) when `autoCleanupSnapshotAfterOnDemandBackupCompleted: "true"`, and took raw snapshots of `postgres-1/2/3` and `vmsingle` bypassing `no-snapshots`.
  - Added `parameters.volume-backup-policy: "disabled"` on `RecurringJob/system-backup-monthly` in [system-backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/system-backups.yaml) (since `backup-daily`/`weekly`/`monthly` and CNPG already handle volume backups) and verified `SystemBackup/system-b-20261206` (`v1.13.0`, created `19:48:20Z` -> `Ready` at `19:48:33Z`, 13s) uploaded cleanly to NAS. (3 older `Error` `SystemBackup` CRs were already pruned in Action 14, `9d2536f`.)
- **Runbook**: Added [BACKUP_AND_RESTORE.md](../k8s/05_cluster-features/01_database/BACKUP_AND_RESTORE.md) documenting routine backups, single-DB/table restore, full cluster DR, and bare-metal NAS recovery.

## Problem & Observed Evidence

1. **Zero CloudNativePG backups exist (`kubectl get backups.postgresql.cnpg.io,scheduledbackups.postgresql.cnpg.io -A`)**:
   - The shared `postgres` cluster hosts 12 application databases (`vaultwarden`, `homeassistant`, `paperless`, `n8n`, `affine`, `linkwarden`, `romm`, `nbot`, `sonarr`, `radarr`, `lidarr`, `prowlarr`).
   - `postgres-backup` is commented out in [k8s/05_cluster-features/01_database/helmfile.yaml](../k8s/05_cluster-features/01_database/helmfile.yaml#L19-L21).
   - [cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml) has `archive_mode: "on"` in `status` defaults, but no `spec.backup` or Barman plugin configuration and no `ScheduledBackup` resource.
2. **Longhorn recurring backups skip all 3 PostgreSQL PVCs**:
   - `StorageClass/longhorn-strict-local` configures `recurringJobSelector: '[{"name":"postgres-replica-storage","isGroup":true}]'`.
   - `kubectl get recurringjobs.longhorn.io -n longhorn-system` shows **no** recurring job or group named `postgres-replica-storage` (only `daily`, `weekly`, `monthly`, `default`). As a result, `postgres-1` and `postgres-2` have **no `backup-*` snapshots** in `backupvolumes.longhorn.io` (only stale `system-backup-*` entries from `2026-12-01`).
   - *Note*: Taking raw Longhorn block snapshots of a running PostgreSQL cluster without CNPG coordination is **not** crash-consistent across replicas anyway—CNPG `VolumeSnapshot` backups or Barman WAL/object-store backups should be used instead.
3. **Longhorn `SystemBackup` has failed since July 2026**:
   - `kubectl get systembackups.longhorn.io -n longhorn-system` shows:
     - Last `Ready` system backup: `backup-m-366f238b-2f3f-472f-89bc-eb36ea80ad45` (`2026-06-01`).
     - `system-b-d7c0bcab-edb1-4048-b528-c4660f1f2a50` (`2026-08-02`): `Error` (`timed out waiting for Volume backups to complete`).
     - `system-b-e152cb64-f9b4-4887-a61e-4bb59b4ec151` (`2026-10-01`): `Error` (`timeout taking volume snapshot for system backup`).

## Proposed Changes / Step-by-Step Plan

### Part A: Configure CloudNativePG Native Backups (GitOps PR)
Choose one (or both) of these CNPG-native approaches:

1. **Option 1 — CNPG `VolumeSnapshot` ScheduledBackup (lowest infra overhead)**:
   - You already deploy `snapshot-controller` via [k8s/02_storage/03_volume-snapshot/helmfile.yaml](../k8s/02_storage/03_volume-snapshot/helmfile.yaml).
   - Ensure a `VolumeSnapshotClass` for `driver.longhorn.io` (`type: bak` or `snap`) exists and is configured in [cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml) under `spec.backup.volumeSnapshot.className`.
   - Add a `ScheduledBackup` manifest in `k8s/05_cluster-features/01_database/postgres-cluster/` (using `method: volumeSnapshot`, `target: prefer-standby`, e.g., daily schedule `0 0 4 * * *`) so CNPG freezes/coordinates snapshots cleanly on a healthy standby.
2. **Option 2 — Continuous WAL Archiving + PITR (recommended for `vaultwarden` / `paperless` / `n8n`)**:
   - Provide an S3-compatible destination (e.g., MinIO/Garage on NAS or external S3/R2/B2) and configure CNPG's `plugin-barman-cloud` `ObjectStore` (CNPG 1.30+ recommended path replacing in-tree `barmanObjectStore`) with SOPS-encrypted credentials in `k8s/05_cluster-features/01_database/secrets/`.
   - Define `ScheduledBackup` (`method: plugin`) + retention policy (`retentionPolicy: "14d"`).

### Part B: Clean Up StorageClass Selector & Fix Longhorn SystemBackups
1. **Fix or remove `postgres-replica-storage` in `longhorn-custom-definitions`**:
   - Remove the nonexistent `recurringJobSelector` on `longhorn-strict-local` (or explicitly add the `no-snapshots` group if CNPG handles DB backups directly), so Longhorn's job selector matches reality.
2. **Diagnose and clean up Longhorn `SystemBackup` errors**:
   - Inspect why `system-backup-monthly` (`0 2 1 * ?`) timed out in August/October (typically because `backup-monthly` runs at the exact same minute `0 2 1 * ?`, saturating `backup-concurrent-limit: 2` and NFS bandwidth on `192.168.1.110`!).
   - Stagger `system-backup-monthly` in `longhorn-custom-definitions` (e.g., to `0 6 1 * ?`, well after `backup-monthly` at `0 2 1 * ?` and `filesystem-trim-weekly`).
   - Delete the errored `SystemBackup` CRs (`feb-2`, `system-b-d7c0bcab-edb1-4048-b528-c4660f1f2a50`, `system-b-e152cb64-f9b4-4887-a61e-4bb59b4ec151`) after confirming `2026-12-01` wasn't missed.

### Part C: GitOps Workflow & Restore Drill
1. Create a feature branch rebased on `origin/main`, commit changes, encrypt any secret files with `sops -e -i <file>` (never commit plaintext keys), push, and open a PR for ArgoCD to sync.
2. Trigger one manual on-demand `Backup` and perform a **test restore** into a temporary test cluster or database to prove the backup actually restores cleanly.

## Verification

- Verify `ScheduledBackup` and completed `Backup` objects:
  ```bash
  kubectl get scheduledbackups.postgresql.cnpg.io,backups.postgresql.cnpg.io -A
  ```
- Verify `Cluster/postgres` `ContinuousArchiving` condition (if using Barman/WAL archiving) or snapshot completion:
  ```bash
  kubectl describe cluster postgres -n cloudnative-pg
  ```
- Verify Longhorn `SystemBackup` schedules no longer collide and errored CRs are gone:
  ```bash
  kubectl get recurringjobs.longhorn.io,systembackups.longhorn.io -n longhorn-system
  ```

## Risks & Dependencies

- **Unblocked ([02-rebuild-postgres-3-replica.md](./02-rebuild-postgres-3-replica.md) is Done)**: All 3 Postgres instances are healthy on Timeline 7 (`2026-12-03`), so `prefer-standby` backups can proceed safely (clean up the old `postgres-3` `Released` PV in [14-cleanup-orphaned-resources-and-namespaces.md](./14-cleanup-orphaned-resources-and-namespaces.md)).
- **Schedule collision**: `backup-monthly` and `system-backup-monthly` both currently share `0 2 1 * ?`; staggering them prevents NFS saturation and snapshot timeouts.
- **Encryption reminder**: Keep any S3/NAS backup credentials in `secrets/*.secret.yaml` encrypted with SOPS (`sops -e -i`).
