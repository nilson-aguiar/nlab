# Fix Resource Requests, Scheduling Skew, Update Strategies, and Plex Config

- **Priority**: Medium
- **Category**: Workloads / Scheduling
- **Type**: GitOps PR
- **Status**: Done (2026-12-07)
- **Related Files**:
  - [k8s/10_apps/03_tinfoil-switch/values.yaml](../k8s/10_apps/03_tinfoil-switch/values.yaml)
  - [k8s/10_apps/02_media-flix/values/plex.values.yaml](../k8s/10_apps/02_media-flix/values/plex.values.yaml)
  - [k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml)
  - [k8s/02_storage/02_longhorn-storage/longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml)

## Resolution (2026-12-07)

- **Set 1 — App Fixes & `homelab-1` Headroom (`cde7d42`)**:
  - Right-sized inflated requests on `homelab-1`: [affine.values.yaml](../k8s/10_apps/08_affine/values/affine.values.yaml) (`500m` -> `100m` CPU request; kept `512Mi` / `1Gi` memory) and [komga.values.yaml](../k8s/10_apps/07_reader/komga.values.yaml) (`400m` / `2Gi` -> `100m` / `1Gi` requests, removed `2` CPU limit while keeping `2Gi` memory limit).
  - Fixed `tinfoil-hat-qbittorrent` in [qbittorrent-deployment.yaml](../k8s/10_apps/03_tinfoil-switch/charts/tinfoil-hat/templates/qbittorrent-deployment.yaml) and [tinfoil-hat/values.yaml](../k8s/10_apps/03_tinfoil-switch/charts/tinfoil-hat/values.yaml): switched Deployment `strategy.type` to `Recreate` and added `gluetun` resources (`10m` / `32Mi` req, `128Mi` limit).
  - Fixed Plex in [plex.values.yaml](../k8s/10_apps/02_media-flix/values/plex.values.yaml): commented out root `repair-db` `initContainer`, re-enabled `&plexProbes` (`/identity:32400` liveness/readiness), updated `PLEX_NO_AUTH_NETWORKS` to `192.168.1.0/24,10.42.0.0/16`, and lowered CPU request `400m` -> `150m`.
  - Removed `BestEffort` QoS on [n8n.values.yaml](../k8s/10_apps/06_n8n/values/n8n.values.yaml) (`main.resources`: `50m` / `256Mi` req, `1Gi` limit) and [stash.values.yaml](../k8s/10_apps/04_stash/stash.values.yaml) (`50m` / `128Mi` req, `1Gi` limit).
  - Executed two one-time live `kubectl patch` operations (`media-flix/plex` removing legacy `initContainers` managedFields, and `tinfoil-hat/tinfoil-hat-qbittorrent` replacing `strategy` with `{"type":"Recreate"}`) to clear Kubernetes Server-Side Apply field-ownership conflicts.
- **Set 2 — Core Infrastructure QoS (`d777a11`)**:
  - Added `requests.cpu`, `requests.memory`, and `limits.memory` (omitting `limits.cpu`), validated pre-commit via `helmfile template` + `kubectl apply --server-side --dry-run=server`:
    - [traefik.values.yaml](../k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml): `50m` / `64Mi` req, `256Mi` limit.
    - [cert-manager.values.yaml](../k8s/01_setup/03_cert-manager/values/cert-manager.values.yaml): `controller` (`10m` / `64Mi` req, `256Mi` limit), `webhook` (`10m` / `64Mi` req, `128Mi` limit), `cainjector` (`10m` / `64Mi` req, `256Mi` limit).
    - [metallb.values.yaml](../k8s/01_setup/01_networking/metallb.values.yaml): `controller` (`10m` / `64Mi` req, `256Mi` limit) and `speaker` (`10m` / `64Mi` req, `256Mi` limit).
    - [cloudflare.values.yaml](../k8s/05_cluster-features/06_cloudflare-tunnel/values/cloudflare.values.yaml): `10m` / `32Mi` req, `128Mi` limit.
    - [pg.values.yaml](../k8s/05_cluster-features/01_database/values/pg.values.yaml): `cloudnative-pg` operator `25m` / `64Mi` req, `256Mi` limit.
    - [reflector.values.yaml](../k8s/01_setup/02_reflector/reflector.values.yaml): `10m` / `128Mi` req, `512Mi` limit.
    - [tailscale-operator.values.yaml](../k8s/05_cluster-features/07_tailscale-operator/values/tailscale-operator.values.yaml): `operatorConfig.resources` `10m` / `64Mi` req, `256Mi` limit.
