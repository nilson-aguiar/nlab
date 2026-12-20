# Fix Traefik MetalLB Warning, TLS Centralization & Ingress Hardening

- **Priority**: Critical
- **Category**: Networking / Ingress / TLS / Security
- **Type**: GitOps PR + Live Patch
- **Status**: Todo
- **Related Files**:
  - [k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml](../k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml)
  - [k8s/03_ingress-dns/02_traefik/values/extras.values.yaml](../k8s/03_ingress-dns/02_traefik/values/extras.values.yaml)
  - [k8s/01_setup/03_cert-manager/helmfile.yaml](../k8s/01_setup/03_cert-manager/helmfile.yaml)
  - [k8s/01_setup/03_cert-manager/values/certificate-pro.values.yaml](../k8s/01_setup/03_cert-manager/values/certificate-pro.values.yaml)
  - [k8s/01_setup/03_cert-manager/values/certificate-pro-external.values.yaml](../k8s/01_setup/03_cert-manager/values/certificate-pro-external.values.yaml)
  - [k8s/05_cluster-features/06_cloudflare-tunnel/values/cloudflare.values.yaml](../k8s/05_cluster-features/06_cloudflare-tunnel/values/cloudflare.values.yaml)
  - [k8s/03_ingress-dns/04_network-resources/kustomize/ds412-endpoint.yaml](../k8s/03_ingress-dns/04_network-resources/kustomize/ds412-endpoint.yaml)
  - [k8s/03_ingress-dns/04_network-resources/kustomize/ds412-service.yaml](../k8s/03_ingress-dns/04_network-resources/kustomize/ds412-service.yaml)

## Problem & Observed Evidence

