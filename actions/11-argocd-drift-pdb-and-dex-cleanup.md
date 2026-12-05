# Resolve ArgoCD `OutOfSync` Drift, Drain-Blocking PDB, and Unused Dex

- **Priority**: Medium
- **Category**: GitOps / ArgoCD
- **Type**: GitOps PR + Live Sync
- **Status**: Done (2026-12-05)
- **Related Files**:
  - [k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml)
  - [k8s/05_cluster-features/05_argo-cd/helmfile.yaml](../k8s/05_cluster-features/05_argo-cd/helmfile.yaml)
  - [k8s/05_cluster-features/05_argo-cd/applications/](../k8s/05_cluster-features/05_argo-cd/applications/)

## Resolution (2026-12-05)

- Merged GitOps configuration in `b5cb3bd` and verified all 31 ArgoCD `Application`s are `Synced` and `Healthy` at `b5cb3bd`.
- Codified `spec.syncPolicy.automated` (`prune: true`, `selfHeal: true`) in Git for `argo-cd`, `database`, `networking`, `nfs-storage`, `pihole-dns`, `reflector`, and `traefik` (live-confirmed `nfs-storage` now auto-syncs; `networking`/`pihole-dns` drift and stale `multus` ConfigMaps were already resolved in Actions 07, 09, and 14), and kept `longhorn-storage` intentionally manual-sync.
- Verified `PodDisruptionBudget/argocd-redis` is removed (zero PDBs in namespace `argocd`), unblocking `kubectl drain` on `homelab-0`.
- Verified `argocd-dex-server` (`Deployment`, `Pod`, `Service`, `ServiceAccount`) is pruned, while `argocd-application-controller`, `argocd-applicationset-controller`, `argocd-redis`, `argocd-repo-server` (`2/2`), and `argocd-server` are all `Running` with `0` restarts.
- Intentionally kept `hostPath` (`/home/naguiar/.config/sops/age`) for the SOPS age key since NixOS `sops-nix` already provisions it on every cluster node and keeping `hostPath` avoids maintaining an extra out-of-git bootstrap `Secret` in etcd.

## Problem & Observed Evidence

1. **Two Core ArgoCD Applications Are `OutOfSync` (`kubectl get applications -n argocd`)**:
   - `networking` (`k8s/01_setup/01_networking`): `OutOfSync`, `AUTOSYNC: <none>`, last synced `2026-11-02` (pending changes between `5d66f6a6` and HEAD `fb64a7a0`, plus unpruned stale ConfigMaps `multus-v4.3.102-config` and `multus-v4.3.104-config`).
   - `pihole-dns` (`k8s/03_ingress-dns/03_pihole-dns`): `OutOfSync`, `AUTOSYNC: <none>`, last synced `2026-10-17` (almost every resource in `pihole-system` shows `OutOfSync` vs HEAD `fb64a7a0`).
   - Additionally, `nfs-storage` has `AUTOSYNC: <none>` and `longhorn-storage` has `automated.enabled: false`.
2. **`argocd-redis` PDB Blocks Node Drains**:
   - [k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml#L510-L512) sets `redis.pdb.enabled: true` and `minAvailable: 1` on a 1-replica Deployment (`ALLOWED DISRUPTIONS: 0`).
   - Whenever `argocd-redis` runs on `homelab-0`, `kubectl drain homelab-0` (e.g., for NixOS kernel upgrades or SSD swaps) will fail/hang on PDB eviction.
3. **`argocd-dex-server` Runs Unused**:
   - `dex.enabled: true` ([argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml#L451-L492)), yet `argocd-cm` has no `dex.config` configured (`admin.enabled: true` only). `argocd-dex-server` reserves `256Mi` memory idly.
4. **SOPS Age Key Mounted via Node `hostPath`**:
   - [argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml#L750-L789) mounts `/home/naguiar/.config/sops/age` via `hostPath` into `argocd-repo-server`'s `helmfile-plugin` sidecar. If `argocd-repo-server` schedules onto a node missing that user file, all secret decryption breaks.

## Proposed Changes / Step-by-Step Plan

1. **Inspect Live Diffs for `OutOfSync` Apps Before Syncing**:
   - Check diffs via ArgoCD UI or CLI (`argocd app diff networking` / `argocd app diff pihole-dns`) so you understand every pending change (especially `pihole-dns` since Oct 17 and `multus` config maps in `networking`).
   - Once verified (and combined with [09-metallb-disable-frr-and-fix-ip-pool.md](./09-metallb-disable-frr-and-fix-ip-pool.md) / [14-cleanup-orphaned-resources-and-namespaces.md](./14-cleanup-orphaned-resources-and-namespaces.md)), sync them cleanly.
   - Decide intentionally in [k8s/05_cluster-features/05_argo-cd/applications/](../k8s/05_cluster-features/05_argo-cd/applications/) whether `networking`, `pihole-dns`, `nfs-storage`, and `longhorn-storage` should remain manual-sync (with `ArgoAppNotSynced` alerts in [08-enable-alerting-and-metrics-coverage.md](./08-enable-alerting-and-metrics-coverage.md)) or enable `automated` self-heal.
2. **Fix `argocd-redis` PDB & Disable Unused Dex in [argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml)**:
   - Set `redis.pdb.enabled: false` (ArgoCD Redis is an ephemeral cache; losing it briefly during a drain has zero data loss).
   - Set `dex.enabled: false` (unless you plan to wire GitHub/OIDC SSO into `configs.cm.dex.config` soon).
3. **Optional — Replace `hostPath` SOPS Key with a Cluster `Secret`**:
   - Create an out-of-git Kubernetes `Secret` `sops-age-key` in namespace `argocd` (e.g., `kubectl create secret generic sops-age-key -n argocd --from-file=keys.txt=$HOME/.config/sops/age/keys.txt`, never committed to Git) and switch `repoServer.volumes[2]` from `hostPath` to `secret: { secretName: sops-age-key }`.
4. **Commit GitOps changes via a feature branch PR** rebased on `origin/main`.

## Verification

- Confirm all ArgoCD applications are `Synced` and `Healthy`:
  ```bash
  kubectl get applications -n argocd
  ```
- Confirm `argocd-redis` PDB is removed (or no longer has `ALLOWED DISRUPTIONS: 0`) and `argocd-dex-server` is gone:
  ```bash
  kubectl get pdb,pods -n argocd
  ```

## Risks & Dependencies

- **Careful with `pihole-dns` sync**: Because `pihole-dns` has been `OutOfSync` since Oct 17, inspect its diff in ArgoCD before syncing so Pi-hole DNS doesn't drop or recreate its PVC unexpectedly.
- **Unblocks**: Fixing `argocd-redis` PDB unblocks safe `kubectl drain` on `homelab-0` for [01-ssd-endurance-and-btrfs-write-amplification.md](./01-ssd-endurance-and-btrfs-write-amplification.md) and NixOS maintenance.
