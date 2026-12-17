# Alerting Architecture (`VMRule` Hybrid Layout)

This document records the architectural decision for organizing Prometheus-compatible alerting rules (`operator.victoriametrics.com/v1beta1` `VMRule` resources) across the repository.

---

## 1. Decision

We use a **hybrid `VMRule` placement model**:

1. **Co-located service/application alerts**: `VMRule` manifests live alongside the application or shared service they monitor and deploy into that service's namespace.
2. **Centralized, per-domain platform alerts**: Cluster-wide, pre-monitoring, and self-monitoring `VMRule` manifests live split by domain under `k8s/04_monitoring/01_victoriametrics/kustomize/alerts/` (namespace `monitoring`).

---

## 2. How Discovery & Routing Work

* **Cluster-wide rule discovery**: `VMAlert` (`vm-victoria-metrics-k8s-stack` in `monitoring`) is configured with `spec.selectAllByDefault: true`, and `vm-victoria-metrics-operator` runs without a `WATCH_NAMESPACE` restriction. Any `VMRule` created in any namespace is automatically discovered and loaded into `VMAlert` with no VictoriaMetrics configuration changes.
* **Alertmanager routing**: `Alertmanager` routes and groups alerts (`group_by: ["alertname", "namespace", "severity"]`) based on the labels produced by the PromQL expression (for example, `namespace` from pod/exporter metrics), **not** `VMRule.metadata.namespace`.
* **Inspection**: List all active alert rule objects across the cluster with:
  ```bash
  kubectl get vmrule -A
  ```

---

## 3. Placement Rules & Rationale

| Alert Category | Placement | Current Files | Rationale |
| :--- | :--- | :--- | :--- |
| **Auto-synced services & user apps** (`05_cluster-features/*`, `10_apps/*`) | Co-located in app directory & namespace | `k8s/05_cluster-features/01_database/postgres-cluster/vmrule.yaml` (`cloudnative-pg`) | Keeps alerts next to the resource limits, parameters, and dashboards they guard; app deletion via ArgoCD automatically prunes its alerts. |
| **Cluster-wide / cross-namespace** | `k8s/04_monitoring/01_victoriametrics/kustomize/alerts/` | `workloads.yaml`, `node-hardware.yaml`, `node-io.yaml` | Not tied to any single workload namespace. |
| **Pre-monitoring / manual-sync storage** | `k8s/04_monitoring/01_victoriametrics/kustomize/alerts/` | `longhorn.yaml` | `02_storage` precedes `04_monitoring` in bootstrap order (before the `VMRule` CRD exists on a fresh cluster), and `longhorn-storage` disables automated ArgoCD sync. |
| **GitOps watchdog / meta-alerts** | `k8s/04_monitoring/01_victoriametrics/kustomize/alerts/` | `argocd.yaml` | Keeps ArgoCD health and missing-metrics alerts independent of the `argo-cd` ArgoCD application itself. |

> [!NOTE]
> If a service moves from a centralized file to a co-located app chart, avoid transient duplicate-alert evaluation during ArgoCD sync by deleting the centralized rule or using a distinct `spec.groups[].name` (e.g., `postgres` in `postgres-alerts`).

---

## 4. How to Add New Alerts

### Option A: Co-located Kustomize App (Recommended for `05_cluster-features/*` & `10_apps/*`)

1. Add a `vmrule.yaml` next to the app's manifests (omit `metadata.namespace` when `kustomization.yaml` sets `namespace:`):
   ```yaml
   apiVersion: operator.victoriametrics.com/v1beta1
   kind: VMRule
   metadata:
     name: <app>-alerts
   spec:
     groups:
       - name: <app>
         rules:
           - alert: ExampleAlert
             expr: up{namespace="<namespace>"} == 0
             for: 5m
             labels:
               severity: warning
             annotations:
               summary: "<app> instance is down"
               description: "Target {{ $labels.namespace }}/{{ $labels.pod }} has been down for 5 minutes."
   ```
2. Add `- vmrule.yaml` to that directory's `kustomization.yaml`.

### Option B: `bjw-s/app-template` Helm Apps (`10_apps/*`)

For Helmfile releases using `bjw-s/app-template` without a Kustomize wrapper, define the `VMRule` under `rawResources` in the app's `values/*.values.yaml` (or add a sibling Kustomize chart in its `helmfile.yaml`), provided the app deploys after `04_monitoring` and uses automated sync.

### Option C: Cluster-wide / Platform Alerts

Add rules to the matching domain file under `k8s/04_monitoring/01_victoriametrics/kustomize/alerts/` (or create a new `<domain>.yaml` and register `- alerts/<domain>.yaml` in `k8s/04_monitoring/01_victoriametrics/kustomize/kustomization.yaml`).

---

## 5. Validation Checklist

Before committing new or modified `VMRule` manifests:

1. **Render Kustomize**:
   ```bash
   kubectl kustomize k8s/05_cluster-features/01_database/postgres-cluster > /dev/null
   kubectl kustomize --load-restrictor=LoadRestrictionsNone k8s/04_monitoring/01_victoriametrics/kustomize > /dev/null
   ```
2. **Server-side schema dry-run** (validates against the cluster's `VMRule` CRD and admission webhooks without mutating state):
   ```bash
   kubectl apply --server-side --field-manager=argocd-controller --dry-run=server -n <namespace> -f <vmrule.yaml>
   ```
3. **Verify PromQL against live VictoriaMetrics**:
   Query `/api/v1/query` via `vmsingle-vm-victoria-metrics-k8s-stack` (`port 8428`) in `monitoring` to confirm valid syntax, non-zero `seriesFetched` for expected targets, and `"result": []` for healthy baseline state.
