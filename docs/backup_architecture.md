# Backup & Off-Site 3-2-1 Architecture

This document describes the end-to-end backup architecture for the `nlab` homelab cluster — covering Longhorn volumes, CloudNativePG PostgreSQL databases, NFS StorageClasses on the Synology DS412+ NAS, and the off-site Synology Hyper Backup job to Google Drive.

> [!NOTE]
> Synology Hyper Backup details below were audited from the DSM UI screenshots on **2026-12-22**. Pending schedule, security, and PVC coverage fixes are tracked in [actions-2/01-backup-home-assistant-paperless-and-offsite-321.md](../actions-2/01-backup-home-assistant-paperless-and-offsite-321.md).

---

## 1. Topology Overview

```mermaid
flowchart LR
    subgraph Cluster["k3s Cluster (homelab-0 / 1 / 2)"]
        LH["longhorn PVCs (2 replicas, default group — incl. HA stack)"]
        CNPG["PostgreSQL CNPG (longhorn-strict-local, no-snapshots)"]
        NFS_B["NFS backup PVCs (paperless-export)"]
        NFS_S["NFS secondary PVCs (media, nbot)"]
    end

    subgraph NAS["Synology DS412+ NAS (192.168.1.110)"]
        K_LH["/volume1/k8s-backup/longhorn"]
        K_BKP["/volume1/k8s-backup"]
        K_NOBKP["/volume1/k8s-nobkp"]
    end

    subgraph OffSite["Off-Site (Google Drive)"]
        GD["Synology-bkp/bkp (Hyper Backup: Google Drive 1)"]
    end

    LH -->|"Longhorn RecurringJobs"| K_LH
    CNPG -->|"CNPG VolumeSnapshot (longhorn-backup-vsc)"| K_LH
    NFS_B -->|"NFS mount"| K_BKP
    NFS_S -->|"NFS mount"| K_NOBKP

    K_LH -->|"Hyper Backup (checked)"| GD
    K_BKP -->|"Hyper Backup (Home-assistant, paperless-export)"| GD
    K_NOBKP -.->|"Hyper Backup overrides (paperless-media, consume, nbot)"| GD
```

---

## 2. Storage Tiers & On-Site Backup Coverage

| Storage Tier / StorageClass | Provisioner / Destination | Replicas / Policy | Backup Mechanism & Retention |
| :--- | :--- | :--- | :--- |
| **`longhorn`** *(default)* | `driver.longhorn.io` → `nfs://192.168.1.110:/volume1/k8s-backup/longhorn` | `2` replicas, `best-effort` locality, `Retain` | Longhorn `RecurringJob`s in `default` group ([backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml)): `snapshot-daily` (retain `7`), `backup-daily` (retain `6`), `backup-weekly` (retain `4`), `backup-monthly` (retain `1`), `snapshot-cleanup`, `filesystem-trim-weekly`. Metadata-only `system-backup-monthly` (`volume-backup-policy: "disabled"`, retain `2`). |
| **`longhorn-strict-local`** | `driver.longhorn.io` (`no-snapshots` group) → `nfs://192.168.1.110:/volume1/k8s-backup/longhorn` | `1` replica per CNPG instance, `strict-local`, `Retain` | CNPG cold standby `VolumeSnapshot` ([scheduled-backup.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/scheduled-backup.yaml)) via `VolumeSnapshotClass/longhorn-backup-vsc` (`type: bak`, `backupMode: incremental`, `deletionPolicy: Delete`). Pruned by `CronJob/postgres-backup-prune` (`14` days, `MIN_KEEP=3`, [backup-prune.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/backup-prune.yaml)). |
| **`backup`** | `k8s-sigs.io/backup-nfs-subdir-external-provisioner` → `192.168.1.110:/volume1/k8s-backup` | Single NAS volume (NFS) | Intended for backed-up NFS folders/PVCs. **Note:** Hyper Backup selects subfolders explicitly rather than the entire share — verify new PVCs are checked after creation. |
| **`secondary`** | `k8s-sigs.io/secondary-nfs-subdir-external-provisioner` → `192.168.1.110:/volume1/k8s-nobkp` | Single NAS volume (NFS) | Bulk/recreatable data excluded from backups by default, except explicit per-PVC overrides checked in Hyper Backup (`paperless-media` and `paperless-consume`). |

