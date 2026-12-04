# Replace Pre-Fail SSDs and Reduce Btrfs Write Amplification

- **Priority**: Critical
- **Category**: Hardware / Storage / NixOS
- **Type**: Hardware + NixOS Rebuild
- **Status**: Todo
- **Related Files**:
  - [nixos/disko-config.nix](../nixos/disko-config.nix)
  - [nixos/configuration.nix](../nixos/configuration.nix)
  - [k8s/02_storage/02_longhorn-storage/longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml)
  - [04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md)

## Problem & Observed Evidence

SMART telemetry collected via Longhorn (`kubectl get nodes.longhorn.io -n longhorn-system -o yaml`) on **2026-12-03** shows severe flash wear across all three nodes and an active pre-fail warning on `homelab-1`:

1. **All 3 NVMe Boot/Longhorn Drives (`CT500P3PSSD8`, Crucial P3 Plus 500GB QLC, rated 110 TBW) are around 200%+ `PercentageUsed`**:
   - `homelab-0` (`/dev/nvme0`): `PercentageUsed: 213`, `DataUnitsWritten: 594892606` (~304.6 TBW), `PowerOnHours: 16325`, `UnsafeShutdowns: 40`, `47°C`.
   - `homelab-1` (`/dev/nvme0`): `PercentageUsed: 196`, `DataUnitsWritten: 593555053` (~303.9 TBW), `PowerOnHours: 16921`, `UnsafeShutdowns: 28`, `44°C`.
   - `homelab-2` (`/dev/nvme0`): `PercentageUsed: 221`, `DataUnitsWritten: 613197634` (~314.0 TBW), `PowerOnHours: 16940`, `UnsafeShutdowns: 38`, `40°C`.
2. **`homelab-1` SATA SSD (`/dev/sda`, `INTEL SSDSC2BF240A4L` 240GB, `slower-ssd` at `/data`) is actively failing SMART**:
   - `id: 232 Available_Reservd_Space`: `value: 10`, `threshold: 10`, `whenFailed: now` (`rawValue: 0`).
   - `id: 170 Unknown_Attribute`: `value: 10`, `threshold: 10`, `whenFailed: now`.
   - `id: 199 UDMA_CRC_Error_Count`: `35` (commonly indicates a degraded SATA cable, backplane, or drive controller).
   - `Power_On_Hours: 16721`, `Power_Cycle_Count: 4404`.
3. **`homelab-2` SATA SSD (`/dev/sda`, `KINGSTON SA400S37240G` 240GB, `slower-ssd` at `/data`)**:
   - `SSD_Life_Left: 72%`, `Unsafe_Shutdown_Count: 523`, historical max temperature `69°C` (currently `36°C`).
4. **NVMe Longhorn capacity headroom is exhausted on `homelab-1` and tight on `homelab-2`**:
   - `homelab-1` NVMe: `storageAvailable: 142.6 GB` vs `storageReserved: 150.0 GB` (**-7.4 GB headroom**), so Longhorn cannot schedule new replicas onto `homelab-1`'s NVMe.
   - `homelab-2` NVMe: `storageAvailable: 165.2 GB` vs `storageReserved: 150.0 GB` (**+15.2 GB headroom**).
   - Each node's 500 GB NVMe only has ~76–120 GB of scheduled Longhorn replicas, meaning **~170–230 GB of non-Longhorn space** is consumed elsewhere on the root Btrfs filesystem (e.g., `/nix/store`, containerd images, k3s etcd snapshots, or unpurged Longhorn snapshots/logs).
5. **Write amplification from Btrfs CoW**:
   - [nixos/disko-config.nix](../nixos/disko-config.nix) formats both the NVMe `/` subvolume (`/rootfs`) and SATA `/data` as Btrfs without `nodatacow` or `noatime` on high-churn Kubernetes paths (`/var/lib/longhorn/`, `/var/lib/rancher/k3s/`). Copy-on-Write over Longhorn sparse image files, etcd, and PostgreSQL WAL dramatically amplifies SSD writes.
   - Five `stash` CronJobs also spawn 7,200 Pods/day (`04-refactor-stash-cronjobs.md`), driving continuous containerd rootfs and etcd writes.

## Proposed Changes / Step-by-Step Plan

### Phase 1: Immediately Evict & Replace `homelab-1` `/dev/sda` (`slower-ssd`)
1. **Verify backups first**: Ensure Longhorn backups on NFS (`nfs://192.168.1.110:/volume1/k8s-backup/longhorn`) are current for all volumes currently holding replicas on `homelab-1` `slower-ssd` (12 replicas, `~50.2 GB` scheduled).
2. **Evict `slower-ssd` on `homelab-1` via Longhorn UI (or Node spec)**:
   - Disable scheduling and set `evictionRequested: true` on `homelab-1` -> `slower-ssd` (`/data`) so Longhorn rebuilds those replicas onto `homelab-0` / `homelab-2`.
   - Wait until `scheduledReplica` on `homelab-1` `slower-ssd` is empty (`{}`) and all affected Longhorn volumes show `ROBUSTNESS: healthy`.
