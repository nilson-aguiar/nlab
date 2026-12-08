# Enable Alertmanager Notifications and Close Metrics Blind Spots

- **Priority**: High
- **Category**: Observability
- **Type**: GitOps PR + NixOS Rebuild
- **Status**: Done (2026-12-08)
- **Related Files**:
  - [k8s/04_monitoring/01_victoriametrics/values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml)
  - [k8s/04_monitoring/01_victoriametrics/helmfile.yaml](../k8s/04_monitoring/01_victoriametrics/helmfile.yaml)
  - [k8s/02_storage/02_longhorn-storage/longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml)
  - [k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml)
  - [nixos/configuration.nix](../nixos/configuration.nix)

## Problem & Observed Evidence

You have a full VictoriaMetrics stack (`vmagent`, `vmsingle`, `vmalert`, `vmalertmanager`, `vm-grafana`) with **38 active `VMRule` groups**, yet major issues (a 9-day diverged `postgres-3` [now rebuilt], 24× `vmsingle` OOMKills, 200%+ NVMe wear, daily `kube-vip` crashes) went undetected because:

1. **No `VMAlertmanagerConfig` receivers exist (`kubectl get vmalertmanagerconfig -A` returned empty)**:
   - Alertmanager runs cleanly, evaluates rules, and has nowhere to send alerts.