1. **Active MetalLB `LoadBalancerFailed` Warning on Traefik Service (Live Cluster)**:
   - Live cluster events show MetalLB rejecting `traefik-system/ingress-traefik-internal`:
     ```text
     Warning LoadBalancerFailed service/ingress-traefik-internal
     invalid requested loadbalancer IPs: service can not have both metallb.io/loadBalancerIPs and svc.Spec.LoadBalancerIP
     ```
   - [traefik.values.yaml](../k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml#L61-L67) only declares `metallb.io/loadBalancerIPs: "192.168.1.200"`, but the live Service still carries a stale `spec.loadBalancerIP: 192.168.1.200` field. Today it survives on the cached allocation, but Service recreation or MetalLB re-allocation will fail and break all Ingress.
2. **Global `--serversTransport.insecureSkipVerify=true` & Unused `sablier` Plugin**:
   - [traefik.values.yaml](../k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml#L11-L12) disables TLS verification globally for every HTTPS backend.
   - [traefik.values.yaml](../k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml#L34-L39) downloads the experimental `sablier` (`v1.8.1`) plugin from GitHub at Traefik startup even though it is unused anywhere in `k8s/` (startup failure risk if internet/GitHub is unreachable during recovery).
3. **Cert-Manager Bug & Wildcard TLS Private Key Blast Radius**:
   - [03_cert-manager/helmfile.yaml](../k8s/01_setup/03_cert-manager/helmfile.yaml#L43-L50) points `certificate-cloudflare` (`*.naguiar.dev`) at `./values/certificate-pro.values.yaml` instead of `./values/certificate-pro-external.values.yaml` (leaving `certificate-pro-external.values.yaml` unused).
   - Both wildcard TLS private keys (`certificate-tls` and the unreferenced `certificate-cloudflare-tls`) are reflected into **23 namespaces** via Reflector. Because Traefik terminates all TLS inside `traefik-system`, mirroring wildcard private keys into every app namespace unnecessarily expands secret exposure.
4. **Traefik Observability & TLS Posture Gaps**:
   - `accessLog.enabled: false` ([traefik.values.yaml](../k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml#L15-L16)) leaves zero HTTP/HTTPS audit trail.
   - No `TLSOption` (no enforced `minVersion: VersionTLS12`/`VersionTLS13`, `sniStrict: true`, or modern cipher list), no global `web → websecure` redirect in `traefik.values.yaml`, and no `forwardedHeaders.trustedIPs` (`10.42.0.0/16`) so Traefik ignores `X-Forwarded-For`/`CF-Connecting-IP` from `cloudflared` pods.
5. **Cloudflare Tunnel Origin / TLS Alignment & Verbose Debug Logging**:
   - [cloudflare.values.yaml](../k8s/05_cluster-features/06_cloudflare-tunnel/values/cloudflare.values.yaml#L17-L25) sets `logLevel: debug` across all 3 nodes (excessive NVMe write churn) and routes `*.naguiar.dev` to plaintext `http://ingress-traefik-internal.traefik-system.svc.cluster.local:80` while IngressRoutes bind `websecure` (443) and reference `certificate-tls` (`*.local.naguiar.dev`) instead of `certificate-cloudflare-tls` (`*.naguiar.dev`).
6. **Plaintext Synology DS412 Backend**:
   - [ds412-endpoint.yaml](../k8s/03_ingress-dns/04_network-resources/kustomize/ds412-endpoint.yaml#L11-L14) proxies to `192.168.1.110:5000` (plaintext HTTP) instead of HTTPS `:5001`.

## Proposed Changes / Step-by-Step Plan

### Part A: Fix Live Traefik Service `LoadBalancerFailed` Warning
1. Check whether `spec.loadBalancerIP` is set in `k8s/03_ingress-dns/02_traefik/secrets/` (via user/sops) — if so, remove it there first.
2. Patch the stale field off the live Service (with user confirmation):
   ```bash
   kubectl patch svc ingress-traefik-internal -n traefik-system --type=json -p='[{"op":"remove","path":"/spec/loadBalancerIP"}]'
   ```
3. Verify `192.168.1.200` remains allocated and `LoadBalancerFailed` events cease.

### Part B: Harden Traefik Static & Dynamic Configuration
1. In [traefik.values.yaml](../k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml):
   - Remove `--serversTransport.insecureSkipVerify=true` (line 12). Add a scoped `ServersTransport` CRD (`insecureSkipVerify: true`) in `extras.values.yaml` attached **only** to backends that genuinely use self-signed TLS (e.g., `ds412` on `:5001`, `pihole` if HTTPS).
   - Remove the unused `experimental.plugins.sablier` block (lines 34–39).
   - Remove dead `deployment.replicas: 1` (ignored under `kind: DaemonSet`).
   - Enable structured JSON access logs (`accessLog.enabled: true`, optionally filtering `/ping` / health endpoints and tuning fields so log volume stays lean on NVMe).
   - Configure `ports.web.forwardedHeaders.trustedIPs` and `ports.websecure.forwardedHeaders.trustedIPs` for pod CIDR `10.42.0.0/16` (so real client IPs from `cloudflared` are preserved).
   - Enable `ports.web.redirections.entryPoint` → `websecure` (permanent `301`), and verify `03_tinfoil-switch` stops exposing plaintext `web` if not needed by Switch clients (check Tinfoil client HTTPS support first!).
2. In [extras.values.yaml](../k8s/03_ingress-dns/02_traefik/values/extras.values.yaml):
   - Define a default `TLSOption` (`name: default`, `minVersion: VersionTLS12`, `sniStrict: true`, modern AEAD cipher suites).
   - Define a default `TLSStore` (`name: default`) in `traefik-system` referencing `certificate-tls` (and `certificates` list including `certificate-cloudflare-tls` for `*.naguiar.dev` SNI matching!).

### Part C: Centralize TLS Keys & Fix `certificate-cloudflare`
1. In [03_cert-manager/helmfile.yaml](../k8s/01_setup/03_cert-manager/helmfile.yaml#L43-L50):
   - Fix `certificate-cloudflare` to use `./values/certificate-pro-external.values.yaml`.
   - Restrict Reflector on both `certificate-tls` and `certificate-cloudflare-tls` to reflect **only** into `traefik-system` (and any app that genuinely mounts TLS directly, if any — verify none do first).
   - Once Traefik's `TLSStore` (`default`) holds both wildcard certs, remove per-IngressRoute `tls.secretName` overrides (keeping `tls: {}`) so SNI automatically serves `*.local.naguiar.dev` for LAN and `*.naguiar.dev` for external routes, and clean up the reflected copies from the 22 app namespaces.
2. Check if `certificate-staging` ([helmfile.yaml](../k8s/01_setup/03_cert-manager/helmfile.yaml#L25-L32)) can be removed entirely.

### Part D: Align Cloudflare Tunnel & Synology DS412 Backend
1. In [cloudflare.values.yaml](../k8s/05_cluster-features/06_cloudflare-tunnel/values/cloudflare.values.yaml):
   - Lower `tunnelConfig.logLevel` from `debug` to `info` (or `warn`).
   - Verify whether remote Cloudflare Dashboard tunnel routing is overriding `cloudflare.values.yaml` or if `http://ingress-traefik-internal...:80` is active; align `service` to `https://ingress-traefik-internal.traefik-system.svc.cluster.local:443` with proper `originRequest.originServerName` once `certificate-cloudflare-tls` is loaded in Traefik's `TLSStore` (or document remote-managed tunnel config clearly).
2. In [k8s/03_ingress-dns/04_network-resources/kustomize/](../k8s/03_ingress-dns/04_network-resources/kustomize/):
   - Switch `ds412` endpoint/service from HTTP `:5000` to HTTPS `:5001` with `scheme: https` and a scoped `ServersTransport` if the DS412 uses a self-signed cert.

## Verification

- Confirm zero `LoadBalancerFailed` events on `traefik-system/ingress-traefik-internal`:
  ```bash
  kubectl get events -n traefik-system --field-selector type!=Normal
  kubectl get svc ingress-traefik-internal -n traefik-system -o jsonpath='{.spec.loadBalancerIP}{"\n"}'
  ```
- Confirm `certificate-tls` and `certificate-cloudflare-tls` exist only in `cert-manager-system` and `traefik-system`, and verify both `https://grafana.local.naguiar.dev` and `https://grafana.naguiar.dev` (via Cloudflare) serve valid matching certs with TLS 1.2+.
- Confirm `ds412.local.naguiar.dev` connects over HTTPS `:5001` cleanly.

## Risks & Dependencies

- **Ingress cutover order**: Deploy the `traefik-system` `TLSStore` **before** removing `certificate-tls` reflection from application namespaces or removing `tls.secretName` from `IngressRoute`s so there is zero TLS downtime.
- **`tinfoil-switch` HTTP check**: Confirm whether Nintendo Switch Tinfoil requires plaintext HTTP on `192.168.1.205:80` (separate MetalLB Service, unaffected by Traefik) vs via Traefik `web` entrypoint before enabling global `web → websecure` redirect.
- **Cloudflare Tunnel management**: Check in the Cloudflare Zero Trust dashboard whether your tunnel is locally-managed (`config.yaml` from `cloudflare.values.yaml`) or remotely-managed before changing `ingress` origin settings.
