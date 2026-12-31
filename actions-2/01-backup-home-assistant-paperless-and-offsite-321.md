# Back Up Home Assistant Stack, Clean Up Paperless & Harden NAS Hyper Backup

- **Priority**: Critical
- **Category**: Storage / Backups / Disaster Recovery
- **Type**: GitOps PR + NAS / Stateful Migration
- **Status**: In Progress *(Parts A & B complete `2027-01-01`; optional cleanups & Rotation/DR-key checks remain)*
- **Related Files**:
  - [docs/backup_architecture.md](../docs/backup_architecture.md)
  - [k8s/02_storage/01_nfs-storage/values/secondary-nobkp.yaml](../k8s/02_storage/01_nfs-storage/values/secondary-nobkp.yaml)
  - [k8s/02_storage/01_nfs-storage/values/backup.yaml](../k8s/02_storage/01_nfs-storage/values/backup.yaml)
  - [k8s/02_storage/02_longhorn-storage/longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml)
  - [k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/backup/backups.yaml)
  - [k8s/05_cluster-features/01_database/postgres-cluster/scheduled-backup.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/scheduled-backup.yaml)
  - [k8s/05_cluster-features/01_database/postgres-cluster/backup-prune.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/backup-prune.yaml)
  - [k8s/10_apps/01_home-assistant/base/](../k8s/10_apps/01_home-assistant/base/)
  - [k8s/10_apps/13_paperless/values/paperless.values.yaml](../k8s/10_apps/13_paperless/values/paperless.values.yaml)
  - [k8s/10_apps/10_nbot/values/nbot.values.yaml](../k8s/10_apps/10_nbot/values/nbot.values.yaml)

## Problem & Observed Evidence

Updated **2027-01-01** after hardening Synology Hyper Backup (`Google Drive 1`) and verifying Longhorn `backup-daily` runs for all 6 migrated Home Assistant PVCs (documented in [docs/backup_architecture.md](../docs/backup_architecture.md)):

1. **Synology Hyper Backup (`Google Drive 1`) — Core Gaps Resolved (`2027-01-01`)**:
   - The DS412+ runs a daily Hyper Backup job (`Google Drive 1` → Google Drive `Synology-bkp/bkp`) covering `k8s-backup/longhorn`, `k8s-backup/Home-assistant`, `k8s-backup/paperless-paperless-export-*`, `k8s-nobkp/paperless-paperless-media-*`, and `k8s-nobkp/nbot-nbot-pvc-06df3a17-...` *(added `2026-12-27`)*.
   - **Schedule collision resolved (`2027-01-01`)**: Rescheduled from `04:40` to **`12:00` local daily**, cleanly outside the `01:00–08:30` local Longhorn/HA/CNPG backup and prune window.
   - **Weekly Integrity Check enabled (`2027-01-01`)**: Scheduled **weekly on Saturdays at `09:30` local** (first run `2027-01-02`).
   - **Client-side encryption**: Disabled — **accepted (`2027-01-01`)** (Google account encryption treated as sufficient).
   - **`paperless-consume` unchecked (`2027-01-01`)**.
   - **Remaining minor checks**: Confirm **Rotation** tab settings (Smart Recycle / version retention) and confirm `Target: Online` after the next `12:00` run.
