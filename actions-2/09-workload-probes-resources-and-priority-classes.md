# Add Workload Probes, Missing Resources & `PriorityClass` Tiers

- **Priority**: Medium
- **Category**: Reliability / Resilience / Capacity Management
- **Type**: GitOps PR
- **Status**: Todo
- **Related Files**:
  - [k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml](../k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml)
  - [k8s/10_apps/01_home-assistant/base/](../k8s/10_apps/01_home-assistant/base/)
  - [k8s/10_apps/02_media-flix/values/](../k8s/10_apps/02_media-flix/values/)
  - [k8s/10_apps/03_tinfoil-switch/](../k8s/10_apps/03_tinfoil-switch/)
  - [k8s/10_apps/04_stash/stash.values.yaml](../k8s/10_apps/04_stash/stash.values.yaml)
  - [k8s/10_apps/07_reader/](../k8s/10_apps/07_reader/)
  - [k8s/10_apps/08_affine/values/](../k8s/10_apps/08_affine/values/)
  - [k8s/10_apps/10_nbot/values/nbot.values.yaml](../k8s/10_apps/10_nbot/values/nbot.values.yaml)
  - [k8s/10_apps/13_paperless/values/paperless.values.yaml](../k8s/10_apps/13_paperless/values/paperless.values.yaml)
  - [k8s/10_apps/14_linkwarden/values/linkwarden.values.yaml](../k8s/10_apps/14_linkwarden/values/linkwarden.values.yaml)
  - [k8s/10_apps/16_gaming/values/romm.values.yaml](../k8s/10_apps/16_gaming/values/romm.values.yaml)
  - [k8s/04_monitoring/03_telemetry/values/openobserve.values.yaml](../k8s/04_monitoring/03_telemetry/values/openobserve.values.yaml)

## Problem & Observed Evidence

1. **Tight N+1 Cluster Memory Headroom (~87% Post-Failure Utilization) With Zero Workload Priority Tiers**:
   - Live cluster RAM usage is **25.0 GiB actual / 26.4 GiB requested** across 3 nodes (`43.0 GiB` total allocatable). Losing any single node leaves **28.7 GiB** allocatable (~87–92% utilization).
   - There are **zero `PriorityClass` tiers** across `04_monitoring` and `10_apps`. Under single-node failure or memory pressure, `vmsingle`, `vmalert`, `alertmanager`, `vaultwarden`, and `home-assistant` have the exact same eviction priority (`0`) as `tdarr`, `stirling-pdf`, `romm`, and `yt-dlp` downloaders.