> [!NOTE]
> `longhorn-strict-local` uses the job-less `no-snapshots` group so Longhorn does not take crash-inconsistent raw backups of PostgreSQL. `snapshot-cleanup` and `filesystem-trim-weekly` include `no-snapshots` to reclaim removed snapshots and freed blocks. See [BACKUP_AND_RESTORE.md](../k8s/05_cluster-features/01_database/BACKUP_AND_RESTORE.md) for PostgreSQL recovery procedures.

---

## 3. Nightly Backup & Maintenance Schedule

| UTC Time | `Europe/Amsterdam` (CET / CEST) | Frequency | Job / Component | Source |
| :--- | :--- | :--- | :--- | :--- |
| `01:00` | `02:00` / `03:00` | Daily | Longhorn `snapshot-daily` (`retain: 7`) | [backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml) |
| `02:00` | `03:00` / `04:00` | 1st of month | Longhorn `backup-monthly` (`retain: 1`) | [backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml) |
| `03:00` | `04:00` / `05:00` | Tue–Sun / Mon | Longhorn `backup-daily` (`retain: 6`) / `backup-weekly` (`retain: 4`) | [backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml) |
| `04:00` | `05:00` / `06:00` | Daily | Longhorn `snapshot-cleanup` (`default`, `no-snapshots`) | [backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml) |
| `03:40` / `02:40` | **`04:40` local** *(~`05:10` finish)* | Daily | **Synology Hyper Backup `Google Drive 1`** *(current — collides!)* | DS412+ DSM UI |
| `04:43` | `05:43` / `06:43` | Daily | Home Assistant Automatic Backup (`~225 MiB` `.tar` → `/config/backups` & Synology DSM) | Home Assistant Core |
| `05:00` | `06:00` / `07:00` | Sundays | Longhorn `filesystem-trim-weekly` (`default`, `no-snapshots`) | [backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml) |
| `05:30` | `06:30` / `07:30` | Daily | CNPG `ScheduledBackup/postgres-daily` | [scheduled-backup.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/scheduled-backup.yaml) |
| `06:00` | `07:00` / `08:00` | 1st of month | Longhorn `system-backup-monthly` (`volume-backup-policy: "disabled"`) | [system-backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/system-backups.yaml) |
| `07:00` / `06:00` | `08:00` local | Daily | CNPG `CronJob/postgres-backup-prune` (`14d`, `MIN_KEEP=3`) | [backup-prune.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/backup-prune.yaml) |

> [!WARNING]
> **Active Schedule Collision (`04:40` local):** Hyper Backup currently runs daily at **`04:40` local** (observed finishing at `05:10` on `2026-12-22`), overlapping directly with Longhorn's `03:00–04:00 UTC` (`04:00–05:00 CET` / `05:00–06:00 CEST`) write and `snapshot-cleanup` window, and running **before** Home Assistant's `04:43 UTC` (`05:43 CET`) automatic backup, CNPG's `05:30 UTC` PostgreSQL backup, and the `08:00` prune job. Reading `/volume1/k8s-backup/longhorn` while Longhorn writes or prunes block files risks an inconsistent/unrestorable Longhorn backupstore in Google Drive. Reschedule Hyper Backup to **`09:30+` local** (or evening, e.g., **`22:00`**) so it also captures each morning's HA automatic backup — tracked in [actions-2/01](../actions-2/01-backup-home-assistant-paperless-and-offsite-321.md).

---

## 4. Synology DS412+ Hyper Backup Configuration (`Google Drive 1`)

### Task Settings (Audited `2026-12-22`)

| Setting | Current Value | Notes / Action |
| :--- | :--- | :--- |
| **Host** | Synology DS412+ (`192.168.1.110`) | DSM Hyper Backup |
| **Task Name** | `Google Drive 1` | Single off-site backup task |
| **Provider / Destination** | Google Drive → `Synology-bkp/bkp` | Verify `Target: ● Off-line` indicator was transient UI reconnect (last run succeeded `22-12-2026 05:10`) |
| **Schedule** | Daily at `04:40` local | **Change to `09:30+` local** (or `22:00`) to clear the `01:00–08:30` K8s backup/prune window |
| **File Filters** | `Off` | — |
| **Client-side Encryption** | **Disabled** *(padlock with `×`)* | Data is readable in Google Drive without a client-side key. Enabling requires creating a **new** Hyper Backup task and storing the `.pem` key/passphrase outside Vaultwarden. |
| **Integrity Check** | `Not performed yet` | Configure a scheduled weekly/monthly integrity check (with data check) and run one immediately |
| **Rotation** | *Not yet audited* | Verify Smart Recycle / version retention is enabled |
| **Application Backup** | `Hyper Backup` | — |

