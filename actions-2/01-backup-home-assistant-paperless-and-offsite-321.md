# Back Up Home Assistant, Paperless & Plan 3-2-1 Off-Site Backups

- **Priority**: Critical
- **Category**: Storage / Backups / Disaster Recovery
- **Type**: GitOps PR + NAS / Stateful Migration
- **Status**: Todo
- **Related Files**:
  - [k8s/02_storage/01_nfs-storage/values/secondary-nobkp.yaml](../k8s/02_storage/01_nfs-storage/values/secondary-nobkp.yaml)
  - [k8s/02_storage/01_nfs-storage/values/backup.yaml](../k8s/02_storage/01_nfs-storage/values/backup.yaml)
  - [k8s/02_storage/02_longhorn-storage/longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml)
  - [k8s/10_apps/01_home-assistant/base/](../k8s/10_apps/01_home-assistant/base/)
  - [k8s/10_apps/13_paperless/values/paperless.values.yaml](../k8s/10_apps/13_paperless/values/paperless.values.yaml)
  - [k8s/10_apps/10_nbot/values/nbot.values.yaml](../k8s/10_apps/10_nbot/values/nbot.values.yaml)

## Problem & Observed Evidence

1. **Critical Stateful Applications Stored on `secondary` (`/volume1/k8s-nobkp`) With Zero Backup Coverage**:
   - [secondary-nobkp.yaml](../k8s/02_storage/01_nfs-storage/values/secondary-nobkp.yaml#L2-L5) maps StorageClass `secondary` to `192.168.1.110:/volume1/k8s-nobkp` (excluded from NAS backups and outside Longhorn's daily/weekly/monthly backup jobs).
   - **Home Assistant stack** — all 6 PVCs use `storageClassName: secondary`:
     - `home-assistant-data` (`1Gi` — `/config` YAML, `.storage/`, automations, integrations)
     - `zigbee2mqtt-data` (`500Mi` — Zigbee network keys, coordinator backup, device pairings)
     - `matter-server-data` (`500Mi` — Matter fabric keys & commissioned devices)
     - `esphome-data` (`2Gi` — ESPHome device YAML & encryption keys)
     - `mosquitto-data` (`500Mi` — MQTT persistence)
     - `code-server-data` (`2Gi`)
   - **Paperless-ngx scanned documents** ([paperless.values.yaml](../k8s/10_apps/13_paperless/values/paperless.values.yaml#L118-L149)): `paperless-media` (`50Gi`, original & archived PDFs) uses `storageClass: secondary`. While a `paperless-export` PVC (`20Gi`) exists on `storageClass: backup`, **no CronJob runs `document_exporter`** to populate it, so the `backup` PVC remains empty unless triggered manually.
   - **`nbot`** ([nbot.values.yaml](../k8s/10_apps/10_nbot/values/nbot.values.yaml#L98-L105)): `nbot` PVC (`10Gi`) uses `storageClass: secondary`.
2. **Single On-Site 2012-Era NAS SPOF (No 3-2-1 Off-Site Backup)**:
   - Every Longhorn volume backup (`nfs://192.168.1.110:/volume1/k8s-backup/longhorn`), every CNPG PostgreSQL `VolumeSnapshot` backup (`longhorn-backup-vsc`), and all live NFS PVs reside on the same single on-site Synology DS412+ (`192.168.1.110`).
   - A DS412+ hardware/RAID failure, accidental deletion/ransomware, or site event destroys live NFS volumes and all Kubernetes backups simultaneously.

## Proposed Changes / Step-by-Step Plan

### Part A: Protect Home Assistant Stack Configs
1. Decide target storage class for the 5 stateful Home Assistant PVCs (`home-assistant-data`, `zigbee2mqtt-data`, `matter-server-data`, `esphome-data`, `mosquitto-data`):
   - **Option 1 (Recommended)**: Migrate them to **`longhorn`** (`RWO`, `Retain`, `Recreate` strategy) so they automatically inherit Longhorn's daily/weekly/monthly backup jobs and survive NAS reboots! Note: if `code-server` sidecar shares `home-assistant-data` inside the same Pod, `RWO` works cleanly because both containers run in the same Pod on the same node.
   - **Option 2**: Migrate them to StorageClass **`backup`** (`192.168.1.110:/volume1/k8s-backup`) if RWX access is preferred.
2. Perform a guided stateful migration (pause ArgoCD auto-sync on `home-assistant`, scale down deployments, copy data preserving permissions/hidden `.storage` files into the new PVCs, commit updated PVC manifests via feature branch PR, re-enable sync, verify).

### Part B: Protect Paperless-ngx Documents & Review `nbot`
1. **Paperless-ngx**:
   - Either migrate `paperless-media` (`50Gi`) from `secondary` to `backup` (or Longhorn if capacity permits after [actions/01](../actions/01-ssd-endurance-and-btrfs-write-amplification.md)), **AND/OR** add a daily `CronJob` (or sidecar timer) running `document_exporter /usr/src/paperless/export --delete --no-progress-bar` so `paperless-export` (`storageClass: backup`) always holds a consistent, self-contained archive of all PDFs + metadata.
   - Also check `paperless-export` size (`20Gi` vs `paperless-media` `50Gi` — expand `paperless-export` if actual media usage approaches 20Gi).
2. **`nbot`**: Review whether `nbot`'s `10Gi` `secondary` PVC contains irreplaceable data (move to `longhorn` or `backup` if so; document as ephemeral/recreatable if not).

### Part C: Implement 3-2-1 Off-Site Backup Replication
1. Choose an encrypted off-site target (e.g., **Backblaze B2**, **Cloudflare R2**, **Hetzner Storage Box**, or a remote Synology/Restic target).
2. Configure automated encrypted off-site replication of `/volume1/k8s-backup` (which already contains Longhorn backups, CNPG VolumeSnapshot backups, and Paperless exports):
   - **Option 1 (Lowest cluster overhead)**: Configure **Synology Hyper Backup** (client-side encrypted) or a scheduled `rclone`/`restic` sync on the DS412+ (or a lightweight K8s `CronJob` mounting `/volume1/k8s-backup` read-only) pushing daily to B2/R2 with lifecycle retention.
   - **Option 2 (Longhorn native)**: Add a secondary S3-compatible Longhorn `BackupTarget` (supported in Longhorn v1.8+) for critical volumes (`vaultwarden`, `actual`, `postgres`, `home-assistant`, `paperless`).
3. Add a VictoriaMetrics alert or Healthchecks.io ping for off-site backup job completion/staleness.

## Verification

- Verify Home Assistant PVCs are bound to `longhorn` (or `backup`) and appear in `kubectl get backupvolumes.longhorn.io -n longhorn-system` after the next daily run:
  ```bash
  kubectl get pvc -n home-assistant -n paperless -n nbot
  ```
- Verify Paperless `document_exporter` CronJob succeeds and populates `/usr/src/paperless/export`.
- Verify at least one encrypted off-site backup snapshot exists remotely and test decrypting/listing files from it.

## Risks & Dependencies

- **Stateful migration coordination**: Follow `AGENTS.md` Rule 11 — disable ArgoCD auto-sync on `home-assistant` / `paperless` before scaling down or migrating PVCs, and keep the old `secondary` directories on the NAS as a fallback until verified for 48h.
- **Home Assistant `code-server` sidecar**: Confirm `home-assistant` and `code-server` remain in the same Pod if moving `home-assistant-data` to `RWO` Longhorn; `esphome`, `zigbee2mqtt`, `matter-server`, and `mosquitto` are already single-pod workloads compatible with `RWO` + `strategy: Recreate`.
