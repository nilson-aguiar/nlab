# Fix Active OOMKill Loops in `vmsingle` and `jellyfin`

- **Priority**: High
- **Category**: Workload Stability / Observability / Media
- **Type**: GitOps PR
- **Status**: Todo
- **Related Files**:
  - [k8s/04_monitoring/01_victoriametrics/values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml)
  - [k8s/10_apps/02_media-flix/values/jellyfin.values.yaml](../k8s/10_apps/02_media-flix/values/jellyfin.values.yaml)
  - [04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md)

## Problem & Observed Evidence

Two core workloads are actively cycling through `OOMKilled` (`Exit Code: 137`):

1. **`monitoring/vmsingle-vm-victoria-metrics-k8s-stack-688c796b95-dznbb` — 24 Restarts**:
   - `Last State: Terminated`, `Reason: OOMKilled`, `Exit Code: 137` (most recent restart ~6h before audit).
   - Live usage at `1331Mi` against a `1536Mi` limit ([k8s/04_monitoring/01_victoriametrics/values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml#L22-L27)).
   - Termination message shows `vmalert` hitting slow queries (>13s) and rejecting concurrent queries (`maxConcurrentRequests=8`, `maxQueueDuration=10s`) on `kube_pod_*` metrics (aggravated by high pod churn from [04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md)).
   - During every `vmsingle` restart, `vmagent` fails to remote-write (`connection refused`) and `vmalert` misses rule evaluations.
2. **`media-flix/jellyfin-578756ccb7-vxnw7` — 17 Restarts**:
   - `Last State: Terminated`, `Reason: OOMKilled`, `Exit Code: 137` (most recent restart ~10h before audit).
   - [k8s/10_apps/02_media-flix/values/jellyfin.values.yaml](../k8s/10_apps/02_media-flix/values/jellyfin.values.yaml#L37-L41) caps `limits.memory` at `512Mi`, which is below Jellyfin's normal `.NET` runtime + FFmpeg/library scan footprint.

## Proposed Changes / Step-by-Step Plan

1. **Increase `vmsingle` memory resources** in [k8s/04_monitoring/01_victoriametrics/values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml#L19-L28):
   - Raise `requests.memory` to `1Gi` and `limits.memory` to `2560Mi` (or `3Gi`) — note `homelab-2` currently has `150%` memory limits overcommitted, so also review [12-resource-requests-scheduling-and-app-fixes.md](./12-resource-requests-scheduling-and-app-fixes.md) to ensure node balance.
   - Optionally tune `vmsingle.spec.extraArgs` with `memory.allowedPercent: "70"` (so VictoriaMetrics reserves 30% headroom for OS page cache / spikes inside the container limit rather than crossing the cgroup boundary).
2. **Increase `jellyfin` memory resources** in [k8s/10_apps/02_media-flix/values/jellyfin.values.yaml](../k8s/10_apps/02_media-flix/values/jellyfin.values.yaml#L37-L41):
   ```yaml
   resources:
     requests:
       cpu: 100m
       memory: 512Mi
     limits:
       memory: 2Gi
   ```
3. **Commit on a feature branch rebased on `origin/main` and push PR** for ArgoCD deployment (do not run `helmfile apply`).

## Verification

- Verify the new limits are applied and restart counts remain `0` over 48+ hours:
  ```bash
  kubectl describe pod -n monitoring -l app.kubernetes.io/name=vmsingle
  kubectl describe pod -n media-flix -l app.kubernetes.io/name=jellyfin
  kubectl top pods -n monitoring
  kubectl top pods -n media-flix
  ```
- Verify `vmagent` logs no longer show `vmsingle` `connection refused` errors:
  ```bash
  kubectl logs -n monitoring -l app.kubernetes.io/name=vmagent -c vmagent --tail=30
  ```

## Risks & Dependencies

- **Node memory capacity**: Each node has `~14.3 GiB` (`15031840Ki`) allocatable memory, and `homelab-2` already hosts both `vmsingle` and `jellyfin` (`64%` actual usage, `150%` limits). Pair this with [04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md) (which slashes `vmsingle` memory pressure) and [12-resource-requests-scheduling-and-app-fixes.md](./12-resource-requests-scheduling-and-app-fixes.md) (to spread pods off `homelab-2`).
- **Brief downtime**: Raising `vmsingle` / `jellyfin` specs causes a short `Recreate` pod restart (~10–20s).