### Shared Folder Scope (`/volume1/k8s-backup` & `/volume1/k8s-nobkp`)

#### `/volume1/k8s-backup` (`storageClass: backup` & Longhorn target)

| Folder | Selected? | Purpose & Notes |
| :--- | :--- | :--- |
| `longhorn` | **Yes** | All Longhorn recurring volume backups (incl. all 6 Home Assistant stack PVCs migrated `2026-12-27`–`2026-12-29`: `esphome-data`, `mosquitto-data`, `matter-server-data`, `zigbee2mqtt-data`, `home-assistant-data`, `code-server-data`), Longhorn `system-backup`s, and CNPG PostgreSQL `VolumeSnapshot` backups (12 DBs including `vaultwarden`, `homeassistant`, `paperless`, `nbot`, `affine`, `n8n`, `linkwarden`, `romm`, `*arr`) |
| `Home-assistant` | **Yes** | No Kubernetes PV mounts this path. HA Core runs daily automatic backups at `04:43 UTC` (`~225 MiB`) with the Synology DSM (`ds412`) integration connected — confirm freshness in DSM File Station / HA UI. |
| `paperless-paperless-export-pvc-f0e9f680-5937-46cb-91f6-8f15772f9611` | **Yes** | Verified **`0 B`** (empty since Nov 2 — no `document_exporter` CronJob runs). |
| `archived-influxdb-influxdb-backup-pvc-3d2c3bb9-5399-43c2-b7c0-48db3b610965` | No | Stale archived PVC — safe cleanup candidate |
| `archived-media-flix-postgres16-backup-volume-pvc-08d4a836-8eb6-4efa-86db-51628da5...` | No | Stale archived PVC — safe cleanup candidate |
| `archived-monitoring-vmbackup-pvc-pvc-6e4e62c0-b3fe-4e3b-9740-a39552f6cd42` | No | Stale archived PVC — safe cleanup candidate |

#### `/volume1/k8s-nobkp` (`storageClass: secondary`)

| Folder | Selected? | Purpose & Notes |
| :--- | :--- | :--- |
| `paperless-paperless-media-pvc-7feba3f3-bcfc-4a57-b8ca-9ad251af1c43` | **Yes** | Verified **`275 MiB`** — original & archived Paperless PDFs backed up directly as plain readable files. **Caveat:** selection is tied to the exact PVC UUID folder name — recreating the PVC breaks backup coverage unless re-selected (or moved to `backup`). |
| `paperless-paperless-consume-pvc-61dc15e9-fa15-4e2b-a74e-9cf29af69cea` | **Yes** | Verified **`0 B`** (empty transient Paperless inbox) — **recommended to uncheck** |
| `home-assistant-home-assistant-data-pvc-47e4b751-08af-4a02-bfaf-ff22391d8d82` | **No** | **Migrated to `longhorn` (`3Gi`, `2026-12-29`)** — archived on NAS as `archived-home-assistant-home-assistant-data-*` (keep 48h fallback, then safe cleanup candidate). |
| `home-assistant-zigbee2mqtt-data-pvc-0689a836-f8dc-4155-8c1b-d6886a303f35` | **No** | **Migrated to `longhorn` (`1Gi`, `2026-12-27`)** — archived on NAS as `archived-home-assistant-zigbee2mqtt-data-*` (keep 48h fallback, then safe cleanup candidate). |
| `home-assistant-matter-server-data-pvc-fa314da3-0189-4bd2-ae43-78173e4b3906` | **No** | **Migrated to `longhorn` (`1Gi`, `2026-12-27`)** — archived on NAS as `archived-home-assistant-matter-server-data-*` (keep 48h fallback, then safe cleanup candidate). |
| `home-assistant-esphome-data-pvc-6f062bd9-0c5d-41b1-bc67-ece4d344f1f3` | **No** | **Migrated to `longhorn` (`2Gi`, `2026-12-27`)** — archived on NAS as `archived-home-assistant-esphome-data-*` (keep 48h fallback, then safe cleanup candidate). |
| `home-assistant-mosquitto-data-pvc-d20f5d16-b04c-4870-969b-de8c9cd7ce74` | **No** | **Migrated to `longhorn` (`1Gi`, `2026-12-27`, `uid=1883`)** — archived on NAS as `archived-home-assistant-mosquitto-data-*` (keep 48h fallback, then safe cleanup candidate). |
| `home-assistant-code-server-data-pvc-a942f839-20c7-4b79-9377-0d03d89baac8` | **No** | **Migrated to `longhorn` (`2Gi`, `2026-12-29`)** — archived on NAS as `archived-home-assistant-code-server-data-*` (keep 48h fallback, then safe cleanup candidate). |
| `nbot-nbot-pvc-06df3a17-2f8f-42b2-b3d7-df399e8a4871` | **Yes** *(added `2026-12-27`)* | Verified **`605 MiB`** — `/data/socialschools` (`370 MiB` active school photo `.zip` archives) + `/data/backup` (`235 MiB` older Jun–Jul copies); DB is also in PostgreSQL. **Caveat:** same PVC-UUID checkbox fragility as `paperless-media` if recreated. |
| `media-flix-media-storage-pvc-ff5c03c2-2eda-4bd9-b332-f894ade74a01` | No | Intentional (bulk media library) |
| `gaming-roms-storage-pvc-c349c929-7384-4ca6-b6c1-3886ef7f9a2e` | No | Intentional (bulk ROM storage) |
| `archived-influxdb-influxdb-pvc-52c55b51-11a7-4b87-9272-ab7a1e2802e9` | No | Stale archived PVC — safe cleanup candidate |
| `archived-stash-stash-pvc-c921d429-0427-4bfa-b05f-fd1fb4715ce4` | No | Stale archived PVC — safe cleanup candidate |

