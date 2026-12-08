# Cluster Health Evaluation — Action Plan

This directory contains actionable, self-contained remediation and improvement tasks generated from the read-only health audit of the 3-node homelab cluster (`homelab-0`, `homelab-1`, `homelab-2` running **k3s `v1.35.8+k3s1`** on **NixOS 26.05**) performed on **2026-12-03**.

Each file is designed to be worked on independently as a GitOps PR (feature branch rebased on `origin/main` — never running `helmfile apply` or `./k8s/update-all.sh`), NixOS rebuild, hardware change, or guided live maintenance step.

---

## Action Checklist

| Status | # | Action | Priority | Type | Summary |
| :--- | :--- | :--- | :--- | :--- | :--- |
| - [ ] | 01 | [Replace Pre-Fail SSDs & Reduce Btrfs Write Amplification](./01-ssd-endurance-and-btrfs-write-amplification.md) | Critical | Hardware + NixOS | Replace failing `homelab-1` `/dev/sda` (`whenFailed: now`), audit ~200 GB NVMe usage, plan TLC NVMe upgrades (current QLC NVMes at 196–221% wear), disable Btrfs CoW on storage paths. |
| - [x] | 02 | [Rebuild Diverged `postgres-3` Replica](./02-rebuild-postgres-3-replica.md) | Critical | Live Maintenance | **Done (2026-12-03):** `postgres-3` rebuilt onto new PVC (`pvc-5b562eb1...`) and streaming on Timeline 7; old `30Gi` Released PV tracked in Action `14`. |
| - [x] | 03 | [Enable PostgreSQL Backups & Fix Longhorn SystemBackups](./03-enable-postgresql-backups.md) | Critical | GitOps PR | **Done (2026-12-06):** Enabled daily cold CNPG `VolumeSnapshot` backups to NAS (`longhorn-backup-vsc`, `postgres-daily`, `postgres-backup-prune` 14d/`MIN_KEEP=3`), set `longhorn-strict-local` to `no-snapshots`, enabled `autoCleanupSnapshotAfterOnDemandBackupCompleted`, staggered `system-backup-monthly` (`0 6 1 * ?`, `volume-backup-policy: "disabled"`), verified live backup + 12-DB restore drill + `SystemBackup` (`system-b-20261206`), and added [BACKUP_AND_RESTORE.md](../k8s/05_cluster-features/01_database/BACKUP_AND_RESTORE.md). |
| - [x] | 04 | [Refactor 5x Per-Minute `stash` CronJobs & Secretize Token](./04-refactor-stash-cronjobs.md) | Critical | GitOps PR | **Done (2026-12-04):** Replaced per-minute `CronJob`s with per-channel `Deployment`s (warm in-process `yt_dlp` probe, `.part` recovery, Stash scan trigger, `0m` idle CPU across 3 nodes) and secretized `TOKEN` via `Secret`. |
| - [x] | 05 | [Stabilize `kube-vip` Control-Plane Static Pods](./05-stabilize-kube-vip.md) | High | NixOS Rebuild | **Done (2026-12-04):** Upgraded to `v1.3.2`, relaxed lease timers (`15/10/2`), added `system-node-critical` priority & `Burstable` requests/limits, and rolled out across all 3 nodes (`0` restarts). |
| - [x] | 06 | [Fix Active OOMKill Loop in `vmsingle` (`jellyfin` Removed)](./06-fix-oomkills-vmsingle-jellyfin.md) | High | GitOps PR | **Done (2026-12-04):** Right-sized `vmsingle` (`1536Mi`/`2560Mi`), added `grafana.startupProbe` & `sidecar.resources` (verified `vm-grafana` restarts were API `504`s/cold boot, not OOM), removed `BestEffort` on VM operator/KSM/node-exporter, and raised `open-observe` to `512Mi`/`1536Mi`. |
| - [x] | 07 | [Improve Cluster & LAN DNS High Availability](./07-improve-dns-high-availability.md) | High | GitOps PR + k3s | **Done (2026-12-05):** Added GitOps `coredns` ArgoCD app (`HPA` 2–3, `PDB`, `coredns-custom` split-DNS), pinned NixOS nodes to `1.1.1.1`/`9.9.9.9` + static `homelab-0/1/2` hosts, hardened primary `pihole` (`192.168.1.250`, `maxDBdays=30`, `system-cluster-critical`, requests/limits), deployed `pihole-secondary` (`192.168.1.249`, `RWO` PVC, anti-affinity) + secondary `external-dns`, and enabled `--enable-legacy-annotation-prefix` + `noop`/`upsert-only` (42 records synced on both Pi-holes). |
| - [x] | 08 | [Enable Alertmanager Notifications & Metrics Coverage](./08-enable-alerting-and-metrics-coverage.md) | High | GitOps PR + NixOS | **Done (2026-12-08):** Configured global Alertmanager → Telegram HTML routing (`alertmanager.values.secret.yaml`), wired Grafana `handleGrafanaManagedAlerts` + external Alertmanager mode, fixed `alertmanager` IngressRoute (`vmalertmanager:9093`), added `VMRule/homelab-custom-alerts` (OOMKill/restarts, CNPG, Longhorn, ArgoCD), exposed k3s `etcd`/`controller-manager`/`scheduler`/`proxy` via NixOS + 4 `VMStaticScrape`s (`920d157`, `024438a`), enabled Longhorn `ServiceMonitor` + `metricsScrapeSources` NetworkPolicy and 4 ArgoCD `ServiceMonitor`s, removed dead `issuerName: letsencrypt-stg`, and verified 22/22 targets `up` + live Telegram delivery. |
| - [x] | 09 | [Disable MetalLB FRR Stack & Fix IP Pool Range](./09-metallb-disable-frr-and-fix-ip-pool.md) | Medium | GitOps PR | **Done (2026-12-05):** Disabled `frrk8s` and `speaker.frr` (pruned 16 FRR containers and `frr-k8s` webhook), split `IPAddressPool/pool` to `192.168.1.192-192.168.1.229` and `192.168.1.240-192.168.1.250` (excluding `.255` broadcast and `.230–.239` HA Multus IPs), enabled `avoidBuggyIPs`, synced `networking`, and verified live LoadBalancer reachability. |
| - [x] | 10 | [Tune Longhorn Settings & Migrate `RWX` to `RWO`](./10-longhorn-tuning-and-rwx-to-rwo-migration.md) | Medium | GitOps PR + Maintenance | **Done (2026-12-06):** Applied `replicaAutoBalance: "least-effort"`, `nodeDownPodDeletionPolicy`, `orphanResourceAutoDeletion`, and `guaranteedInstanceManagerCPU: 5` (`aaf6d947`; `slower-ssd` `storageReserved` deferred for Action `01`), migrated `plex-cache`, `radarr-config`, `sonarr-config`, and `pihole` (`500Mi` -> `1Gi`, `Recreate`) from `RWX` to `RWO` (`Retain`, 0 `share-manager` pods left), and deleted the 4 old `Released` PVs/volumes. |
| - [x] | 11 | [Resolve ArgoCD Drift, Drain-Blocking PDB & Unused Dex](./11-argocd-drift-pdb-and-dex-cleanup.md) | Medium | GitOps PR + Live Sync | **Done (2026-12-05):** Verified all 31 apps Synced/Healthy, codified automated sync (prune + selfHeal) for argo-cd/database/networking/nfs-storage/pihole-dns/reflector/traefik (keeping longhorn-storage manual), removed drain-blocking argocd-redis PDB, pruned unused argocd-dex-server, and intentionally kept hostPath for the SOPS age key. |
| - [x] | 12 | [Fix Resource Requests, Node Skew, Strategies & Plex](./12-resource-requests-scheduling-and-app-fixes.md) | Medium | GitOps PR | **Done (2026-12-07):** Right-sized `affine`/`komga`/`plex` requests, switched `tinfoil-hat-qbittorrent` to `Recreate` + `gluetun` resources, fixed Plex probes/`PLEX_NO_AUTH_NETWORKS`/removed root `repair-db` (`cde7d42`), added requests/limits to `n8n`, `stash`, `traefik`, `cert-manager`, `metallb`, `cloudflared`, `cloudnative-pg`, `reflector`, and `tailscale-operator` (`d777a11`), and rebalanced 5 Longhorn CSI/global-manager deployments 1-per-node (`41/40/42` pods across `homelab-0/1/2`; 0 user/core-infra `BestEffort` pods left). |
| - [ ] | 13 | [Harden Security & Pin Mutable Image Tags](./13-security-hardening-and-pin-images.md) | Low | GitOps PR + NixOS | Pin `:latest`/`:stable` tags (`vaultwarden`, `argo-cd-helmfile`, `busybox`), enable NixOS firewall carefully, restrict kubeconfig mode (`0600`), harden SSH, review Postgres LAN exposure. |
| - [x] | 14 | [Clean Up Orphaned Resources & Stale Namespaces](./14-cleanup-orphaned-resources-and-namespaces.md) | Low | Maintenance + GitOps PR | **Done (2026-12-05):** Removed duplicate `default/postgres` Service/VMPodScrape, `kube-prometheus-stack-kubelet`, empty Whereabouts pool `192.168.1.128-26`, released `emulatorjs` (`2Gi`) PV & Longhorn volume (confirmed `postgres-3` `30Gi` PV already gone), 8 stale namespaces (`ai`, `grafana-system`, `kube-vip-system`, `nfd-system`, `obsidian`, `nginx-system`, `manga`, `influxdb`), stale `influxdb` cert-manager reflector entries, disabled & pruned duplicate `pihole`/`n8n` legacy Ingresses, and pruned 17 orphaned Longhorn `BackupVolume`s (~470 GiB) & 3 `Error` `SystemBackup`s. |
| - [ ] | 15 | [Migrate Traefik IngressRoutes to `spec.ingressClassName` & Configure `safeNaming`](./15-traefik-ingressclassname-and-safenaming.md) | Low | GitOps PR | Replace deprecated `kubernetes.io/ingress.class` annotation on all 38 `IngressRoute`s (39 files) with `spec.ingressClassName` and explicitly set `providers.kubernetesCRD.safeNaming` in Traefik values. |

