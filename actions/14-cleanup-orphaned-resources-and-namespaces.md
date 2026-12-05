# Clean Up Orphaned Resources, Duplicate Postgres Objects, and Stale Namespaces

- **Priority**: Low
- **Category**: Cluster Hygiene / Cost & Clutter Reduction
- **Type**: Live Maintenance + GitOps PR
- **Status**: Done (2026-12-05)
- **Related Files**:
  - [k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml)
  - [k8s/10_apps/06_n8n/values/n8n.values.yaml](../k8s/10_apps/06_n8n/values/n8n.values.yaml)
  - [k8s/10_apps/06_n8n/helmfile.yaml](../k8s/10_apps/06_n8n/helmfile.yaml)
  - [k8s/01_setup/03_cert-manager/values/certificate-pro.values.yaml](../k8s/01_setup/03_cert-manager/values/certificate-pro.values.yaml)
  - [k8s/01_setup/03_cert-manager/values/certificate-pro-external.values.yaml](../k8s/01_setup/03_cert-manager/values/certificate-pro-external.values.yaml)

## Resolution (2026-12-05)

- **Part A (GitOps PR)**:
  - Set `ingress.enabled: false` in [k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml#L85-L86) and [k8s/10_apps/06_n8n/values/n8n.values.yaml](../k8s/10_apps/06_n8n/values/n8n.values.yaml#L262-L263) while keeping `pihole-ingress-route` and `n8n` Traefik `IngressRoute`s intact.
  - Removed the stale `influxdb` entry from `certificate.reflector` namespace lists in [k8s/01_setup/03_cert-manager/values/certificate-pro.values.yaml](../k8s/01_setup/03_cert-manager/values/certificate-pro.values.yaml) and [k8s/01_setup/03_cert-manager/values/certificate-pro-external.values.yaml](../k8s/01_setup/03_cert-manager/values/certificate-pro-external.values.yaml).
- **Part B (Live Cluster Cleanup)**:
  - Deleted `default/service/postgres` (released MetalLB IP `192.168.1.194`), `default/vmpodscrape/postgres`, `kube-system/service/kube-prometheus-stack-kubelet`, and `kube-system/ippool.whereabouts.cni.cncf.io/192.168.1.128-26`.
  - Confirmed `postgres-3`'s former `30Gi` PV/Longhorn volume (`pvc-66601c55-92b6-40dd-becd-92128ebfdc74`) had already been removed and the `postgres` CNPG cluster is `3/3` healthy (`postgres-3` bound to `pvc-5b562eb1-a183-4298-bf2c-f3df79ee82fd`).
  - Deleted Released `gaming/emulatorjs` PV (`pvc-6c6636fa-a81b-4d83-ae14-5f7ab7711d46`) and its detached Longhorn volume in `longhorn-system`.
  - Deleted all 8 empty/stale namespaces: `ai`, `grafana-system`, `kube-vip-system`, `nfd-system`, `obsidian`, `nginx-system`, `manga` (unused `komga-media` PV separate from active `reader/komga-media`), and `influxdb` (unused `0/0` deployment and 3 PVCs totaling `32Gi`).
- **Verification & Follow-ups**:
  - Verified live via `kubectl`: all 8 deleted namespaces are absent, `default` has only `service/kubernetes`, `kubectl get pv | grep -v Bound` returns no non-Bound PVs, `volumes.longhorn.io/pvc-6c6636fa-a81b-4d83-ae14-5f7ab7711d46` and `kube-prometheus-stack-kubelet` return `NotFound`, `192.168.1.128-26` is gone from Whereabouts IPPools, and `pihole-ingress-route`, `n8n` `IngressRoute`, `postgres` (`3/3`), `reader/komga`, and `gaming/romm` are healthy.
  - `pihole-dns` and `n8n` synced in ArgoCD (`Synced` / `Healthy`), and `kubectl get ingress -A` confirmed `No resources found` (both legacy `Ingress`es pruned).
  - Pruned all 17 orphaned Longhorn `BackupVolume`s (~470 GiB / ~504 GB on NFS, including ~432.9 GiB from former `monitoring/vmsingle`) and 3 failed (`Error`) `SystemBackup`s (`feb-2`, `system-b-d7c0bcab-edb1-4048-b528-c4660f1f2a50`, `system-b-e152cb64-f9b4-4887-a61e-4bb59b4ec151`), keeping the 3 `Ready` `SystemBackup`s intact (`16` of `17` `BackupVolume`s deleted immediately; `pvc-f3e9a352-7199-48da-a6a9-141eede246b6-f6064930` actively finalizing NFS blocks with `backuptarget/default` `AVAILABLE: true`).

## Problem & Observed Evidence

Multiple abandoned, duplicated, or orphaned resources are cluttering the cluster, holding MetalLB IPs, or consuming Longhorn/NFS storage:

1. **Duplicate/Broken Postgres Objects in `default` Namespace (Created `2026-10-29`)**:
   - `default/service/postgres` (`LoadBalancer`, holding MetalLB IP **`192.168.1.194`**) with **`<none>` endpoints** because the CNPG pods run in `cloudnative-pg`, not `default`.
   - `default/vmpodscrape/postgres` (untracked in ArgoCD).
2. **Released PVs & Detached Longhorn Volumes (`postgres-3` & `gaming/emulatorjs`)**:
   - `persistentvolume/pvc-66601c55-92b6-40dd-becd-92128ebfdc74` (`30Gi`, `STATUS: Released`, `RECLAIM POLICY: Retain`, former diverged `cloudnative-pg/postgres-3` replica). Its Longhorn volume is `detached` / `unknown` and still consumes `30Gi` of scheduled space on `homelab-0` `slower-ssd` (`postgres-3` is now safely running on `pvc-5b562eb1-a183-4298-bf2c-f3df79ee82fd`).
   - `persistentvolume/pvc-6c6636fa-a81b-4d83-ae14-5f7ab7711d46` (`2Gi`, `STATUS: Released`, `RECLAIM POLICY: Retain`, former claim `gaming/emulatorjs`), also `detached` / `unknown` in Longhorn and still taking backups/space.
3. **14+ Orphaned Longhorn `BackupVolume`s on NFS Backup Target**:
   - `kubectl get backupvolumes.longhorn.io -n longhorn-system` lists ~14 backup volumes whose PVCs no longer exist (last backed up between `2026-03-15` and `2026-09-25`, e.g., `pvc-01fc104f...`, `pvc-0dadde91...`, `pvc-f3e9a352...`, plus any leftover `jellyfin` backup volumes after Jellyfin was removed on `2026-12-03`).
4. **Abandoned `influxdb` Namespace (712 days old)**:
   - `deployment/influxdb` is scaled to `0/0`, leaving behind 3 bound PVCs totaling **`32Gi`** (`influxdb` `8Gi` secondary, `influxdb-backup` `16Gi` backup, `influxdb-data-influxdb-0` `8Gi` secondary), `service/influxdb`, `ingressroute/influx-ingress-route`, `networkpolicy/influxdb`, and `poddisruptionbudget/influxdb` (`ALLOWED DISRUPTIONS: 0`).
5. **7 Empty or Stale Namespaces**:
   - Completely empty: `ai`, `grafana-system`, `kube-vip-system`, `nfd-system`, `obsidian`.
   - `manga`: contains only an unused `1Ti` `pvc/komga-media` (`secondary` NFS), while Komga actively runs in the `reader` namespace (with its own `reader/komga-media` PVC!).
   - `nginx-system`: contains only an unused `service/home-assistant` (`2y45d`), while Home Assistant runs in `home-assistant`.
6. **Stale Ingress / Monitoring / IPAM Remnants**:
   - `pihole-system/ingress/pihole` uses legacy `ingressClassName: nginx-internal` (`pihole.home`) while [pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml#L85-L88) still has `ingress.enabled: true` alongside Traefik `IngressRoute/pihole-ingress-route`.
   - `n8n/ingress/n8n` (from [n8n.values.yaml](../k8s/10_apps/06_n8n/values/n8n.values.yaml#L262-L280)) coexists with `n8n/ingressroute/n8n` (`n8n-ingress` kustomize release in [k8s/10_apps/06_n8n/helmfile.yaml](../k8s/10_apps/06_n8n/helmfile.yaml#L19-L21)) for the same host `n8n.local.naguiar.dev`.
   - `kube-system/service/kube-prometheus-stack-kubelet` (687d old, remnant from migrating off `kube-prometheus-stack` to VictoriaMetrics).
   - `kube-system/ippool.whereabouts.cni.cncf.io/192.168.1.128-26` (empty `allocations: {}`, superseded by `192.168.1.128-28`).

## Proposed Changes / Step-by-Step Plan

### Part A: GitOps Manifest Cleanup (GitOps PR)
1. **Disable duplicate legacy Ingresses**:
   - In [pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml#L86): set `ingress.enabled: false` (since `pihole-ingress` creates the Traefik `IngressRoute`).
   - In [n8n.values.yaml](../k8s/10_apps/06_n8n/values/n8n.values.yaml#L263): set `ingress.enabled: false` (since `n8n-ingress` kustomize manages the Traefik `IngressRoute`).
2. Commit and push via PR on a feature branch rebased on `origin/main`.

### Part B: Live Cluster Cleanup (Read-Only Verify First, Then Confirm Before Deleting)
1. **Safe immediate deletions (zero workload dependency)**:
   ```bash
   kubectl delete service postgres -n default
   kubectl delete vmpodscrape postgres -n default
   kubectl delete service kube-prometheus-stack-kubelet -n kube-system
   kubectl delete ippool.whereabouts.cni.cncf.io 192.168.1.128-26 -n kube-system
   kubectl delete namespace ai grafana-system kube-vip-system nfd-system obsidian nginx-system
   ```
2. **Verify before deleting data-holding orphans**:
   - Confirm `postgres-3` is healthy on its new PVC `pvc-5b562eb1-a183-4298-bf2c-f3df79ee82fd` (`kubectl get cluster postgres -n cloudnative-pg`), and confirm `gaming/emulatorjs` (`pv/pvc-6c6636fa-a81b-4d83-ae14-5f7ab7711d46`), `manga/komga-media` (`pvc-05d12bf9...`), and `influxdb` PVCs contain no irreplaceable historical data you want to archive first:
     - Check your Synology/NFS exports (`secondary` and `backup`) to confirm `manga/komga-media` isn't sharing/pointing to active files (remember `secondary` StorageClass has `archiveOnDelete: "true"`, which renames the folder to `archived-*` on PVC deletion rather than hard-wiping it, though verifying beforehand is essential!).
   - Once confirmed:
     ```bash
     kubectl delete pv pvc-66601c55-92b6-40dd-becd-92128ebfdc74
     kubectl delete pv pvc-6c6636fa-a81b-4d83-ae14-5f7ab7711d46
     kubectl delete namespace manga
     kubectl delete namespace influxdb
     ```
   - Because `longhorn` / `longhorn-strict-local` PVs use `ReclaimPolicy: Retain`, also delete the corresponding detached Longhorn volumes (`pvc-66601c55-92b6-40dd-becd-92128ebfdc74` and `pvc-6c6636fa-a81b-4d83-ae14-5f7ab7711d46`) in `longhorn-system` (Longhorn UI or `kubectl delete volumes.longhorn.io -n longhorn-system ...`) if not automatically removed when the PVs are deleted, and prune stale `BackupVolume`s (including old `jellyfin` backups) via Longhorn UI (`Backup` tab) if no longer needed.

## Verification

- Confirm stale namespaces, duplicate `default/postgres` resources, released PVs, and legacy Ingresses are gone:
  ```bash
  kubectl get namespaces
  kubectl get svc,vmpodscrape -n default
  kubectl get pv | grep -v Bound
  kubectl get ingress -A
  kubectl get ippools.whereabouts.cni.cncf.io -n kube-system
  ```

## Risks & Dependencies

- **Never delete `pv/` or `pvc/` blindly**: Double-check whether any old `influxdb` metrics, `emulatorjs` saves, or `manga` files need exporting before deleting their PVCs/namespaces.
- **Keep `pihole` `IngressRoute`**: Make sure `pihole-ingress-route` and `n8n` `IngressRoute` stay intact before disabling `ingress.enabled` in `pihole.values.yaml` and `n8n.values.yaml`.
- **Related**: Sync `pihole-dns` in [11-argocd-drift-pdb-and-dex-cleanup.md](./11-argocd-drift-pdb-and-dex-cleanup.md) for the `pihole.values.yaml` change to take effect.
