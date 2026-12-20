# Add Alerting Dead Man's Switch & Close Observability Blind Spots

- **Priority**: High
- **Category**: Monitoring / Alerting / Observability
- **Type**: GitOps PR
- **Status**: Todo
- **Related Files**:
  - [k8s/04_monitoring/01_victoriametrics/values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml)
  - [k8s/04_monitoring/01_victoriametrics/kustomize/vm-ingress.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/vm-ingress.yaml)
  - [k8s/04_monitoring/01_victoriametrics/kustomize/alerts/](../k8s/04_monitoring/01_victoriametrics/kustomize/alerts/)
  - [k8s/04_monitoring/03_telemetry/values/otlp.values.yaml](../k8s/04_monitoring/03_telemetry/values/otlp.values.yaml)
  - [k8s/04_monitoring/03_telemetry/values/openobserve.values.yaml](../k8s/04_monitoring/03_telemetry/values/openobserve.values.yaml)
  - [k8s/01_setup/03_cert-manager/values/cert-manager.values.yaml](../k8s/01_setup/03_cert-manager/values/cert-manager.values.yaml)
  - [k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml)
  - [k8s/05_cluster-features/06_cloudflare-tunnel/values/cloudflare.values.yaml](../k8s/05_cluster-features/06_cloudflare-tunnel/values/cloudflare.values.yaml)

## Problem & Observed Evidence