---

## 5. Out-of-Band Bare-Metal Recovery Prerequisites

Longhorn and Hyper Backup archives alone are not sufficient after a total site or cluster loss. Keep copies of the following **outside the cluster and outside Vaultwarden**:

- **Git repository**: `nilson-aguiar/nlab` (all declarative NixOS, Helmfile, and Kustomize manifests).
- **SOPS `age` private key**: `~/.config/sops/age/keys.txt` (needed to decrypt `*.values.secret.yaml` and NixOS secrets).
- **PostgreSQL cluster secrets**: `postgres-superuser` and `postgres-app` (see [actions-2/04](../actions-2/04-database-least-privilege-dr-secrets-and-tuning.md) — `superuser-secret.yaml` currently contains only metadata annotations, not encrypted credentials).
- **Hyper Backup encryption key / passphrase**: `.pem` file and password (if/when client-side encryption is enabled on a new Hyper Backup task).

---

## 6. Related Manifests & Runbooks

- [backup.yaml](../k8s/02_storage/01_nfs-storage/values/backup.yaml) — NFS `backup` StorageClass (`192.168.1.110:/volume1/k8s-backup`)
- [secondary-nobkp.yaml](../k8s/02_storage/01_nfs-storage/values/secondary-nobkp.yaml) — NFS `secondary` StorageClass (`192.168.1.110:/volume1/k8s-nobkp`)
- [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml) — Longhorn `defaultBackupStore` target and snapshot settings
- [backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml) — Longhorn recurring snapshot, backup, cleanup, and trim jobs
- [system-backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/system-backups.yaml) — Longhorn metadata-only monthly system backup
- [VolumeSnapshotClass.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/storage-class/VolumeSnapshotClass.yaml) — `longhorn-backup-vsc` (`type: bak`)
- [scheduled-backup.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/scheduled-backup.yaml) — CNPG `ScheduledBackup/postgres-daily`
- [backup-prune.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/backup-prune.yaml) — CNPG `CronJob/postgres-backup-prune`
- [BACKUP_AND_RESTORE.md](../k8s/05_cluster-features/01_database/BACKUP_AND_RESTORE.md) — PostgreSQL backup and restore runbook
- [actions-2/01-backup-home-assistant-paperless-and-offsite-321.md](../actions-2/01-backup-home-assistant-paperless-and-offsite-321.md) — Active remediation plan for HA PVCs, Paperless cleanup, and Hyper Backup hardening
- [actions-2/04-database-least-privilege-dr-secrets-and-tuning.md](../actions-2/04-database-least-privilege-dr-secrets-and-tuning.md) — PostgreSQL DR secrets & least privilege
- [actions-2/08-longhorn-eviction-buffer-and-nfs-modernization.md](../actions-2/08-longhorn-eviction-buffer-and-nfs-modernization.md) — Longhorn eviction buffer, `backup-monthly` retention, and NFS hardening