2. **Home Assistant Stack PVCs — Migrated & Backup-Verified (`2027-01-01`)**:
   - PR merged (`77b30f1`), ArgoCD `Application/home-assistant` re-enabled (`Synced` / `Healthy`, `prune: true, selfHeal: true`), and all 6 PVCs verified **`Completed`** in `backup-daily` (`2026-12-31 02:00–02:02Z` = `03:00–03:02 CET`, **`0` failed/incomplete backups cluster-wide**):

     | PVC | Previous `secondary` | Actual Used | Runtime UID | Live `longhorn` Size | Live Longhorn PV | Latest `backup-daily` (`dataStored`) |
     | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
     | `esphome-data` | `2Gi` | `380 KiB` | `0` (`root`) | **`2Gi`** | `pvc-55177c0b-a314-4cc5-bb12-3dd841e408dd` | `2026-12-31T02:01Z` (`~40 MiB`, 4 runs) |
     | `mosquitto-data` | `500Mi` | `552 KiB` | **`1883` (`mosquitto`)** | **`1Gi`** | `pvc-82a40522-2bc0-485f-861c-099c42aa93d5` | `2026-12-31T02:01Z` (`~58 MiB`, 4 runs) |
     | `matter-server-data` | `500Mi` | `1.9 MiB` | `0` (`root`) | **`1Gi`** | `pvc-2142a819-8425-4ca3-8651-09e44be0689f` | `2026-12-31T02:00Z` (`~54 MiB`, 4 runs) |
     | `zigbee2mqtt-data` | `500Mi` | `78.6 MiB` | `0` (`root`) | **`1Gi`** | `pvc-c9c230c9-e602-4cbc-92e8-3cc2605160e4` | `2026-12-31T02:02Z` (`~322 MiB`, 4 runs) |
     | `home-assistant-data` | `1Gi` | **`1.1 GiB`** | `0` (`root`) | **`3Gi`** | `pvc-2f56e0a7-a988-4e24-8388-ff0d4cd0eb27` | `2026-12-31T02:00Z` (`~1.21 GiB`, 2 runs) |
     | `code-server-data` | `2Gi` | `296 MiB` | `0` (`root`) | **`2Gi`** | `pvc-426aac3a-1597-483b-8c6d-112eb793910f` | `2026-12-31T02:00Z` (`~772 MiB`, 2 runs) |

   - Home Assistant Core continues running daily automatic backups at `04:43 UTC` (`~225 MiB` `.tar`) with the Synology DSM (`ds412`) integration connected (`k8s-backup/Home-assistant`), and all 4 companion pods + `home-assistant` + `code-server` are now automatically protected via `k8s-backup/longhorn` → Google Drive.