2. **Missing Liveness / Readiness / Startup Probes**:
   - Workloads with **zero probes** (Kubernetes cannot detect hung processes or avoid routing traffic during startup):
     - **Vaultwarden** ([vaultwarden.values.yaml](../k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml)) — supports `GET /alive`.
     - **OpenObserve** ([openobserve.values.yaml](../k8s/04_monitoring/03_telemetry/values/openobserve.values.yaml)) — supports `GET /healthz`.
     - **Affine** + **Affine Redis** ([08_affine/values/](../k8s/10_apps/08_affine/values/)).
     - **Home Assistant stack**: `code-server`, `esphome`, `matter-server`, `mosquitto`, `zigbee2mqtt`.
     - **Media & Utility apps**: `gluetun` (`media-flix` & `tinfoil-switch`), `seerr`, `tdarr`, `ownfoil`, `tinfoil-qbittorrent`, `stash`, `komga`, and Paperless's `valkey` sidecar.
   - **RomM** ([romm.values.yaml](../k8s/10_apps/16_gaming/values/romm.values.yaml#L47-L53)) lacks a `startupProbe` (slow DB migrations risk liveness-kill loops).
3. **Missing or Mismatched Resource Requests / Limits**:
   - **Completely missing `resources` (BestEffort QoS)**:
     - `code-server` sidecar ([base/home-assistant/deployment.yaml](../k8s/10_apps/01_home-assistant/base/home-assistant/deployment.yaml#L111-L131))
     - `gluetun` sidecar ([02_media-flix/values/qb.values.yaml](../k8s/10_apps/02_media-flix/values/qb.values.yaml#L7-L27))
     - `manga-downloader` CronJob ([07_reader/charts/manga-downloader/templates/cronjob.yaml](../k8s/10_apps/07_reader/charts/manga-downloader/templates/cronjob.yaml#L23-L56)) — also missing `activeDeadlineSeconds` and `backoffLimit`!
     - All `initContainers` across `10_apps` (notably `affine`'s `init-migration` running `npm run predeploy`).
   - **Tight / mismatched sizing**:
     - **Linkwarden** ([linkwarden.values.yaml](../k8s/10_apps/14_linkwarden/values/linkwarden.values.yaml#L61-L67)): `limits.memory: 512Mi` for Node.js + Playwright/Chromium page archiving is prone to OOMKills (recommend `1.5Gi`–`2Gi`).
     - **Radarr** ([radarr.values.yaml](../k8s/10_apps/02_media-flix/values/radarr.values.yaml#L62-L66)): omits `requests.memory`, so K8s implicitly reserves the full `512Mi` limit (unlike Sonarr's `128Mi`).
     - **Home Assistant stack**: `home-assistant-app`, `matter-server`, `mosquitto`, `zigbee2mqtt` omit `requests.cpu`.
     - **`nbot`** ([nbot.values.yaml](../k8s/10_apps/10_nbot/values/nbot.values.yaml#L83-L88)): reserves `2Gi` RAM (`requests == limits`) without explicit JVM heap capping (`JAVA_TOOL_OPTIONS=-XX:MaxRAMPercentage=75.0`).
     - **Inconsistent CPU limits**: `03_tinfoil-switch` (`400m`), `14_linkwarden` (`1000m`), `open-observe` (`500m`), and `opentelemetry-collector` (`250m`) set CPU limits while the rest of the cluster intentionally omits them to avoid CFS throttling.

## Proposed Changes / Step-by-Step Plan

1. **Create Workload `PriorityClass` Tiers**:
   - Define 3 custom `PriorityClass` resources (e.g., in `k8s/01_setup/` or a small cluster-defaults Kustomize):
     - `homelab-critical` (`value: 100000`): VictoriaMetrics (`vmsingle`, `vmagent`, `vmalert`, `alertmanager`), `vaultwarden`, `home-assistant` stack, `postgres` cluster, `argocd`.
     - `homelab-standard` (`value: 50000`, `globalDefault: true`): `paperless`, `actual`, `n8n`, `affine`, `linkwarden`, `plex`, `sonarr`/`radarr`/`prowlarr`, `komga`, `stash`, `nbot`, `will-be-done`, `netalertx`.
     - `homelab-low` (`value: 10000`): `tdarr`, `stirling-pdf`, `romm`, `it-tools`, `tinfoil-switch`, `yt-dlp` downloaders, `open-observe`, CronJobs.
2. **Add Health Probes Across Unprobed Apps**:
   - **Vaultwarden**: HTTP `GET /alive` on port `80` (startup + readiness + liveness).
   - **OpenObserve**: HTTP `GET /healthz` on port `5080`.
   - **Affine**: HTTP `GET /api/healthz` (or TCP/HTTP check) + Redis `redis-cli ping` exec probe.
   - **Paperless Valkey**: `valkey-cli ping` exec probe.
   - **Home Assistant stack**: TCP/HTTP probes for `code-server`, `esphome`, `matter-server`, `mosquitto` (`1883`), `zigbee2mqtt` (`8080`).
   - **Media / Reader / Stash**: HTTP/TCP probes for `seerr` (`/api/v1/status`), `tdarr`, `stash` (`/healthz`), `komga` (`/actuator/health`), `ownfoil`, `gluetun` (`/v1/openvpn/status` or `:9999`), and add `startupProbe` to `romm`.
3. **Fix Missing & Mismatched Resources**:
   - Add `resources` to `code-server`, `gluetun` (`media-flix`), `manga-downloader` CronJob (plus `activeDeadlineSeconds: 1800`, `backoffLimit: 2`), and `initContainers` (`postgres-init`, `affine` `init-migration`).
   - Raise Linkwarden `limits.memory` to `1536Mi` (or `2Gi`); add `requests.memory: 128Mi` to Radarr; add `requests.cpu` (`10m`–`50m`) to Home Assistant stack; add `JAVA_TOOL_OPTIONS=-XX:MaxRAMPercentage=75.0` to `nbot` (and evaluate lowering `requests.memory` from `2Gi` to `1Gi` since live usage is `560Mi`).
   - Review removing CPU limits on `linkwarden`, `open-observe`, `opentelemetry-collector`, and `tinfoil-switch` for consistency with the rest of the cluster.

## Verification

- Confirm zero BestEffort pods in `10_apps` and `04_monitoring`:
  ```bash
  kubectl get pods -A -o custom-columns=NS:.metadata.namespace,NAME:.metadata.name,QOS:.status.qosClass,PRIORITY:.spec.priorityClassName | grep BestEffort
  ```
- Confirm all newly probed workloads roll out `Ready` with zero probe-induced restarts over 24h:
  ```bash
  kubectl get events -A --field-selector reason=Unhealthy
  ```

## Risks & Dependencies

- **Startup timeouts on slow apps**: Always include a generous `startupProbe` (`failureThreshold: 30`, `periodSeconds: 10` = 5 min) on apps that run database migrations (`romm`, `affine`, `paperless`, `komga`, `stash`) so `livenessProbe` never kills a migration mid-flight.
- **`nbot` memory tuning**: Live usage was `560Mi`; if lowering `requests.memory` from `2Gi` to `1Gi`, keep `limits.memory: 2Gi` and watch VictoriaMetrics memory trends for 1 week.
