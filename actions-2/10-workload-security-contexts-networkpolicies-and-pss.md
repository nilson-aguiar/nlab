# Harden Workload SecurityContexts, `NetworkPolicy` & PSS Coverage

- **Priority**: Medium
- **Category**: Security / Defense-in-Depth
- **Type**: GitOps PR
- **Status**: Todo
- **Related Files**:
  - [k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml](../k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml)
  - [k8s/10_apps/01_home-assistant/base/](../k8s/10_apps/01_home-assistant/base/)
  - [k8s/10_apps/08_affine/values/redis.values.yaml](../k8s/10_apps/08_affine/values/redis.values.yaml)
  - [k8s/10_apps/10_nbot/values/nbot.values.yaml](../k8s/10_apps/10_nbot/values/nbot.values.yaml)
  - [k8s/10_apps/11_actual/values/actual.values.yaml](../k8s/10_apps/11_actual/values/actual.values.yaml)
  - [k8s/10_apps/13_paperless/values/paperless.values.yaml](../k8s/10_apps/13_paperless/values/paperless.values.yaml)
  - [k8s/10_apps/14_linkwarden/values/linkwarden.values.yaml](../k8s/10_apps/14_linkwarden/values/linkwarden.values.yaml)
  - [k8s/10_apps/15_stirling-pdf/values/stirling-pdf.values.yaml](../k8s/10_apps/15_stirling-pdf/values/stirling-pdf.values.yaml)
  - [k8s/10_apps/16_gaming/values/romm.values.yaml](../k8s/10_apps/16_gaming/values/romm.values.yaml)
  - [k8s/10_apps/17_it-tools/values/it-tools.values.yaml](../k8s/10_apps/17_it-tools/values/it-tools.values.yaml)
  - [k8s/10_apps/18_will-be-done/values/will-be-done.values.yaml](../k8s/10_apps/18_will-be-done/values/will-be-done.values.yaml)
  - [k8s/05_cluster-features/05_argo-cd/applications/](../k8s/05_cluster-features/05_argo-cd/applications/)

## Problem & Observed Evidence