3. **Paperless-ngx & `nbot` Hygiene**:
   - **Paperless-ngx** ([paperless.values.yaml](../k8s/10_apps/13_paperless/values/paperless.values.yaml#L106-L150)): Already protected off-site! Verified sizes: `paperless-media` **`275 MiB`** (checked directly in Hyper Backup under `k8s-nobkp` as plain readable PDFs), `paperless-data` **`22 MiB`** (`longhorn`), `paperless-consume` **`0 B`** (empty, **unchecked in Hyper Backup `2027-01-01`**), `paperless-export` **`0 B`** (empty since Nov 2), and the `paperless` DB is backed up via CNPG → `longhorn`. No `document_exporter` CronJob is strictly required unless DB-independent portable exports (`manifest.json` + PDFs) are desired. Remaining cleanups:
     - `paperless-export` (`20Gi`, `storageClass: backup`) is checked but empty/unused.
     - Selecting `paperless-media` by its PVC UUID folder under `k8s-nobkp` is fragile if the PVC is ever recreated with a new UUID.
   - **`nbot`** ([nbot.values.yaml](../k8s/10_apps/10_nbot/values/nbot.values.yaml#L97-L105)): Verified **`605 MiB`** of irreplaceable SocialSchools photo/event `.zip` archives (`/data/socialschools` `370 MiB` active through Dec 19 + `/data/backup` `235 MiB` older Jun–Jul copies). **Now protected off-site via Hyper Backup** *(added `2026-12-27`)*; its PostgreSQL DB is also backed up via CNPG. Optional later cleanup: verify whether `/data/backup` is an old duplicate and consider moving `nbot` to `backup` (or `longhorn`) to avoid the `k8s-nobkp` PVC-UUID checkbox exception.
   - **Optional NAS cleanup**: 5 leftover pre-existing `archived-*` PVC folders (`k8s-backup`: 3, `k8s-nobkp`: 2) plus the 6 `archived-home-assistant-*` folders (safe to delete after ~`2027-01-01` evening, 48h post-migration).

## Proposed Changes / Step-by-Step Plan

### Part A: Harden Synology Hyper Backup (`Google Drive 1`)
1. ~~**Reschedule off-site backup** from `04:40` to `12:00` local daily~~ — **Done (`2027-01-01`)**.
2. ~~**Enable recurring Backup Integrity Check**~~ — **Done (`2027-01-01`)**, scheduled weekly on Saturdays at `09:30` local (first run `2027-01-02`).
3. **Confirm Google Drive target & Rotation** *(remaining)*: Verify `Target` shows `Online` after the `12:00` run and check the **Rotation** tab to confirm versioned retention (e.g., Smart Recycle) is active.
4. ~~**Uncheck `paperless-paperless-consume-pvc-61dc15e9-fa15-4e2b-a74e-9cf29af69cea`** under `k8s-nobkp`~~ — **Done (`2027-01-01`)**.
5. ~~**Decide on client-side encryption**~~ — **Done (`2027-01-01`)**: Google account encryption accepted as sufficient (documented in [docs/backup_architecture.md](../docs/backup_architecture.md)).
6. *(Optional)* Delete the 5 stale `archived-*` PVC directories on the NAS (plus the 6 `archived-home-assistant-*` folders after the 48h mark on `2027-01-01` evening).
7. ~~**Update [docs/backup_architecture.md](../docs/backup_architecture.md)**~~ — **Done (`2027-01-01`)**.

### Part B: Migrate Home Assistant Stack PVCs to `longhorn` — **Done (`2027-01-01`)**

All 6 PVCs moved from `secondary` (NFS `k8s-nobkp`) to `longhorn` (`RWO`, `Retain`, `2` replicas, automatically backed up nightly to `k8s-backup/longhorn` → Google Drive).

- **Step 0 — Pause ArgoCD Auto-Sync**: **Done** (disabled via ArgoCD UI; confirmed live `automated.enabled: false`).
- **Step 1 — `esphome`**: **Done (`2026-12-27`)** — `esphome-data` (`380 KiB` → `longhorn` `2Gi`, `pvc-55177c0b-a314-4cc5-bb12-3dd841e408dd`).
- **Step 2 — `mosquitto`**: **Done (`2026-12-27`)** — `mosquitto-data` (`552 KiB` → `longhorn` `1Gi`, `chown -R 1883:1883 /dst`, `pvc-82a40522-2bc0-485f-861c-099c42aa93d5`).
- **Step 3 — `matter-server`**: **Done (`2026-12-27`)** — `matter-server-data` (`1.9 MiB` → `longhorn` `1Gi`, `pvc-2142a819-8425-4ca3-8651-09e44be0689f`).
- **Step 4 — `zigbee2mqtt`**: **Done (`2026-12-27`)** — `zigbee2mqtt-data` (`78.6 MiB` → `longhorn` `1Gi`, `pvc-c9c230c9-e602-4cbc-92e8-3cc2605160e4`).
- **Step 5 — `home-assistant` + `code-server`**: **Done (`2026-12-29`)** — `home-assistant-data` (`1.1 GiB` → `962.2 MiB` after excluding stale `.nfs*` & `@eaDir`, `longhorn` `3Gi`, `pvc-2f56e0a7-a988-4e24-8388-ff0d4cd0eb27`; all 60 real `.storage` files verified intact) and `code-server-data` (`296 MiB` → `longhorn` `2Gi`, `pvc-426aac3a-1597-483b-8c6d-112eb793910f`). HA REST API `/api/` verified healthy.
- **Step 6 — Merge PR, Re-enable ArgoCD & Verify**: **Done (`2027-01-01`)** — PR merged (`77b30f1`), ArgoCD `home-assistant` re-enabled (`Synced` / `Healthy`, `prune: true, selfHeal: true`), `backup-daily-29978040` succeeded (`Complete 1/1` in `2m44s`), and all 6 volumes verified `Completed` in `backupvolumes.longhorn.io` with `0` failed backups cluster-wide. *(Delete `archived-home-assistant-*` folders on NAS after 48h fallback window.)*

### Part C: Clean Up Paperless-ngx PVCs, Review `nbot` & Verify DR Bootstrap Keys
1. **Paperless-ngx**:
   - Keep `paperless-media` (`275 MiB`) on the NAS so PDFs remain backed up off-site as plain readable files without consuming tight cluster NVMe headroom ([actions/01](../actions/01-ssd-endurance-and-btrfs-write-amplification.md)). Optionally migrate it from `secondary` (`k8s-nobkp`) to `backup` (`k8s-backup`) later to remove the `k8s-nobkp` checkbox exception.
   - Either **remove** the unused, empty `paperless-export` (`20Gi`, `backup`) PVC (and uncheck it in Hyper Backup), **or** add a daily `document_exporter` CronJob only if DB-independent portable exports (`manifest.json` + PDFs) are wanted.
2. **`nbot`**:
   - **Done (`2026-12-27`)**: Added `nbot-nbot-pvc-06df3a17-2f8f-42b2-b3d7-df399e8a4871` (`605 MiB` SocialSchools photo archives) to Hyper Backup.
   - *Optional follow-up*: Check whether `/data/backup` (`235 MiB`, Jun–Jul) is a pre-migration duplicate of `/data/socialschools` (`370 MiB`), and consider migrating `nbot` to `backup` (or `longhorn`) to avoid the `k8s-nobkp` PVC-UUID checkbox exception.
3. **Out-of-band recovery keys**: Confirm off-cluster copies (outside Vaultwarden) exist for the SOPS `age` private key (`~/.config/sops/age/keys.txt`) and `postgres-superuser` / `postgres-app` (see [actions-2/04](./04-database-least-privilege-dr-secrets-and-tuning.md)).

## Verification

- [x] Hyper Backup `Google Drive 1` rescheduled outside `01:00–08:30` local (**daily `12:00` local**).
- [x] Weekly Integrity Check enabled (**Saturdays `09:30` local**; first run `2027-01-02`).
- [x] `paperless-consume` unchecked in Hyper Backup.
- [x] Encryption decision recorded (Google account encryption accepted).
- [x] All 6 Home Assistant stack PVCs bound to `longhorn`, ArgoCD `Synced`/`Healthy`, and verified `Completed` in `backupvolumes.longhorn.io` (`0` failed backups cluster-wide).
- [x] `nbot` (`605 MiB` SocialSchools archives) added to Hyper Backup.
- [x] [docs/backup_architecture.md](../docs/backup_architecture.md) updated with final schedules, timezone behavior, and scopes.
- [ ] Confirm Hyper Backup `Target: Online` and **Rotation** tab (versioned retention) after the `12:00` run, and confirm Saturday's first Integrity Check passes.
- [ ] Decide on removing unused `0 B` `paperless-export` PVC (and unchecking in Hyper Backup).
- [ ] Confirm off-cluster copy of SOPS `age` key (`~/.config/sops/age/keys.txt`).
- [ ] *(Optional)* Prune stale `archived-*` NAS folders (incl. `archived-home-assistant-*` after ~`2027-01-01` evening).

## Risks & Dependencies

- **Stateful migration coordination**: Follow `AGENTS.md` Rule 11 — disable ArgoCD auto-sync on `home-assistant` (and `paperless`/`nbot` if modified) before scaling down or migrating PVCs, and keep the old `secondary` directories on the NAS as a fallback until verified for 48h.
- **Home Assistant `code-server` sidecar**: Confirm `home-assistant` and `code-server` remain in the same Pod when moving `home-assistant-data` to `RWO` Longhorn; `esphome`, `zigbee2mqtt`, `matter-server`, and `mosquitto` are already single-pod workloads compatible with `RWO` + `strategy: Recreate`.
- **`home-assistant-data` sizing pitfall (`1.1 GiB > 1Gi`)**: NFS ignores PVC size requests, so `home-assistant-data` silently grew to `1.1 GiB` (mostly `/config/backups`). It **must** be provisioned at `3Gi` on `longhorn` (ext4 enforces size strictly), and stale `.nfs*` / `@eaDir` files should be excluded during copy.
- **`mosquitto-data` ownership pitfall (`uid=1883`)**: Synology NFS squashes files to `1024:100`, while Mosquitto runs as `mosquitto` (`uid=1883`) with `0600 mosquitto.db`. The copy step **must** run `chown -R 1883:1883 /dst` on ext4 or Mosquitto will fail to read/write its persistence DB.
- **Hyper Backup encryption caveat**: Synology Hyper Backup only supports enabling client-side encryption when creating a **new** backup task (not retroactively on `Google Drive 1`), which would require an initial re-upload and keeping the `.pem`/passphrase safely outside the cluster and Vaultwarden.
