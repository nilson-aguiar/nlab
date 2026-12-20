# Eliminate `cert-manager`, Tailscale & DNS Single Points of Failure

- **Priority**: High
- **Category**: High Availability / Networking / DNS / Access
- **Type**: GitOps PR
- **Status**: Todo
- **Related Files**:
  - [k8s/01_setup/03_cert-manager/values/cert-manager.values.yaml](../k8s/01_setup/03_cert-manager/values/cert-manager.values.yaml)
  - [k8s/01_setup/03_cert-manager/charts/issuer/templates/certificate.yaml](../k8s/01_setup/03_cert-manager/charts/issuer/templates/certificate.yaml)
  - [k8s/01_setup/03_cert-manager/charts/issuer/templates/clusterissuer.yaml](../k8s/01_setup/03_cert-manager/charts/issuer/templates/clusterissuer.yaml)
  - [k8s/05_cluster-features/07_tailscale-operator/values/connector.values.yaml](../k8s/05_cluster-features/07_tailscale-operator/values/connector.values.yaml)
  - [k8s/05_cluster-features/07_tailscale-operator/values/tailscale-operator.values.yaml](../k8s/05_cluster-features/07_tailscale-operator/values/tailscale-operator.values.yaml)
  - [k8s/03_ingress-dns/03_pihole-dns/values/](../k8s/03_ingress-dns/03_pihole-dns/values/)
  - [k8s/03_ingress-dns/01_coredns/kustomize/coredns-custom.yaml](../k8s/03_ingress-dns/01_coredns/kustomize/coredns-custom.yaml)
  - [k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml](../k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml)
  - [k8s/01_setup/01_networking/metallb.values.yaml](../k8s/01_setup/01_networking/metallb.values.yaml)

## Problem & Observed Evidence

