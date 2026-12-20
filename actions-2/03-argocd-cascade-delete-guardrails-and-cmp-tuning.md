# Add ArgoCD Cascade-Delete Guardrails & Tune CMP Sidecar

- **Priority**: High
- **Category**: GitOps / ArgoCD
- **Type**: GitOps PR
- **Status**: Todo
- **Related Files**:
  - [k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml)
  - [k8s/05_cluster-features/05_argo-cd/kustomize/helmfile-plugin-cm.yaml](../k8s/05_cluster-features/05_argo-cd/kustomize/helmfile-plugin-cm.yaml)
  - [k8s/05_cluster-features/05_argo-cd/applications/](../k8s/05_cluster-features/05_argo-cd/applications/)
  - [k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml)

## Problem & Observed Evidence

1. **High Cascade-Delete Blast Radius**:
   - [argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml#L1-L3) sets `crds.keep: false`, stripping `helm.sh/resource-policy: keep` from ArgoCD CRDs. Uninstalling/recreating ArgoCD deletes all `Application` CRDs and can trigger cascading deletion across managed apps.
   - [applications/argo-cd.yaml](../k8s/05_cluster-features/05_argo-cd/applications/argo-cd.yaml#L20-L22) manages `argo-apps` with `automated.prune: true` and `selfHeal: true`, while critical stateful/foundation Applications (`database`, `longhorn-storage`, `nfs-storage`, `networking`, `cert-manager`, `argo-cd`) all declare `finalizers: [resources-finalizer.argocd.argoproj.io]`. Accidentally commenting out or dropping one entry in `applications/kustomization.yaml` would cascade-delete the entire PostgreSQL cluster or Longhorn storage layer.
2. **Static Ephemeral Finalizers & Bootstrap Bug**:
   - [longhorn-storage.yaml](../k8s/05_cluster-features/05_argo-cd/applications/longhorn-storage.yaml#L8-L9) and [victoriametrics.yaml](../k8s/05_cluster-features/05_argo-cd/applications/victoriametrics.yaml#L8-L9) hardcode ArgoCD runtime finalizers (`pre-delete-finalizer.argocd.argoproj.io` and `pre-delete-finalizer.argocd.argoproj.io/cleanup`) in Git.
   - [networking.yaml](../k8s/05_cluster-features/05_argo-cd/applications/networking.yaml#L18) sets `destination.namespace: kube-system`, so `CreateNamespace=true` only creates `kube-system` — **not** `metallb-system` (used by `metallb` and `metallb-configs` in `01_networking/helmfile.yaml`), breaking clean cluster bootstrap.
3. **Unbounded & Chatty `helmfile-plugin` CMP Sidecar**:
   - `helmfile-plugin` ([argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml#L768-L801)) has **no `resources` requests/limits** and omits container `securityContext` hardening (`allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`, `seccompProfile: RuntimeDefault`).
   - [helmfile-plugin-cm.yaml](../k8s/05_cluster-features/05_argo-cd/kustomize/helmfile-plugin-cm.yaml#L29) runs `helm repo update || true; helmfile init --force` on **every** CMP `init`, hitting upstream Helm repos and re-verifying plugins over the internet on every manifest generation cycle (slow and fragile under GitHub/upstream blips).
   - Also exports `SOPS_AGE_KEY_FILE` redundantly on lines 17 & 34 (already set in container env at `argocd.values.yaml:800-801`).
4. **Tight Component Limits & Missing Standardization**:
   - `argocd-server` (`limits.cpu: 100m`), `applicationSet` (`limits.cpu: 100m`, `memory: 128Mi`), and `redis` (`limits.memory: 128Mi`) are tightly capped for 35 Helmfile applications.
   - 8 Applications lack `ServerSideApply=true` and `SkipDryRunOnMissingResource=true`; 34 of 35 lack `syncPolicy.retry` backoff; all 35 share `project: default` (unrestricted cluster-admin).

## Proposed Changes / Step-by-Step Plan

1. **Add Cascade-Delete Guardrails**:
   - Set `crds.keep: true` in [argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml#L3).
   - Remove `resources-finalizer.argocd.argoproj.io` from critical foundation/stateful Applications: `database`, `longhorn-storage`, `nfs-storage`, `networking`, `cert-manager`, and `argo-cd`.
   - Add `argocd.argoproj.io/sync-options: Prune=false` annotation on `Cluster/postgres` in [cluster.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/cluster.yaml).
   - Remove the hardcoded `pre-delete-finalizer.argocd.argoproj.io*` lines from `longhorn-storage.yaml` and `victoriametrics.yaml`.
2. **Fix Bootstrap & Standardize Application Manifests**:
   - Ensure `metallb-system` namespace is declaratively created in `01_networking` (or split `metallb` vs `multus` destination namespaces) so clean bootstrap succeeds without manual `kubectl create ns metallb-system`.
   - Standardize `ServerSideApply=true`, `SkipDryRunOnMissingResource=true`, and `syncPolicy.retry` (e.g., `limit: 3`, exponential backoff `10s`, factor `2`, max `3m`) across all 35 Applications in [applications/](../k8s/05_cluster-features/05_argo-cd/applications/).
   - Clean up the stale `# TODO: Update this to your actual repo URL` comment in `media-flix.yaml:11` and stale `helmfile apply` note in `applications/README.md`.
3. **Tune `helmfile-plugin` CMP & ArgoCD Resources**:
   - Add explicit `resources` (e.g., `requests: { cpu: 100m, memory: 256Mi }`, `limits: { memory: 1Gi }`) and hardened `securityContext` (`allowPrivilegeEscalation: false`, `capabilities: { drop: ["ALL"] }`, `seccompProfile: { type: RuntimeDefault }`) to `helmfile-plugin` in `argocd.values.yaml`.
   - Optimize `helmfile-plugin-cm.yaml`: avoid running `helmfile init --force` on every `init` (check if required plugins `diff`/`secrets` are already installed before running `helmfile init --force`, and consider skipping `helm repo update` when repos are fresh or caching repo index).
   - Bump `argocd-server` CPU limit (`100m` → `500m` or omit CPU limit per cluster convention), `applicationSet` (`256Mi`), and `redis` (`256Mi`).
4. **Introduce Scoped `AppProject`s (Optional in Same PR or Follow-Up)**:
   - Define two `AppProject` resources (`infrastructure` for `01_setup`–`05_cluster-features`, `apps` for `10_apps/*` with explicit `namespaceResourceWhitelist` / restricted `clusterResourceWhitelist`) instead of running all 35 apps in `default`.

## Verification

- Verify all 35 ArgoCD Applications remain `Synced` and `Healthy` with zero repo-server OOMs or CMP timeouts:
  ```bash
  kubectl get applications -n argocd
  kubectl get pods -n argocd -o wide
  ```
- Confirm `crds.keep` annotation (`helm.sh/resource-policy: keep`) is present on `crd/applications.argoproj.io` and finalizers are removed from the protected Applications:
  ```bash
  kubectl get app database longhorn-storage nfs-storage networking cert-manager argo-cd -n argocd -o custom-columns=NAME:.metadata.name,FINALIZERS:.metadata.finalizers
  ```

## Risks & Dependencies

- **Removing finalizers on live `Application`s**: Simply removing `finalizers` in Git with SSA may keep the existing finalizer on the live resource until patched cleanly; verify with `kubectl get app ... -o custom-columns=NAME:.metadata.name,FINALIZERS:.metadata.finalizers` after sync.
- **CMP `helmfile init` optimization**: Test a forced refresh (`Hard Refresh`) on a Helmfile app with SOPS secrets after changing `helmfile-plugin-cm.yaml` to ensure `helm-secrets` and `helm-diff` plugins still resolve reliably after pod restarts.
- **Note on SOPS `hostPath` mount**: Action 11 in `actions/` intentionally kept `hostPath` (`/home/naguiar/.config/sops/age`) for ArgoCD; keep that as-is unless you later decide to decouple node keys completely (see Action `07`).