---

## Suggested Execution Order

1. **Immediate (Data & Hardware Safety)**:
   - ~~[02-rebuild-postgres-3-replica.md](./02-rebuild-postgres-3-replica.md)~~ *(Done — 2026-12-03)*
   - ~~[03-enable-postgresql-backups.md](./03-enable-postgresql-backups.md)~~ *(Done — 2026-12-06)*
   - ~~[04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md)~~ *(Done — 2026-12-04)*
   - [01-ssd-endurance-and-btrfs-write-amplification.md](./01-ssd-endurance-and-btrfs-write-amplification.md) (evict & replace failing `homelab-1` `/dev/sda`, reclaim NVMe space, plan NVMe swaps)

2. **Quick GitOps PR #1 (Stability & Observability)**:
   - ~~[06-fix-oomkills-vmsingle-jellyfin.md](./06-fix-oomkills-vmsingle-jellyfin.md)~~ *(Done — 2026-12-04)*
   - ~~[05-stabilize-kube-vip.md](./05-stabilize-kube-vip.md)~~ *(Done — 2026-12-04)*
   - ~~[08-enable-alerting-and-metrics-coverage.md](./08-enable-alerting-and-metrics-coverage.md)~~ *(Done — 2026-12-08)*
   - ~~[09-metallb-disable-frr-and-fix-ip-pool.md](./09-metallb-disable-frr-and-fix-ip-pool.md)~~ *(Done — 2026-12-05)*

3. **Quick GitOps PR #2 (Resilience, Scheduling & Cleanup)**:
   - ~~[11-argocd-drift-pdb-and-dex-cleanup.md](./11-argocd-drift-pdb-and-dex-cleanup.md)~~ *(Done — 2026-12-05)*
   - ~~[07-improve-dns-high-availability.md](./07-improve-dns-high-availability.md)~~ *(Done — 2026-12-05)*
   - ~~[10-longhorn-tuning-and-rwx-to-rwo-migration.md](./10-longhorn-tuning-and-rwx-to-rwo-migration.md)~~ *(Done — 2026-12-06)*
   - ~~[12-resource-requests-scheduling-and-app-fixes.md](./12-resource-requests-scheduling-and-app-fixes.md)~~ *(Done — 2026-12-07)*
   - [13-security-hardening-and-pin-images.md](./13-security-hardening-and-pin-images.md)
   - ~~[14-cleanup-orphaned-resources-and-namespaces.md](./14-cleanup-orphaned-resources-and-namespaces.md)~~ *(Done — 2026-12-05)*
   - [15-traefik-ingressclassname-and-safenaming.md](./15-traefik-ingressclassname-and-safenaming.md)