1. **Missing Container/Pod `securityContext` Hardening on Critical Apps**:
   - **Vaultwarden** (password manager) has **no `securityContext`** configured at all (`runAsNonRoot`, `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`, `seccompProfile: RuntimeDefault`).
   - Also unhardened: `actual`, `paperless` + `valkey`, `linkwarden`, `stirling-pdf`, `romm`, `it-tools` (nginx port 80 as root), `will-be-done`, `nbot` (runs as root with `automountServiceAccountToken: true`), `affine-redis`, `seerr` (missing container `securityContext`), `tdarr` (explicit `runAsUser: 0`), `ownfoil`, `tinfoil-qbittorrent`, and `home-assistant` companions (`esphome`, `mosquitto`, `zigbee2mqtt`).
   - **Privileged containers & root sidecar**:
     - `home-assistant` runs `privileged: true` + `/run/dbus` + `automountServiceAccountToken: true` ([deployment.yaml](../k8s/10_apps/01_home-assistant/base/home-assistant/deployment.yaml#L64-L65)) even though Zigbee moved to TCP (`192.168.1.22:6638`) and Matter runs in its own pod.
     - `code-server` sidecar explicitly sets `PUID: "0"` / `PGID: "0"` (root).
     - `seerr`, `tautulli`, `tdarr`, `maintainerr`, `affine` run `runAsUser: 0` `allowPrivilegeEscalation: true` `chown -R` initContainers on every start even where `fsGroup` + `fsGroupChangePolicy: OnRootMismatch` can handle ownership.
2. **Flat East-West Cluster Network & Unauthenticated Internal Datastores**:
   - Only `vaultwarden` (Ingress-only) and `cloudnative-pg` have `NetworkPolicy` resources. All other 17 apps and `monitoring`/`cloudflare`/`pihole-system` are completely open to east-west pod traffic.
   - Internal services without auth reachable from any pod: `mosquitto:1883` (`allow_anonymous true` in [mosquitto/configmap.yaml](../k8s/10_apps/01_home-assistant/base/mosquitto/configmap.yaml#L9)), `affine-redis:6379` (no password), `vmsingle:8428`, `alertmanager:9093`, `open-observe:5080`.
3. **Missing Pod Security Standards (PSS) on Core Infra Namespaces**:
   - `10_apps/*` and `cloudnative-pg` have `pod-security.kubernetes.io/audit: baseline` + `warn: baseline`, but core infra namespaces (`cert-manager-system`, `traefik-system`, `pihole-system`, `cloudflare`, `tailscale`, `reflector-system`, `reloader-system`, `monitoring`, `argocd`) have none.
4. **Inconsistent Security Headers Middleware & Minor App Security Settings**:
   - `default-headers` middleware is absent on 13+ apps (`vaultwarden`, `actual`, `paperless`, `linkwarden`, `stirling-pdf`, `romm`, `it-tools`, `will-be-done`, `nbot`, `n8n`, `netalertx`, `tdarr`, `tinfoil-switch`, and `victoriametrics` ingresses), commented out on 4 others (`stash`, `komga`, `media-qb`, `open-observe`), and uses an overly permissive CSP (`script-src 'self' 'unsafe-inline' 'unsafe-eval' https:`) plus deprecated `browserXssFilter: true`.
   - `n8n` sets `api.swagger.enabled: true` ([n8n.values.yaml](../k8s/10_apps/06_n8n/values/n8n.values.yaml#L102-L103)); `vaultwarden` exposes `/admin` on `vaultwarden.naguiar.dev` (even behind Cloudflare OAuth, restricting `/admin` to LAN-only `vaultwarden.local.naguiar.dev` is easy defense-in-depth).

## Proposed Changes / Step-by-Step Plan

### Part A: Harden `securityContext` on Priority Apps
1. Start with highest-sensitivity apps: **Vaultwarden**, **Actual**, **Paperless (+ Valkey)**, **Linkwarden**, **Will-be-done**, **nbot**, **IT-Tools** (switch nginx to unprivileged port `8080` or `nginxinc/nginx-unprivileged` if supported), **Affine Redis**.
   - Apply standard baseline: `allowPrivilegeEscalation: false`, `capabilities: { drop: ["ALL"] }`, `seccompProfile: { type: RuntimeDefault }`, `runAsNonRoot: true` (after verifying image UID compatibility & PVC ownership!), and `automountServiceAccountToken: false` (except `nbot` which reads `IngressRoute`s).
2. Audit **Home Assistant**:
   - Check if Bluetooth/D-Bus is still required inside `home-assistant`; if not, drop `privileged: true`, `/run/dbus`, and `automountServiceAccountToken: true`.
   - Drop `PUID=0`/`PGID=0` on `code-server` (align UID/GID with `home-assistant` or `1000:1000`).
3. Remove redundant root `chown -R` initContainers where `fsGroup` + `fsGroupChangePolicy: OnRootMismatch` already owns the volume.

### Part B: Expand `NetworkPolicy` & Internal Service Auth
1. **Enable authentication on internal datastores**:
   - Configure username/password on `mosquitto` (disable `allow_anonymous true`) and update Home Assistant / Zigbee2MQTT / ESPHome credentials via SOPS.
   - Add `requirepass` (from SOPS secret) to `affine-redis`.
2. **Roll out `NetworkPolicy` baselines** (using k3s's built-in `kube-router` network policy controller, already proven working with `postgres-ingress` and `vaultwarden-network-policy`):
   - `cloudflare`: egress only to `traefik-system` + public internet (443/7844); zero ingress.
   - `monitoring`: restrict `vmsingle`/`alertmanager`/`open-observe` ingress to `traefik-system`, `monitoring`, and `vmagent`.
   - High-value apps (`actual`, `paperless`, `n8n`, `linkwarden`, `affine`, `home-assistant`): allow ingress only from `traefik-system` (and required internal peers like `home-assistant` ↔ `mosquitto`/`zigbee2mqtt`/`matter`/`esphome`).
   - Add egress rules to `vaultwarden-network-policy` (DNS + `cloudnative-pg:5432` + SMTP/internet if needed).
3. **Add PSS `audit`/`warn: baseline` labels** via `managedNamespaceMetadata.labels` on non-privileged infra Applications (`cert-manager`, `traefik`, `pihole-dns`, `cloudflare-tunnel`, `reflector`, `reloader`, `argo-cd`).

### Part C: Standardize Security Headers & App Flags
1. Create a single shared `default-headers` `Middleware` in `traefik-system` (with `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy: strict-origin-when-cross-origin`, HSTS, without deprecated `browserXssFilter` or broken universal CSP) and reference it across IngressRoutes instead of copy-pasting 17 namespace-local middlewares.
2. Disable `api.swagger.enabled: false` in `n8n`, and optionally restrict `vaultwarden` `/admin` path to `vaultwarden.local.naguiar.dev` only.

## Verification

- Confirm all hardened pods start cleanly with non-root UIDs and dropped capabilities (`kubectl get pods -A`).
- Verify `NetworkPolicy` enforcement doesn't break Traefik ingress, Prometheus/VM scraping, or PostgreSQL connections:
  ```bash
  kubectl get networkpolicy -A
  kubectl get events -A --field-selector type!=Normal
  ```
- Inspect Kubernetes API server PSS audit warnings (if any) when rolling workloads in labeled namespaces.

## Risks & Dependencies

- **PVC file ownership when enabling `runAsNonRoot`**: Apps that previously ran as UID `0` (root) may have root-owned files on their Longhorn PVC. Test one app at a time with `fsGroup` + `fsGroupChangePolicy: OnRootMismatch` so the container doesn't hit `Permission denied` on startup.
- **Mosquitto auth cutover**: Update all IoT/ESPHome/Zigbee2MQTT clients with MQTT credentials before setting `allow_anonymous false` to avoid temporarily disconnecting smart-home devices.
- **Cross-namespace Traefik middleware**: Enable `providers.kubernetesCRD.allowCrossNamespace: true` in `traefik.values.yaml` (or use `traefik-system-default-headers@kubernetescrd`) before consolidating namespace-local `default-headers` middlewares.
