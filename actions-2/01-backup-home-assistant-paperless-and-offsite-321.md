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

Updated **2026-12-22** after auditing Synology DS412+ Hyper Backup settings (documented in [docs/backup_architecture.md](../docs/backup_architecture.md)):

1. **Synology Hyper Backup (`Google Drive 1`) Already Provides Off-Site 3-2-1, But Has Active Reliability & Security Gaps**:
   - The DS412+ already runs a daily Hyper Backup job (`Google Drive 1` → Google Drive `Synology-bkp/bkp`) covering `k8s-backup/longhorn`, `k8s-backup/Home-assistant`, `k8s-backup/paperless-paperless-export-*`, and `k8s-nobkp/paperless-paperless-media-*` (plus `paperless-consume`).
   - **Critical schedule collision at `04:40` local** (observed finishing at `05:10` on `2026-12-22`): overlaps directly with Longhorn's daily/weekly backups (`03:00 UTC` = `04:00 CET` / `05:00 CEST`) and `snapshot-cleanup` (`04:00 UTC` = `05:00 CET` / `06:00 CEST`), and runs **before** CNPG's `postgres-daily` (`05:30 UTC` = `06:30 CET` / `07:30 CEST`) and `postgres-backup-prune` (`08:00` local). Reading `/volume1/k8s-backup/longhorn` while Longhorn writes/prunes block files risks an inconsistent/unrestorable Longhorn backupstore in Google Drive and leaves PostgreSQL backups a day behind.
   - **Client-side encryption is disabled** (grey padlock with `×` in *Task Settings*), leaving Paperless PDFs, Home Assistant configs/tokens, and Longhorn volumes readable in Google Drive without a client-side key.
   - **`Integrity check: Not performed yet`** — backup readability on Google Drive has not been verified.
   - **`Target: ● Off-line`** appeared in the UI when inspected (likely transient reconnect since the `05:10` backup succeeded — needs quick confirmation that OAuth is healthy), and **Rotation** settings need verification.
2. **Home Assistant Stack PVCs (`k8s-nobkp`) Have Zero Longhorn or Off-Site Backup**:
   - All 6 PVCs use `storageClassName: secondary` (`/volume1/k8s-nobkp`) and are **unchecked** in Hyper Backup:
     - `home-assistant-data` (`1Gi` — `/config` YAML, `.storage/`, automations, integrations)
     - `zigbee2mqtt-data` (`500Mi` — Zigbee network keys, coordinator backup, device pairings)
     - `matter-server-data` (`500Mi` — Matter fabric keys & commissioned devices)
     - `esphome-data` (`2Gi` — ESPHome device YAML & encryption keys)
     - `mosquitto-data` (`500Mi` — MQTT persistence)
     - `code-server-data` (`2Gi` — VS Code state)
   - Although `k8s-backup/Home-assistant` is checked in Hyper Backup (verify what writes to it and whether it is fresh), Home Assistant Core in Kubernetes does **not** back up standalone pods (`zigbee2mqtt`, `matter-server`, `esphome`, `mosquitto`). Losing the NAS today would mean losing Zigbee pairings/keys, Matter fabric keys, and ESPHome configs/encryption keys.
3. **Paperless-ngx & `nbot` Hygiene**:
   - **Paperless-ngx** ([paperless.values.yaml](../k8s/10_apps/13_paperless/values/paperless.values.yaml#L106-L150)): Already protected off-site! `paperless-media` (`50Gi`, original & archived PDFs) is checked directly in Hyper Backup under `k8s-nobkp` as plain readable files, `paperless-data` (`10Gi`) is on `longhorn`, and the `paperless` DB is backed up via CNPG → `longhorn`. No `document_exporter` CronJob is strictly required unless DB-independent portable exports (`manifest.json` + PDFs) are desired. Remaining cleanups:
     - `paperless-paperless-consume-pvc-61dc15e9-...` (transient inbox) is unnecessarily checked in Hyper Backup.
     - `paperless-export` (`20Gi`, `storageClass: backup`) is checked but unused.
     - Selecting `paperless-media` by its PVC UUID folder under `k8s-nobkp` is fragile if the PVC is ever recreated with a new UUID.
   - **`nbot`** ([nbot.values.yaml](../k8s/10_apps/10_nbot/values/nbot.values.yaml#L97-L105)): `nbot-nbot-pvc-06df3a17-...` (`10Gi`, `secondary`) is unchecked in Hyper Backup (its PostgreSQL DB is already backed up via CNPG); review `/data` contents.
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

### Part B: Protect Home Assistant Stack PVCs (Migrate to `longhorn`)
1. Inspect `k8s-backup/Home-assistant` on the NAS to confirm what writes to it and whether it is still fresh/needed.
2. Migrate the 5 stateful PVCs (`home-assistant-data`, `zigbee2mqtt-data`, `matter-server-data`, `esphome-data`, `mosquitto-data`, ~4.5 GiB total; optionally `code-server-data`) from `secondary` to **`longhorn`** (`RWO`, `Retain`, `Recreate` strategy). They will automatically inherit Longhorn's daily/weekly/monthly backup jobs → `k8s-backup/longhorn` → Google Drive, survive NAS reboots, and stop relying on per-PVC Hyper Backup checkboxes. Note: `code-server` shares `home-assistant-data` inside the same Pod as `home-assistant`, so `RWO` works cleanly.
3. Perform a guided stateful migration following `AGENTS.md` Rule 11 (pause ArgoCD auto-sync on `home-assistant`, scale down deployments, copy data preserving permissions and hidden `.storage` files into the new PVCs, open a feature-branch PR with updated PVC manifests, re-enable sync, verify).

### Part C: Clean Up Paperless-ngx PVCs, Review `nbot` & Verify DR Bootstrap Keys
1. **Paperless-ngx**:
   - Keep `paperless-media` on the NAS so PDFs remain backed up off-site as plain readable files without consuming tight cluster NVMe headroom ([actions/01](../actions/01-ssd-endurance-and-btrfs-write-amplification.md)). Optionally migrate it from `secondary` (`k8s-nobkp`) to `backup` (`k8s-backup`) later to remove the `k8s-nobkp` checkbox exception.
   - Either **remove** the unused `paperless-export` (`20Gi`, `backup`) PVC (and uncheck it in Hyper Backup), **or** add a daily `document_exporter` CronJob only if DB-independent portable exports (`manifest.json` + PDFs) are wanted.
2. **`nbot`**: Review what lives inside `/data` on `nbot`'s `10Gi` `secondary` PVC — migrate to `longhorn` if irreplaceable, or document as ephemeral/recreatable in [docs/backup_architecture.md](../docs/backup_architecture.md).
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
- **Hyper Backup encryption caveat**: Synology Hyper Backup only supports enabling client-side encryption when creating a **new** backup task (not retroactively on `Google Drive 1`), which would require an initial re-upload and keeping the `.pem`/passphrase safely outside the cluster and Vaultwarden.
