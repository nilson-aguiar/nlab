# Fix Active OOMKill Loop in `vmsingle` (`jellyfin` Removed)

- **Priority**: High
- **Category**: Workload Stability / Observability
- **Type**: GitOps PR
- **Status**: Done (2026-12-04)
- **Related Files**:
  - [k8s/04_monitoring/01_victoriametrics/values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml)
  - [k8s/04_monitoring/03_telemetry/values/openobserve.values.yaml](../k8s/04_monitoring/03_telemetry/values/openobserve.values.yaml)
  - [04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md)

## Resolution (2026-12-04)

- **`vmsingle` stabilized & right-sized**: OOMKills stopped after the `2Gi` memory limit bump in `1309d55` and the `stash` CronJob replacement (`0` restarts over 26h, `1195Mi` live on `homelab-2`). Updated [k8s/04_monitoring/01_victoriametrics/values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml) to `1536Mi` request / `2560Mi` limit, keeping VictoriaMetrics' default `-memory.allowedPercent=60` (instead of raising to `70`) to preserve OS page-cache headroom.
- **`vm-grafana` root cause verified (not OOMKilled)**: Live pod inspection showed `grafana` (`533Mi` / `1536Mi`) had only `1` `SIGTERM` (`Exit Code 143`) during cold plugin registration ~2m37s after startup on `2026-11-24`, while the other `15` restarts were `grafana-sc-dashboard` (`8`) and `grafana-sc-datasources` (`7`) exiting with code `1` on Kubernetes API `504 Gateway Timeout` during the `2026-11-30` control-plane blip. Added `grafana.startupProbe` (`failureThreshold: 30`, `periodSeconds: 10`) and `grafana.sidecar.resources` (`10m`/`64Mi` request, `256Mi` limit).
- **Removed `BestEffort` QoS in `monitoring`**: Added baseline requests/limits for `victoria-metrics-operator` (`25m`/`96Mi` req, `256Mi` lim), `kube-state-metrics` (`10m`/`64Mi` req, `256Mi` lim), and `prometheus-node-exporter` (`10m`/`32Mi` req, `128Mi` lim).
- **Right-sized `open-observe`**: Raised memory in [k8s/04_monitoring/03_telemetry/values/openobserve.values.yaml](../k8s/04_monitoring/03_telemetry/values/openobserve.values.yaml) from `256Mi`/`1024Mi` to `512Mi` request / `1536Mi` limit (observed at `654Mi` live on `homelab-0`).
- **Verification**: Rendered both releases via `helmfile template` and confirmed all updated resource requests/limits and `grafana.startupProbe` appear on the generated workloads.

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