- **Set 3 — Longhorn UI Check & CSI Rebalance**:
  - Checked `longhorn/longhorn:1.13.0` chart defaults and confirmed `longhornUI` has no `resources` field in the upstream chart (so the existing `longhornUI.resources` block in [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml) is ignored); left `longhorn-storage` untouched and `Synced` (`longhornGlobalManager.resources` and `defaultSettings.systemManagedCSIComponentsResourceLimits` remain available if Longhorn tuning is needed later).
  - Sequentially rollout-restarted `csi-attacher`, `csi-provisioner`, `csi-resizer`, `csi-snapshotter`, and `longhorn-global-manager` in `longhorn-system`; verified each now runs 1 `Running` replica per node (`homelab-0`, `homelab-1`, `homelab-2`).
- **Final Verified Cluster State**:
  - `homelab-0`: **41 pods**, `CPU req: 2303m (63%)` / `lim: 2550m (70%)`, `Mem req: 9980Mi (67%)` / `lim: 27584Mi (187%)`.
  - `homelab-1`: **40 pods**, `CPU req: 2710m (75%)` / `lim: 2050m (56%)`, `Mem req: 9895Mi (67%)` / `lim: 24656Mi (167%)`.
  - `homelab-2`: **42 pods**, `CPU req: 1876m (52%)` / `lim: 750m (20%)`, `Mem req: 6443Mi (43%)` / `lim: 17962Mi (122%)`.
  - Remaining `BestEffort` `Running` pods: **32** (26 Longhorn system-managed pods + 6 minor infra pods: `multus` ×3, `snapshot-controller`, `nfs-subdir` ×2), plus 7 `Succeeded` job pods; **0** user apps or core ingress/DNS/cert/operator workloads remain `BestEffort`.
  - All **31 ArgoCD applications** verified `Synced` and `Healthy`.

## Problem & Observed Evidence

1. **Severe Node Scheduling Imbalance (`homelab-2` Overloaded vs `homelab-1`)**:
   - `homelab-2`: **56 pods**, `CPU req: 2540m (70%)`, `Mem req: 10236Mi (69%)`, `Mem limits: 22108Mi (150% overcommitted)`.
   - `homelab-0`: **44 pods**, `CPU req: 1906m (52%)`, `Mem req: 6397Mi (43%)`, `Mem limits: 20032Mi (136%)`.
   - `homelab-1`: **27 pods**, `CPU req: 2678m (74%)`, `Mem req: 7599Mi (51%)`, `Mem limits: 16244Mi (110%)`.
   - Furthermore, two of the three replicas of every Longhorn CSI deployment (`csi-attacher`, `csi-provisioner`, `csi-resizer`, `csi-snapshotter`, `longhorn-global-manager`) are stacked onto `homelab-2`, while `homelab-1` has zero of them.