1. **`cert-manager` Webhook & CA Injector Are Single-Replica SPOFs**:
   - [cert-manager.values.yaml](../k8s/01_setup/03_cert-manager/values/cert-manager.values.yaml#L9-L51) only configures `replicaCount: 2` + PDB on the main `cert-manager` controller (and without pod anti-affinity). `webhook` and `cainjector` both default to `replicaCount: 1` with no PDB.
   - Because `cert-manager-webhook` uses `failurePolicy: Fail`, draining its node blocks certificate API operations and ArgoCD syncs.
   - Also: [certificate.yaml](../k8s/01_setup/03_cert-manager/charts/issuer/templates/certificate.yaml#L6-L20) omits `privateKey.rotationPolicy: Always` (reuses private keys forever) and uses default RSA 2048 instead of ECDSA P-256; [clusterissuer.yaml](../k8s/01_setup/03_cert-manager/charts/issuer/templates/clusterissuer.yaml#L14-L17) passes deprecated/unused `email` alongside `apiTokenSecretRef`.
2. **Tailscale Subnet Router (`Connector`) Is a Single-Replica BestEffort SPOF**:
   - [connector.values.yaml](../k8s/05_cluster-features/07_tailscale-operator/values/connector.values.yaml#L1-L10) omits `spec.replicas` (defaults to `1`) and attaches no `ProxyClass`. Its live pod (`ts-subnet-router-vq5t7-0`) runs with `1m` CPU / `1Mi` memory requests and no limit or anti-affinity. A node reboot or eviction drops remote Tailscale access to `192.168.1.0/24`.
3. **Pi-hole & CoreDNS HA Weaknesses**:
   - **Single Upstream DNS SPOF**: Both Pi-holes configure `DNS1: 192.168.1.1`, `DNS2: ""` ([pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml#L2-L3)). If the router DNS resolver hangs, both HA Pi-holes fail simultaneously.
   - **Redundant Plaintext LoadBalancer Web UI**: Both `pihole` and `pihole-secondary` expose `serviceWeb` as `type: LoadBalancer` (`.250:80/443`, `.249:80/443`) despite already having Traefik HTTPS IngressRoutes.
   - **Incomplete Pi-hole HA**: `antiaff.strict: false` allows both instances to co-locate on one node after failovers; no config/gravity sync (`nebula-sync`) so blocklists/manual DNS drift; probes check HTTP only (not DNS port 53); ExternalDNS authenticates to Pi-hole over plaintext `http://`; `policy: upsert-only` with `registry: noop` leaves stale DNS entries when IngressRoutes are deleted/renamed.
   - **CoreDNS**: k3s's `coredns` Deployment has no `podAntiAffinity` (both HPA pods can co-locate on one node), and [coredns-custom.yaml](../k8s/03_ingress-dns/01_coredns/kustomize/coredns-custom.yaml#L11-L15) uses `policy sequential`, so secondary Pi-hole `.249` is never exercised under normal load.
4. **Missing `priorityClassName` on Core Networking Daemons**:
   - `traefik`, `cloudflared`, `metallb` (`speaker` / `controller`), and `reflector` omit `priorityClassName` (unlike `pihole` and `intel-gpu-plugin`), leaving them vulnerable to eviction during N+1 node memory pressure.

## Proposed Changes / Step-by-Step Plan

1. **Make `cert-manager` Truly HA & Modernize Key Hygiene**:
   - In [cert-manager.values.yaml](../k8s/01_setup/03_cert-manager/values/cert-manager.values.yaml): set `webhook.replicaCount: 2`, `webhook.podDisruptionBudget.enabled: true`, `cainjector.replicaCount: 2`, `cainjector.podDisruptionBudget.enabled: true`, and add `podAntiAffinity` (preferred or topologySpread) across `cert-manager`, `webhook`, and `cainjector`.
   - In [certificate.yaml](../k8s/01_setup/03_cert-manager/charts/issuer/templates/certificate.yaml): add `privateKey: { algorithm: ECDSA, size: 256, rotationPolicy: Always }`; remove unneeded `email` from Cloudflare `apiTokenSecretRef` block in `clusterissuer.yaml`.
2. **Make Tailscale Subnet Router HA**:
   - Create a `ProxyClass` in `07_tailscale-operator` with resource requests/limits (e.g., `25m/64Mi` → `256Mi`), `priorityClassName: system-cluster-critical`, and `podAntiAffinity`.
   - Set `spec.replicas: 2` and `spec.proxyClass` in [connector.values.yaml](../k8s/05_cluster-features/07_tailscale-operator/values/connector.values.yaml) (Tailscale natively supports HA subnet routers).
   - Disable unused `ingressClass: tailscale` in `tailscale-operator.values.yaml:16-18` if not needed.
3. **Harden Pi-hole & CoreDNS HA**:
   - Add a resilient secondary upstream DNS (e.g., `1.1.1.1` / `9.9.9.9` or an Unbound sidecar, with conditional forwarding for `.home` to `192.168.1.1`) on both Pi-holes, and align `podDnsConfig` (`1.1.1.1`, `9.9.9.9`) across both.
   - Switch `serviceWeb.type` from `LoadBalancer` to `ClusterIP` on both Pi-holes (keeping `serviceDns` on `.250` and `.249` LoadBalancer IPs) — access Web UIs via Traefik HTTPS IngressRoutes only.
   - Set `antiaff.strict: true` (verify 3 nodes always allow 2 anti-affine pods cleanly) and add DNS port-53 readiness/liveness probes (e.g. `dig +short @127.0.0.1 pi.hole`).
   - Deploy **`nebula-sync`** (lightweight CronJob or Deployment) to keep `pihole-secondary` gravity/adlists/CNAMEs synced from primary.
   - Switch [coredns-custom.yaml](../k8s/03_ingress-dns/01_coredns/kustomize/coredns-custom.yaml#L11-L15) from `policy sequential` to `policy round_robin` so `.249` is continuously exercised.
   - Check if k3s `coredns` Deployment can be given `podAntiAffinity` via HelmChartConfig/Kustomize patch or k3s manifest without fighting k3s addon reconciliation.
4. **Add `priorityClassName` to Core Networking Components**:
   - Set `system-node-critical` on `metallb.speaker` and `traefik` (DaemonSet), and `system-cluster-critical` on `metallb.controller`, `cloudflared`, and `reflector`.

## Verification

- Verify `cert-manager` (`2/2` controller, `2/2` webhook, `2/2` cainjector) and `tailscale` (`2/2` `ts-subnet-router` pods) are spread across distinct nodes:
  ```bash
  kubectl get pods -n cert-manager-system -n tailscale -n pihole-system -o wide
  kubectl get pdb -n cert-manager-system
  ```
- Verify Pi-hole Web UI works over HTTPS IngressRoutes while `.250:53` and `.249:53` respond cleanly to `dig @192.168.1.250` and `dig @192.168.1.249`.
- Verify Tailscale Admin Console shows both subnet router replicas advertising `192.168.1.0/24` in HA failover mode.

## Risks & Dependencies

- **Tailscale HA route approval**: When adding the 2nd subnet router replica, verify your Tailscale ACL `autoApprovers.routes` approves `192.168.1.0/24` automatically (or approve the new node once in the Tailscale Admin Console).
- **Pi-hole `serviceWeb` switch**: Verify ExternalDNS (`externaldns.values.yaml` & `externaldns-secondary.values.yaml`) points to internal ClusterIP Service DNS (`http://pihole-web.pihole-system.svc.cluster.local`), not the MetalLB IP, before switching `serviceWeb.type: ClusterIP`.
- **`coredns` k3s addon**: Remember k3s reconciles `kube-system/deployment/coredns` automatically; verify whether a k3s Helm/addon override is needed before patching it directly via ArgoCD.