2. **4 Control-Plane / System Scrape Targets Have `<none>` Endpoints (`kubectl get endpoints -n kube-system`)**:
   - `vm-victoria-metrics-k8s-stack-kube-controller-manager` (`<none>`)
   - `vm-victoria-metrics-k8s-stack-kube-etcd` (`<none>`)
   - `vm-victoria-metrics-k8s-stack-kube-proxy` (`<none>`)
   - `vm-victoria-metrics-k8s-stack-kube-scheduler` (`<none>`)
   - In k3s, these components bind to `127.0.0.1` by default (or etcd metrics aren't exposed) unless flags are added in [nixos/configuration.nix](../nixos/configuration.nix#L176-L198). Meanwhile `defaultRules.rules.etcd`, `kubeProxy`, etc. are enabled and firing/evaluating against missing metrics.
3. **Longhorn and ArgoCD metrics are disabled**:
   - [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml#L118-L120): `metrics.serviceMonitor.enabled: false` (blocks alerting on degraded volumes, snapshot counts, and Longhorn disk space/SMART).
   - [argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml#L377-L723): `controller.metrics.enabled: false`, `server.metrics.enabled: false`, `repoServer.metrics.enabled: false` (blocks alerting on `OutOfSync` or unhealthy GitOps apps).
4. **Invalid cert-manager ClusterIssuer name in VictoriaMetrics values**:
   - [k8s/04_monitoring/01_victoriametrics/values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml#L206-L211) specifies `issuerName: letsencrypt-stg`, which does not exist in `kubectl get clusterissuers` (installed issuers are `certificate-cluster-issuer`, `certificate-staging-cluster-issuer`, `certificate-cloudflare-cluster-issuer`, `selfsigned-issuer`).

## Proposed Changes / Step-by-Step Plan

1. **Configure Alertmanager Notifications (`VMAlertmanagerConfig`)**:
   - Add a `VMAlertmanagerConfig` (either via `alertmanager.config` in [k8s/04_monitoring/01_victoriametrics/secrets/vm.values.secret.yaml](../k8s/04_monitoring/01_victoriametrics/secrets/vm.values.secret.yaml) encrypted with SOPS, or as a `VMAlertmanagerConfig` CR referencing a SOPS-encrypted Secret) targeting your preferred channel (Discord webhook, Telegram bot, ntfy, Pushover, or email).
   - Use placeholders (`<REPLACE_WITH_WEBHOOK_URL>`) and encrypt secrets with `sops -e -i`.
   - Add custom `VMRule`s for:
     - Container OOMKills / frequent pod restarts (`kube_pod_container_status_restarts_total` / `kube_pod_container_status_last_terminated_reason{reason="OOMKilled"}`).
     - CNPG replication lag / missing replica (`cnpg_pg_replication_lag` or `cnpg_collector_up`).
     - Longhorn degraded volumes / low disk headroom.
     - ArgoCD `OutOfSync` or `Degraded` apps (`argocd_app_info`).
2. **Expose k3s Control-Plane Metrics (or Disable Unused Scrapers)**:
   - To enable full control-plane visibility, add to `services.k3s.extraFlags` in [nixos/configuration.nix](../nixos/configuration.nix#L180-L195) (and roll out via PR + `nixos-rebuild switch`):
     - `"--etcd-expose-metrics=true"`
     - `"--kube-controller-manager-arg=bind-address=0.0.0.0"`
     - `"--kube-scheduler-arg=bind-address=0.0.0.0"`
     - `"--kube-proxy-arg=metrics-bind-address=0.0.0.0"`
   - *Security note*: Only expose `0.0.0.0` alongside host firewall rules ([13-security-hardening-and-pin-images.md](./13-security-hardening-and-pin-images.md)) restricting those ports to cluster/node subnets.
3. **Enable Longhorn & ArgoCD Metrics**:
   - In [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml#L118-L120): set `metrics.serviceMonitor.enabled: true` (VictoriaMetrics operator converts `ServiceMonitor`s automatically).
   - In [argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml): enable `controller.metrics.enabled: true` + `serviceMonitor.enabled: true` (and same for `repoServer` / `server`), plus optional `controller.metrics.rules.enabled: true` (`ArgoAppNotSynced` etc., already commented at lines 406–429).
4. **Fix `issuerName` in [k8s/04_monitoring/01_victoriametrics/values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml#L210)**:
   - Change `issuerName: letsencrypt-stg` to `selfsigned-issuer` (matching `vm-victoria-metrics-operator-root` / `snapshot-validation-webhook-tls`).
5. **Apply via GitOps PR** (rebased on `origin/main`; never `helmfile apply`).

## Verification

- Verify Alertmanager receiver config loaded cleanly:
  ```bash
  kubectl get vmalertmanagerconfig -A
  kubectl logs -n monitoring vmalertmanager-vm-victoria-metrics-k8s-stack-0 -c alertmanager --tail=30
  ```
- Verify kube-system metrics endpoints and new ServiceMonitors:
  ```bash
  kubectl get endpoints -n kube-system
  kubectl get servicemonitor,vmservicescrape -A
  ```
- Send a test alert (`Watchdog` or synthetic test) to confirm end-to-end delivery to your phone/chat.

## Risks & Dependencies

- **Alert fatigue**: Tune `group_wait`, `repeat_interval`, and inhibit rules (`Watchdog` / `InfoInhibitor`) right away so you only get actionable notifications.
- **VictoriaMetrics memory**: Adding Longhorn and ArgoCD metrics increases active series slightly—complete [04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md) and [06-fix-oomkills-vmsingle-jellyfin.md](./06-fix-oomkills-vmsingle-jellyfin.md) first.

## Resolution (2026-12-08)

- **Alertmanager → Telegram & Grafana integration** (`920d157`):
  - Configured global `alertmanager.config` routing (`telegram` default, `critical` `4h` repeat, `warning` `12h`, `Watchdog`/`InfoInhibitor`/`severity=~"none|info"` → `blackhole`, 3 inhibition rules) and custom HTML `telegram.tmpl` in [values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml), backed by SOPS-encrypted [alertmanager.values.secret.yaml](../k8s/04_monitoring/01_victoriametrics/secrets/alertmanager.values.secret.yaml) wired into [helmfile.yaml](../k8s/04_monitoring/01_victoriametrics/helmfile.yaml).
  - Enabled `handleGrafanaManagedAlerts: true` on the `Alertmanager` datasource, set `external.grafana.host`, `alertmanager.spec.externalURL`, and `grafana.grafana.ini.server.root_url`, and switched Grafana Alerting Settings (`alertmanagersChoice: external`) so Grafana reads from Alertmanager and routes Grafana-managed alerts through it.
  - Fixed [alertmanager-ingress.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/alertmanager-ingress.yaml) (`vmalertmanager-vm-victoria-metrics-k8s-stack:9093`) and added [homelab-vmrules.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/homelab-vmrules.yaml) (`VMRule/homelab-custom-alerts` covering container OOMKills/restarts, CNPG replication/collector health, Longhorn volume robustness/disk usage/SMART `longhorn_disk_health`, and ArgoCD app health/sync/metrics presence).
  - Removed ignored legacy `issuerName: letsencrypt-stg` / `issuerKind: ClusterIssuer` keys (operator self-signed CA already `Ready`).
- **k3s Control-Plane, Longhorn & ArgoCD Metrics** (`920d157`, `024438a`):
  - Added `--etcd-expose-metrics=true`, `--kube-controller-manager-arg=bind-address=0.0.0.0`, `--kube-scheduler-arg=bind-address=0.0.0.0`, and `--kube-proxy-arg=metrics-bind-address=0.0.0.0` in [nixos/configuration.nix](../nixos/configuration.nix) and rolled out across `homelab-0`, `homelab-1`, and `homelab-2`.
  - Replaced ArgoCD-excluded `v1/Endpoints` (`argocd-cm` global `resource.exclusions`) with four `VMStaticScrape` CRDs in [k3s-controlplane-scrapes.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/k3s-controlplane-scrapes.yaml) (`service.enabled: false` + `vmScrape.enabled: false` while keeping `enabled: true` for dashboards/rules).
  - Enabled `metrics.serviceMonitor.enabled: true` and added `monitoring/vmagent` to `networkPolicies.metricsScrapeSources` in [longhorn.values.yaml](../k8s/02_storage/02_longhorn-storage/longhorn.values.yaml).
  - Enabled metrics and `ServiceMonitor`s for ArgoCD `controller`, `server`, `repoServer`, and `applicationSet` in [argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml).
- **Live Verification**:
  - `victoriametrics`, `argo-cd`, and `longhorn-storage` all `Synced / Healthy` with zero `ExcludedResourceWarning` conditions.
  - All 22/22 covered `vmagent` targets `up` (`kube-etcd`, `kube-proxy`, `kube-controller-manager`, `kube-scheduler` 3/3 each; `longhorn-prometheus-servicemonitor` 3/3; ArgoCD 4/4; CNPG `postgres` 3/3) and ingesting into `vmsingle`.
  - All 9 prior control-plane false alarms cleared and `vmalertmanager` Telegram notifications verified succeeding (`alertmanager_notifications_total{integration="telegram"}` = 15, `templateError` = 0, `authError` = 0).