2. **40+ `BestEffort` Pods with Zero CPU/Memory Requests or Limits**:
   - Includes critical infrastructure and heavy apps: `traefik` (`ingress-traefik-internal`), `pihole`, `external-dns`, `cert-manager`, `cloudflared`, `metallb-controller`/`speaker`/`frr`, `cloudnative-pg` operator, `n8n`, `stash`, `reflector`, `tailscale` operator, `vm-victoria-metrics-operator`, `vm-kube-state-metrics`, and `longhorn-ui`.
   - Without requests, the Kubernetes scheduler packs pods unevenly (like `homelab-2`'s 56 pods), and under memory pressure `BestEffort` pods are the very first OOM-killed.
3. **`tinfoil-hat-qbittorrent` Uses `RollingUpdate` with an `RWO` PVC**:
   - `Deployment/tinfoil-hat-qbittorrent` in `tinfoil-hat` has `strategy: RollingUpdate` while mounting `pvc/tinfoil-hat-qbittorrent-config` (`RWO`, Longhorn). During upgrades or restarts across nodes, the new pod can deadlock in `Multi-Attach error` waiting for the old pod to release the volume.
4. **Issues in [plex.values.yaml](../k8s/10_apps/02_media-flix/values/plex.values.yaml)**:
   - Lines 28–39: both `liveness` and `readiness` probes are set to `enabled: false` (`*plexProbes`).
   - Line 26: `PLEX_NO_AUTH_NETWORKS: 192.168.1.0/24,10.42.1.0/24` only includes `homelab-1`'s pod CIDR (`10.42.1.0/24`), omitting `homelab-0` (`10.42.0.0/24`) and `homelab-2` (`10.42.2.0/24`) — so cluster pods (like `tautulli`/`seerr` or Traefik on `homelab-0`/`2`) hit inconsistent auth behavior depending on pod placement.
   - Lines 4–17: `repair-db` initContainer runs `DBRepair.sh ... repair` **as root (`runAsUser: 0`, `allowPrivilegeEscalation: true`) on every single pod start**, rewriting DB permissions/files unnecessarily.

## Proposed Changes / Step-by-Step Plan

1. **Add Baseline `resources` Requests/Limits to `BestEffort` Workloads**:
   - Prioritize critical infra first: `traefik`, `pihole` ([pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml#L140)), `cert-manager`, `cloudflared`, `cloudnative-pg` operator, `metallb`, `reflector`, `n8n`, and `stash` ([stash.values.yaml](../k8s/10_apps/04_stash/stash.values.yaml)).
   - Check actual usage from `kubectl top pods -A` (e.g., `n8n` uses `~405Mi` -> request `256Mi`, limit `1Gi`; `reflector` uses `~348Mi` -> request `128Mi`, limit `512Mi`; `traefik` uses `~73Mi` -> request `64Mi`, limit `256Mi`; `stash` uses `~111Mi` -> request `128Mi`, limit `1Gi`).
2. **Spread Multi-Replica Control Components & Rebalance `homelab-2`**:
   - Check Longhorn chart values in [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml) / Helm defaults (`csi.*` topology or `podAntiAffinityPreset`) or rebalance CSI pods once node pressure settles.
   - Note that `homelab-1` has high *CPU requests* (`74%`, mostly `komga` requesting `400m`, `postgres-1` `500m`, `affine` `500m`) while using only `29%` actual CPU. Right-sizing `affine` (`500m` req -> `100m` req, uses `5m`) and `komga` (`400m` req -> `100m` req, uses `1m`) frees scheduler headroom on `homelab-1` so workloads naturally spread away from `homelab-2`.
3. **Fix `tinfoil-hat-qbittorrent` Deployment Strategy**:
   - In `k8s/10_apps/03_tinfoil-switch/charts/tinfoil-hat/` (or [values.yaml](../k8s/10_apps/03_tinfoil-switch/values.yaml)), switch `qbittorrent` Deployment `strategy.type` from `RollingUpdate` to `Recreate`.
4. **Fix Plex Configuration in [plex.values.yaml](../k8s/10_apps/02_media-flix/values/plex.values.yaml)**:
   - Re-enable `liveness` and `readiness` probes (`enabled: true` on `&plexProbes`, `/identity` on port `32400`).
   - Update `PLEX_NO_AUTH_NETWORKS` to `192.168.1.0/24,10.42.0.0/16` (or `192.168.1.0/24,10.42.0.0/24,10.42.1.0/24,10.42.2.0/24`) — or narrow this if you intentionally want auth inside the cluster!
   - Comment out or remove the automatic root `repair-db` `initContainer` now that any past DB repair has completed (keep it commented for emergency use, matching `stash.values.yaml`).
5. **Commit via GitOps PR** rebased on `origin/main` (do not run `helmfile apply`).

## Verification

- Verify `BestEffort` pod count drops significantly and node pod/request distribution improves:
  ```bash
  kubectl describe nodes | grep -A 8 "Allocated resources"
  kubectl get pods -A -o wide
  ```
- Verify `tinfoil-hat-qbittorrent` uses `Recreate`:
  ```bash
  kubectl get deploy tinfoil-hat-qbittorrent -n tinfoil-hat -o jsonpath='{.spec.strategy.type}{"\n"}'
  ```
- Verify `plex` pod passes readiness/liveness probes without root init containers:
  ```bash
  kubectl describe pod -n media-flix -l app.kubernetes.io/name=plex
  ```

## Risks & Dependencies

- **CPU request vs limit check**: Don't set tight `limits.cpu` on bursty apps (Java/Go/FFmpeg); set realistic `requests.cpu` and generous or omitted `limits.cpu` while always setting `limits.memory`.
- **Plex `PLEX_NO_AUTH_NETWORKS`**: Confirm whether you actually want unauthenticated access from the entire pod network or only specific LAN/monitoring IPs.
