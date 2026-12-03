# Fix Active OOMKill Loop in `vmsingle` (`jellyfin` Removed)

- **Priority**: High
- **Category**: Workload Stability / Observability
- **Type**: GitOps PR
- **Status**: Todo
- **Related Files**:
  - [k8s/04_monitoring/01_victoriametrics/values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml)
  - [04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md)

## Problem & Observed Evidence

1. **`monitoring/vmsingle-vm-victoria-metrics-k8s-stack-688c796b95-dznbb` — 24 Restarts (Active OOMKill Loop)**:
   - `Last State: Terminated`, `Reason: OOMKilled`, `Exit Code: 137` (most recent restart ~6h before audit).
   - Live usage at `1331Mi` against a `1536Mi` limit ([k8s/04_monitoring/01_victoriametrics/values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml#L22-L27)).
   - Termination message shows `vmalert` hitting slow queries (>13s) and rejecting concurrent queries (`maxConcurrentRequests=8`, `maxQueueDuration=10s`) on `kube_pod_*` metrics (aggravated by high pod churn from [04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md)).
   - During every `vmsingle` restart, `vmagent` fails to remote-write (`connection refused`) and `vmalert` misses rule evaluations.
2. **`media-flix/jellyfin` — Resolved by Removal (2026-12-03)**:
   - Jellyfin previously had 17 OOMKill restarts against a `512Mi` memory limit. The `jellyfin` deployment was removed in `afad107` (`chore(media-flix): remove jellyfin deployment`), and live verification confirms zero `jellyfin` pods, PVCs, PVs, or Longhorn volumes remain.

## Proposed Changes / Step-by-Step Plan

1. **Increase `vmsingle` memory resources** in [k8s/04_monitoring/01_victoriametrics/values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml#L19-L28):
   - Raise `requests.memory` to `1Gi` and `limits.memory` to `2560Mi` (or `3Gi`) — note `homelab-2` currently has `150%` memory limits overcommitted, so also review [12-resource-requests-scheduling-and-app-fixes.md](./12-resource-requests-scheduling-and-app-fixes.md) to ensure node balance.
   - Optionally tune `vmsingle.spec.extraArgs` with `memory.allowedPercent: "70"` (so VictoriaMetrics reserves 30% headroom for OS page cache / spikes inside the container limit rather than crossing the cgroup boundary).
2. **Commit on a feature branch rebased on `origin/main` and push PR** for ArgoCD deployment (do not run `helmfile apply`).

## Verification

- Verify the new limits are applied and restart counts remain `0` over 48+ hours:
  ```bash
  kubectl describe pod -n monitoring -l app.kubernetes.io/name=vmsingle
  kubectl top pods -n monitoring
  ```
- Verify `vmagent` logs no longer show `vmsingle` `connection refused` errors:
  ```bash
  kubectl logs -n monitoring -l app.kubernetes.io/name=vmagent -c vmagent --tail=30
  ```

## Risks & Dependencies

- **Node memory capacity**: Each node has `~14.3 GiB` (`15031840Ki`) allocatable memory, and `homelab-2` already hosts `vmsingle` (`64%` actual usage, `150%` limits). Pair this with [04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md) (which slashes `vmsingle` memory pressure) and [12-resource-requests-scheduling-and-app-fixes.md](./12-resource-requests-scheduling-and-app-fixes.md) (to spread pods off `homelab-2`).
- **Brief downtime**: Raising `vmsingle` specs causes a short `Recreate` pod restart (~10–20s).
