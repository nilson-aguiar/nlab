# Back Up Home Assistant Stack, Clean Up Paperless & Harden NAS Hyper Backup

- **Priority**: Critical
- **Category**: Storage / Backups / Disaster Recovery
- **Type**: GitOps PR + NAS / Stateful Migration
- **Status**: Todo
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

Updated **2026-12-29** after migrating all 6 Home Assistant stack PVCs to `longhorn` (documented in [docs/backup_architecture.md](../docs/backup_architecture.md)):

1. **Synology Hyper Backup (`Google Drive 1`) Already Provides Off-Site 3-2-1, But Has Active Reliability & Security Gaps**:
   - The DS412+ already runs a daily Hyper Backup job (`Google Drive 1` → Google Drive `Synology-bkp/bkp`) covering `k8s-backup/longhorn`, `k8s-backup/Home-assistant`, `k8s-backup/paperless-paperless-export-*`, `k8s-nobkp/paperless-paperless-media-*` (plus `paperless-consume`), and `k8s-nobkp/nbot-nbot-pvc-06df3a17-...` *(added `2026-12-27`)*.
   - **Critical schedule collision at `04:40` local** (observed finishing at `05:10` on `2026-12-22`): overlaps directly with Longhorn's daily/weekly backups (`03:00 UTC` = `04:00 CET` / `05:00 CEST`) and `snapshot-cleanup` (`04:00 UTC` = `05:00 CET` / `06:00 CEST`), and runs **before** Home Assistant Core's daily automatic backup (`04:43 UTC` = `05:43 CET`), CNPG's `postgres-daily` (`05:30 UTC` = `06:30 CET` / `07:30 CEST`), and `postgres-backup-prune` (`08:00` local). Reading `/volume1/k8s-backup/longhorn` while Longhorn writes/prunes block files risks an inconsistent/unrestorable Longhorn backupstore in Google Drive and misses each morning's HA and PostgreSQL backups.
   - **Client-side encryption is disabled** (grey padlock with `×` in *Task Settings*), leaving Paperless PDFs, Home Assistant configs/tokens, `nbot` school photos, and Longhorn volumes readable in Google Drive without a client-side key.
   - **`Integrity check: Not performed yet`** — backup readability on Google Drive has not been verified.
   - **`Target: ● Off-line`** appeared in the UI when inspected (likely transient reconnect since the `05:10` backup succeeded — needs quick confirmation that OAuth is healthy), and **Rotation** settings need verification.
2. **Home Assistant Stack PVCs — Migrated to `longhorn` (`2026-12-27`–`2026-12-29`)**:
   - All 6 PVCs were previously on `storageClassName: secondary` (`/volume1/k8s-nobkp`, `archiveOnDelete: "true"`) and unchecked in Hyper Backup. Steps 0–5 migrated every workload onto `longhorn` (`RWO`, `Retain`, `2` replicas); awaiting PR merge, ArgoCD auto-sync re-enable, and overnight `backup-daily` verification:

     | PVC | Previous `secondary` | Actual Used | Runtime UID | Live `longhorn` Size | Live Longhorn PV |
     | :--- | :--- | :--- | :--- | :--- | :--- |
     | `esphome-data` | `2Gi` | `380 KiB` | `0` (`root`) | **`2Gi`** | `pvc-55177c0b-a314-4cc5-bb12-3dd841e408dd` |
     | `mosquitto-data` | `500Mi` | `552 KiB` | **`1883` (`mosquitto`)** | **`1Gi`** | `pvc-82a40522-2bc0-485f-861c-099c42aa93d5` |
     | `matter-server-data` | `500Mi` | `1.9 MiB` | `0` (`root`) | **`1Gi`** | `pvc-2142a819-8425-4ca3-8651-09e44be0689f` |
     | `zigbee2mqtt-data` | `500Mi` | `78.6 MiB` | `0` (`root`) | **`1Gi`** | `pvc-c9c230c9-e602-4cbc-92e8-3cc2605160e4` |
     | `home-assistant-data` | `1Gi` | **`1.1 GiB`** | `0` (`root`) | **`3Gi`** | `pvc-2f56e0a7-a988-4e24-8388-ff0d4cd0eb27` |
     | `code-server-data` | `2Gi` | `296 MiB` | `0` (`root`) | **`2Gi`** | `pvc-426aac3a-1597-483b-8c6d-112eb793910f` |

   - Home Assistant Core continues running daily automatic backups at `04:43 UTC` (`~225 MiB` `.tar`) with the Synology DSM (`ds412`) integration connected (`k8s-backup/Home-assistant`). Now all 4 companion pods (`zigbee2mqtt`, `matter-server`, `esphome`, `mosquitto`) plus `home-assistant` and `code-server` are automatically protected by Longhorn's recurring backup jobs → `k8s-backup/longhorn` → Google Drive.