1. **No Alerting Dead Man's Switch (Silent Failure Risk)**:
   - [values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml#L191-L193) routes `Watchdog` to `receiver: "blackhole"`.
   - Alertmanager has only a single Telegram receiver and **no persistent volume** (active silences are lost on restart). If `vmalert`, `alertmanager`, `vmsingle`, Telegram API, or outbound internet fails, **zero alerts are delivered** and nobody knows.
2. **Broken `victoriametrics` IngressRoute**:
   - [vm-ingress.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/vm-ingress.yaml#L13-L17) routes `victoriametrics.local.naguiar.dev` to **`vm-kube-state-metrics:8080`** instead of `vmsingle` or `vmalert`.
3. **Critical Metrics & Alert Blind Spots**:
   - **NVMe Wear / SMART Endurance**: All 3 NVMe drives are at `200%`–`226%` `PercentageUsed` and zero alerts fired because `homelab-longhorn-alerts` only checks `longhorn_disk_health == 0` (PASSED/FAILED), not NVMe `PercentageUsed`, `AvailableSpare`, or `MediaErrors` (`longhorn_disk_health_attribute_raw`), and non-Longhorn OS disks have no `smartctl_exporter`.
   - **`cert-manager`**: `prometheus.servicemonitor.enabled` and `podmonitor.enabled` are `false` ([cert-manager.values.yaml](../k8s/01_setup/03_cert-manager/values/cert-manager.values.yaml#L15-L28)). ACME issuance failures and internal webhook cert expirations go unnoticed until Traefik's 14-day expiry alert.
   - **Pi-hole & ExternalDNS**: `monitoring.sidecar.enabled: false` and `podMonitor.enabled: false` ([pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml#L436-L444)); `alerts/dns.yaml` covers CoreDNS only.
   - **Cloudflare Tunnel**: `metricsUpdateFrequency: 5s` is enabled ([cloudflare.values.yaml](../k8s/05_cluster-features/06_cloudflare-tunnel/values/cloudflare.values.yaml#L9)), but no `VMPodScrape` or `cloudflared_tunnel_ha_connections` alert exists.
   - **`LonghornVolumeBackupStale` First-Backup Blind Spot**: [alerts/longhorn.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/alerts/longhorn.yaml#L95) joins on `count by (volume) (longhorn_backup_state{recurring_job="backup-daily"}) > 0`, so a volume whose initial backup never completes never alerts.
   - **`ArgoCDAppOutOfSync` Manual-Sync Noise**: [alerts/argocd.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/alerts/argocd.yaml#L19-L26) doesn't exclude intentionally manual-sync `longhorn-storage`.
4. **OTel Collector & OpenObserve Gaps**:
   - [otlp.values.yaml](../k8s/04_monitoring/03_telemetry/values/otlp.values.yaml#L167): OTLP metrics export to **both** `openobserve` and `victoriametrics`, wasting OpenObserve's 10Gi PVC on duplicate metrics.
   - OpenObserve retention is only **3 days** (`ZO_DATA_RETENTION_DAYS: "3"` in [openobserve.values.yaml](../k8s/04_monitoring/03_telemetry/values/openobserve.values.yaml#L12)), and neither OpenObserve nor OTel Collector has `VMRule` alerts (`otelcol_exporter_send_failed_*`).
5. **Retention & Missing Resource Limits**:
   - `vmsingle` retention is `7d` on a 20Gi PVC with ~3Gi used ([values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml#L15-L18)) — easily supports `30d`.
   - `vmalert` and `alertmanager` have no `resources` requests/limits configured in [values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml).

## Proposed Changes / Step-by-Step Plan

1. **Wire a Dead Man's Switch for `Watchdog`**:
   - Create a free external heartbeat check (e.g., **Healthchecks.io**, BetterStack, or Cronitor) with a 10–15 minute grace period.
   - Route `alertname="Watchdog"` in `secrets/alertmanager.values.secret.yaml` to a `webhook_configs` receiver pointing to the heartbeat URL (`repeat_interval: 5m`) instead of `blackhole`.
2. **Fix `vm-ingress.yaml` & VictoriaMetrics Sizing**:
   - Fix [vm-ingress.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/vm-ingress.yaml#L13-L17) to point to `vmalert-vm-victoria-metrics-k8s-stack:8080` (or remove it if `vmsingle.local.naguiar.dev` + `karma.local.naguiar.dev` already cover all UIs).
   - Raise `vmsingle.spec.retentionPeriod` from `"7d"` to `"30d"`.
   - Add explicit `resources` requests/limits to `vmalert` and `alertmanager`, and add a small `1Gi` Longhorn PVC to `alertmanager` so silences survive restarts.
   - Remove unused `victoriametrics-logs-datasource` plugin from Grafana ([values.yaml](../k8s/04_monitoring/01_victoriametrics/values.yaml#L275-L278)).
3. **Close Alerting & Scrape Gaps**:
   - Add NVMe SMART endurance/error alerts to [alerts/longhorn.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/alerts/longhorn.yaml) (`AvailableSpare < 20`, `MediaErrors > 0`, `CriticalWarning > 0`, and `PercentageUsed` growth/threshold tracking) and consider `smartctl_exporter` for non-Longhorn disks.
   - Enable `cert-manager` Prometheus scraping (`VMServiceScrape` / `servicemonitor.enabled: true`) and add `certmanager_certificate_ready_status == 0` / `<14d` expiry alerts.
   - Enable Pi-hole exporter sidecar + scrape and add Pi-hole up/DNS failure alerts in [alerts/dns.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/alerts/dns.yaml).
   - Add `VMPodScrape` for `cloudflared` (port `2000` / metrics endpoint) and alert when `sum(cloudflared_tunnel_ha_connections) < 4` (or `== 0`).
   - Add OTel Collector dropped-export alerts (`otelcol_exporter_send_failed_*`) and OpenObserve availability alert.
   - Fix `ArgoCDAppOutOfSync` to exclude `name="longhorn-storage"` (or lower severity for manual-sync apps), and harden `LonghornVolumeBackupStale` so newly created volumes without a first backup still alert.
   - Update [docs/alerting_architecture.md](../docs/alerting_architecture.md#L29-L34) table to include `dns.yaml`, `ingress.yaml`, and `k3s.yaml`.
4. **Optimize OpenObserve Retention & Duplicate OTLP Metrics**:
   - Remove `openobserve` from the OTLP `metrics` pipeline exporters ([otlp.values.yaml](../k8s/04_monitoring/03_telemetry/values/otlp.values.yaml#L167)) so only `victoriametrics` stores metrics, and raise OpenObserve `ZO_DATA_RETENTION_DAYS` from `"3"` to `"14"`.
   - Review `otlp.local.naguiar.dev` IngressRoute (`otlp.ingress.values.yaml`) — remove external/LAN exposure if only in-cluster pods send OTLP directly to `opentelemetry-collector.monitoring.svc.cluster.local:4318`.

## Verification

- Follow the validation checklist in [docs/alerting_architecture.md](../docs/alerting_architecture.md#L76-L90): render Kustomize, run `--dry-run=server`, and query live VictoriaMetrics `/api/v1/query` to verify non-zero `seriesFetched` for all new alerts and clean baseline `[]`.
- Verify Healthchecks.io receives pings every 5 minutes from Alertmanager `Watchdog`.
- Verify `https://victoriametrics.local.naguiar.dev` no longer serves `kube-state-metrics` raw text.

## Risks & Dependencies

- **Retention disk usage**: Monitor `vmsingle` (`20Gi`) and `open-observe` (`10Gi`) PVC utilization over the first 2 weeks after increasing retention to `30d` / `14d` to ensure disk usage stays comfortably below 75%.
- **Secret update**: Adding the Dead Man's Switch webhook URL requires editing SOPS-encrypted `k8s/04_monitoring/01_victoriametrics/secrets/alertmanager.values.secret.yaml` with `sops`.