3. **Hardware replacement**:
   - Gracefully cordon/drain `homelab-1` (`kubectl drain homelab-1 --ignore-daemonsets --delete-emptydir-data` — review `Actions 07` and `11` first so PDBs or single-replica DNS pods don't block or cause an outage; `postgres-3` in `Action 02` is already rebuilt).
   - Power off `homelab-1`, replace `/dev/sda` AND inspect/swap the SATA data cable (to eliminate `UDMA_CRC_Error_Count` errors).
   - Format `/dev/sda` (consider `ext4` or `xfs` instead of CoW Btrfs if updating `disko-config.nix`, or re-create `/data` cleanly with `noatime,nodatacow` / `chattr +C /data`), remount, and re-add the disk in Longhorn if its UUID changes.

### Phase 2: Audit Non-Longhorn NVMe Disk Usage on All 3 Nodes
Run read-only diagnostics via SSH on each node to reclaim the ~200 GB of non-Longhorn NVMe space:
```bash
df -h / /var/lib/longhorn /data
sudo btrfs filesystem df /
sudo du -xhd2 /var/lib/rancher /nix/store /var/log | sort -h
sudo k3s crictl images
```
- If `/nix/store` is bloated, run `sudo nix-collect-garbage -d` (after confirming current generation boots cleanly).
- If unused container images or old etcd snapshots accumulate under `/var/lib/rancher/k3s/server/db/snapshots`, prune old snapshots safely (keeping recent ones) and verify k3s image GC thresholds.

### Phase 3: Budget & Plan High-Endurance NVMe Replacements + Filesystem Tuning
1. **Cut write churn in software first**: ~~Complete [04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md)~~ *(Done — 2026-12-04)* so the cluster stops creating 14,400 containers/day.
2. **Replace NVMe drives sequentially (`homelab-2` -> `homelab-0` -> `homelab-1`)**:
   - Prefer **TLC NVMe with high TBW (600–1200+ TBW)** or used enterprise U.2/M.2 SSDs with power-loss protection (PLP) rather than QLC consumer drives (`CT500P3PSSD8`).
   - Also address the `28–40` NVMe and `523` SATA unsafe shutdowns (consider a UPS / NUT integration if power interruptions occur).
3. **Eliminate Btrfs CoW on Kubernetes storage paths** when reinstalling or migrating disks in [nixos/disko-config.nix](../nixos/disko-config.nix):
   - Either use `ext4` / `xfs` with `noatime` for `/var/lib/longhorn` and `/data`, **or** keep Btrfs with dedicated subvolumes for `/var/lib/longhorn` and `/var/lib/rancher/k3s` using `mountOptions = [ "nodatacow" "noatime" ]` (or `chattr +C` on empty directories before populating data).
   - Update NixOS configs via a GitOps PR on a feature branch rebased on `origin/main` before running `sudo nixos-rebuild switch`.

## Verification

- Longhorn node disk status shows healthy SMART attributes on the new `/dev/sda` (`whenFailed` absent, `UDMA_CRC_Error_Count` not climbing) and positive NVMe headroom above `storageReserved`:
  ```bash
  kubectl get nodes.longhorn.io -n longhorn-system -o yaml
  ```
- All Longhorn volumes report `ROBUSTNESS: healthy`:
  ```bash
  kubectl get volumes.longhorn.io -n longhorn-system
  ```
- On each node, `/var/lib/longhorn` and `/data` show `noatime` / non-CoW (`lsattr -d /var/lib/longhorn /data` shows `C` if Btrfs, or `findmnt` confirms `ext4`/`xfs`).

## Risks & Dependencies

- **Data loss risk**: Never pull `/dev/sda` on `homelab-1` without evicting its Longhorn replicas first, and never drain a node while `argocd-redis` PDB blocks eviction ([11-argocd-drift-pdb-and-dex-cleanup.md](./11-argocd-drift-pdb-and-dex-cleanup.md)) or without checking single-replica DNS/PostgreSQL quorum.
- **CoW caveat**: Setting `nodatacow` or `chattr +C` on Btrfs only applies to *newly created* files/subvolumes; existing Longhorn replica files keep CoW unless recreated/copied into a `+C` directory.
- **Dependency**: ~~Fix [04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md)~~ *(Done — 2026-12-04)* before installing new NVMe drives so you don't burn endurance on the replacements.