3. **Paperless-ngx & `nbot` Hygiene**:
   - **Paperless-ngx** ([paperless.values.yaml](../k8s/10_apps/13_paperless/values/paperless.values.yaml#L106-L150)): Already protected off-site! Verified sizes: `paperless-media` **`275 MiB`** (checked directly in Hyper Backup under `k8s-nobkp` as plain readable PDFs), `paperless-data` **`22 MiB`** (`longhorn`), `paperless-consume` **`0 B`** (empty), `paperless-export` **`0 B`** (empty since Nov 2), and the `paperless` DB is backed up via CNPG → `longhorn`. No `document_exporter` CronJob is strictly required unless DB-independent portable exports (`manifest.json` + PDFs) are desired. Remaining cleanups:
     - `paperless-paperless-consume-pvc-61dc15e9-...` (empty transient inbox) is unnecessarily checked in Hyper Backup.
     - `paperless-export` (`20Gi`, `storageClass: backup`) is checked but empty/unused.
     - Selecting `paperless-media` by its PVC UUID folder under `k8s-nobkp` is fragile if the PVC is ever recreated with a new UUID.
   - **`nbot`** ([nbot.values.yaml](../k8s/10_apps/10_nbot/values/nbot.values.yaml#L97-L105)): Verified **`605 MiB`** of irreplaceable SocialSchools photo/event `.zip` archives (`/data/socialschools` `370 MiB` active through Dec 19 + `/data/backup` `235 MiB` older Jun–Jul copies). **Now protected off-site via Hyper Backup** *(added `2026-12-27`)*; its PostgreSQL DB is also backed up via CNPG. Optional later cleanup: verify whether `/data/backup` is an old duplicate and consider moving `nbot` to `backup` (or `longhorn`) to avoid the `k8s-nobkp` PVC-UUID checkbox exception.
   - **Optional NAS cleanup**: 5 leftover `archived-*` PVC folders exist across `k8s-backup` (3) and `k8s-nobkp` (2).

## Proposed Changes / Step-by-Step Plan

### Part A: Harden Synology Hyper Backup (`Google Drive 1`) Immediately
1. **Reschedule off-site backup** from `04:40` to **`09:30`–`10:00` local** (or evening, e.g., **`22:00`**), cleanly outside the `01:00–08:30` Longhorn/CNPG write and prune window.
2. **Enable recurring Backup Integrity Check** (weekly or monthly, including data check) and run one immediately.
3. **Confirm Google Drive target & Rotation**: Verify `Target` shows `Online` (OAuth token valid) and check the **Rotation** tab to confirm versioned retention (e.g., Smart Recycle) is active.
4. **Uncheck `paperless-paperless-consume-pvc-61dc15e9-fa15-4e2b-a74e-9cf29af69cea`** under `k8s-nobkp`.
5. **Decide on client-side encryption**: Hyper Backup cannot enable encryption retroactively on an existing task — either create a new encrypted Google Drive task (storing the `.pem` key/passphrase outside Vaultwarden) or explicitly accept Google-account-only encryption and note it in [docs/backup_architecture.md](../docs/backup_architecture.md).
6. *(Optional immediate stopgap)* Tick the 5 stateful Home Assistant PVCs under `k8s-nobkp` (`home-assistant-data`, `zigbee2mqtt-data`, `matter-server-data`, `esphome-data`, `mosquitto-data`) while planning Part B.
7. *(Optional)* Delete the 5 stale `archived-*` PVC directories on the NAS if no longer needed.
8. **Update [docs/backup_architecture.md](../docs/backup_architecture.md)** to reflect the final schedule, encryption status, rotation settings, and integrity check cadence.

### Part B: Migrate Home Assistant Stack PVCs to `longhorn` (One Workload at a Time)

All 6 PVCs move from `secondary` (NFS `k8s-nobkp`) to `longhorn` (`RWO`, `Retain`, `2` replicas, automatically backed up nightly to `k8s-backup/longhorn` → Google Drive). Follow `AGENTS.md` Rule 11 strictly — pause for confirmation after each workload.

#### Step 0 — Pause ArgoCD Auto-Sync & Confirm Storage Safety
1. Disable automated sync on `Application/home-assistant` so ArgoCD does not revert or recreate scaled-down Deployments/PVCs during migration:
   ```bash
   kubectl patch app home-assistant -n argocd --type merge -p '{"spec":{"syncPolicy":null}}'
   ```
2. Confirm StorageClass safety policies (verified live `2026-12-27`):
   - `secondary` has `archiveOnDelete: "true"` — deleting an old `secondary` PVC keeps an untouched `archived-home-assistant-<pvc>-pvc-...` directory on the NAS as a fallback.
   - `longhorn` has `reclaimPolicy: Retain` — deleting a temporary staging PVC keeps its PV and Longhorn volume intact.

#### Migration Progress — Steps 0–5 Done (`2026-12-27`–`2026-12-29`)
- **Step 0 — Pause ArgoCD Auto-Sync**: **Done** (disabled via ArgoCD UI; confirmed live `automated.enabled: false`).
- **Step 1 — `esphome`**: **Done (`2026-12-27`)** — `esphome-data` (`380 KiB` → `longhorn` `2Gi`, `pvc-55177c0b-a314-4cc5-bb12-3dd841e408dd`).
- **Step 2 — `mosquitto`**: **Done (`2026-12-27`)** — `mosquitto-data` (`552 KiB` → `longhorn` `1Gi`, `chown -R 1883:1883 /dst`, `pvc-82a40522-2bc0-485f-861c-099c42aa93d5`).
- **Step 3 — `matter-server`**: **Done (`2026-12-27`)** — `matter-server-data` (`1.9 MiB` → `longhorn` `1Gi`, `pvc-2142a819-8425-4ca3-8651-09e44be0689f`).
- **Step 4 — `zigbee2mqtt`**: **Done (`2026-12-27`)** — `zigbee2mqtt-data` (`78.6 MiB` → `longhorn` `1Gi`, `pvc-c9c230c9-e602-4cbc-92e8-3cc2605160e4`).
- **Step 5 — `home-assistant` + `code-server`**: **Done (`2026-12-29`)** — `home-assistant-data` (`1.1 GiB` → `962.2 MiB` after excluding stale `.nfs*` & `@eaDir`, `longhorn` `3Gi`, `pvc-2f56e0a7-a988-4e24-8388-ff0d4cd0eb27`; all 60 real `.storage` files verified intact) and `code-server-data` (`296 MiB` → `longhorn` `2Gi`, `pvc-426aac3a-1597-483b-8c6d-112eb793910f`). HA REST API `/api/` verified healthy.

#### Step 6 — Merge PR, Re-enable ArgoCD & Verify *(Remaining)*
1. Merge the `feat/ha-longhorn-migration` PR containing the 5 updated `pvc.yaml` manifests across [k8s/10_apps/01_home-assistant/base/](../k8s/10_apps/01_home-assistant/base/).
2. Re-enable ArgoCD auto-sync (`prune: true, selfHeal: true`) on `home-assistant` and verify `Synced` + `Healthy`.
3. After the next nightly `backup-daily` run (`03:00 UTC`), confirm all 6 volumes appear in `kubectl get backupvolumes.longhorn.io -n longhorn-system`.
4. Keep `archived-home-assistant-*` folders on the NAS for at least 48h as fallback before cleaning them up.

### Part C: Clean Up Paperless-ngx PVCs, Review `nbot` & Verify DR Bootstrap Keys
1. **Paperless-ngx**:
   - Keep `paperless-media` (`275 MiB`) on the NAS so PDFs remain backed up off-site as plain readable files without consuming tight cluster NVMe headroom ([actions/01](../actions/01-ssd-endurance-and-btrfs-write-amplification.md)). Optionally migrate it from `secondary` (`k8s-nobkp`) to `backup` (`k8s-backup`) later to remove the `k8s-nobkp` checkbox exception.
   - Either **remove** the unused, empty `paperless-export` (`20Gi`, `backup`) PVC (and uncheck it in Hyper Backup), **or** add a daily `document_exporter` CronJob only if DB-independent portable exports (`manifest.json` + PDFs) are wanted.
2. **`nbot`**:
   - **Done (`2026-12-27`)**: Added `nbot-nbot-pvc-06df3a17-2f8f-42b2-b3d7-df399e8a4871` (`605 MiB` SocialSchools photo archives) to Hyper Backup.
   - *Optional follow-up*: Check whether `/data/backup` (`235 MiB`, Jun–Jul) is a pre-migration duplicate of `/data/socialschools` (`370 MiB`), and consider migrating `nbot` to `backup` (or `longhorn`) to avoid the `k8s-nobkp` PVC-UUID checkbox exception.
3. **Out-of-band recovery keys**: Confirm off-cluster copies (outside Vaultwarden) exist for the SOPS `age` private key (`~/.config/sops/age/keys.txt`), `postgres-superuser` / `postgres-app` (see [actions-2/04](./04-database-least-privilege-dr-secrets-and-tuning.md)), and the Hyper Backup encryption `.pem`/passphrase (if enabled).

## Verification

- Confirm Hyper Backup `Google Drive 1` shows:
  - Schedule outside `01:00–08:30` local (`09:30+` or `22:00`), `Target: Online`, versioned Rotation enabled, and a passing Integrity Check.
  - `paperless-consume` unchecked (and `paperless-export` unchecked if removed).
- Verify Home Assistant PVCs are bound to `longhorn` and appear in `kubectl get backupvolumes.longhorn.io -n longhorn-system` after the next daily run:
  ```bash
  kubectl get pvc -n home-assistant
  kubectl get pvc -n paperless
  kubectl get pvc -n nbot
  ```
- Confirm `nbot`'s `/data` decision, `paperless-export` decision, and final Hyper Backup settings are updated in [docs/backup_architecture.md](../docs/backup_architecture.md).

## Risks & Dependencies

- **Stateful migration coordination**: Follow `AGENTS.md` Rule 11 — disable ArgoCD auto-sync on `home-assistant` (and `paperless`/`nbot` if modified) before scaling down or migrating PVCs, and keep the old `secondary` directories on the NAS as a fallback until verified for 48h.
- **Home Assistant `code-server` sidecar**: Confirm `home-assistant` and `code-server` remain in the same Pod when moving `home-assistant-data` to `RWO` Longhorn; `esphome`, `zigbee2mqtt`, `matter-server`, and `mosquitto` are already single-pod workloads compatible with `RWO` + `strategy: Recreate`.
- **`home-assistant-data` sizing pitfall (`1.1 GiB > 1Gi`)**: NFS ignores PVC size requests, so `home-assistant-data` silently grew to `1.1 GiB` (mostly `/config/backups`). It **must** be provisioned at `3Gi` on `longhorn` (ext4 enforces size strictly), and stale `.nfs*` / `@eaDir` files should be excluded during copy.
- **`mosquitto-data` ownership pitfall (`uid=1883`)**: Synology NFS squashes files to `1024:100`, while Mosquitto runs as `mosquitto` (`uid=1883`) with `0600 mosquitto.db`. The copy step **must** run `chown -R 1883:1883 /dst` on ext4 or Mosquitto will fail to read/write its persistence DB.
- **Hyper Backup encryption caveat**: Synology Hyper Backup only supports enabling client-side encryption when creating a **new** backup task (not retroactively on `Google Drive 1`), which would require an initial re-upload and keeping the `.pem`/passphrase safely outside the cluster and Vaultwarden.
