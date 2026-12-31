# Cluster Health Evaluation (Round 2) — Action Plan

This directory contains actionable, self-contained remediation and improvement tasks generated from the combined live-cluster and declarative GitOps audit of the 3-node homelab cluster (`homelab-0`, `homelab-1`, `homelab-2` running **k3s `v1.36.7+k3s1`** on **NixOS `26.11`**) performed on **2026-12-19**.

Each file is designed to be tackled independently in a separate session as a GitOps PR (feature branch rebased on `origin/main` — never running `helmfile apply` or `./k8s/update-all.sh`), NixOS rebuild, or guided live maintenance step.

> [!NOTE]
> - **Hardware SSD swaps** (3x Crucial P3 Plus QLC NVMe at 200%–226% TBW + failing `homelab-1` `/dev/sda`) remain tracked in [actions/01-ssd-endurance-and-btrfs-write-amplification.md](../actions/01-ssd-endurance-and-btrfs-write-amplification.md) and are planned over the coming months. Software-side mitigations (NVMe wear alerts, Btrfs mount options, Longhorn eviction buffer) are covered here.
> - **Cloudflare Access (`*.naguiar.dev`)** is protected by single-user OAuth in Cloudflare, so external hostnames are not treated as unauthenticated public exposures; only genuine Traefik/TLS/tunnel config bugs and optional IaC/hardening ideas are included below.

---

## Action Checklist

| Status | # | Action | Priority | Type | Summary |
| :--- | :--- | :--- | :--- | :--- | :--- |
| - [ ] | 01 | [Back Up Home Assistant Stack, Clean Up Paperless & Harden NAS Hyper Backup](./01-backup-home-assistant-paperless-and-offsite-321.md) | Critical | GitOps PR + NAS | Parts A & B done (`Google Drive 1` at `12:00` + weekly `09:30` integrity check, Google encryption accepted, all 6 HA PVCs on `longhorn` & `backup-daily` verified, `nbot` backed up, `paperless-consume` unchecked); remaining: verify Rotation, decide on empty `paperless-export`, confirm off-cluster SOPS `age` key, prune `archived-*`. |
| - [ ] | 02 | [Fix Traefik MetalLB Warning, TLS Centralization & Ingress Hardening](./02-fix-traefik-metallb-tls-and-ingress-hardening.md) | Critical | GitOps PR + Live Patch | Clear active MetalLB `LoadBalancerFailed` on `ingress-traefik-internal`, remove global `insecureSkipVerify` & unused `sablier`, fix `certificate-cloudflare` values bug & centralize TLS in a `traefik-system` `TLSStore`, add `TLSOption` + `accessLog` + `trustedIPs`, fix `cloudflared` origin/logLevel, switch `ds412` to HTTPS. |
| - [ ] | 03 | [Add ArgoCD Cascade-Delete Guardrails & Tune CMP Sidecar](./03-argocd-cascade-delete-guardrails-and-cmp-tuning.md) | High | GitOps PR | Set `crds.keep: true`, remove `resources-finalizer` from stateful/infra Apps, strip static `pre-delete-finalizer`s, fix `networking.yaml` `metallb-system` bootstrap, add resources/securityContext to `helmfile-plugin`, stop re-running `helmfile init --force`, bump tight limits, standardize `syncOptions`/`retry` & `AppProject`s. |
| - [ ] | 04 | [Harden PostgreSQL Least Privilege, DR Secrets & Sizing](./04-database-least-privilege-dr-secrets-and-tuning.md) | High | GitOps PR + Maintenance | Fix false `BACKUP_AND_RESTORE.md:247` DR claim & back up `postgres-superuser`, stop reflecting `postgres-superuser` into 10 namespaces (migrate to CNPG `Database` CRDs + `managed.roles`), pin PG 17 image, evaluate PgBouncer/memory sizing, enable operator `PodMonitor`, update stale `MAJOR_UPGRADE.md`, plan WAL/PITR & `postgres-3` placement. |
| - [ ] | 05 | [Add Alerting Dead Man's Switch & Close Observability Blind Spots](./05-monitoring-dead-mans-switch-and-alert-gaps.md) | High | GitOps PR | Route `Watchdog` to an external Dead Man's Switch (Healthchecks.io), fix broken `victoriametrics` IngressRoute (`kube-state-metrics`), add NVMe wear / `cert-manager` / Pi-hole / `cloudflared` / OpenObserve alerts & scrapes, stop duplicating OTLP metrics to OpenObserve, raise retention (`30d`/`14d`), add `vmalert`/`alertmanager` limits & PVC. |
| - [ ] | 06 | [Eliminate `cert-manager`, Tailscale & DNS Single Points of Failure](./06-cert-manager-tailscale-and-dns-ha-hardening.md) | High | GitOps PR | Make `cert-manager` `webhook`/`cainjector` HA (2x + PDB + anti-affinity), make Tailscale `Connector` HA (2x + `ProxyClass`), harden Pi-hole HA (secondary upstream DNS, `ClusterIP` Web UI, `antiaff.strict: true`, DNS port-53 probes, `nebula-sync`), add CoreDNS anti-affinity & `round_robin`, add `priorityClassName` on core networking daemons. |
| - [ ] | 07 | [Harden NixOS Nodes: Static IPs, Boot Rollback, Host SOPS & Kernel Tuning](./07-nixos-static-ips-boot-rollback-and-host-hardening.md) | High | NixOS Rebuild | Declare static node IPs (`192.168.1.100–102`), increase `configurationLimit`, switch k3s `--server` peers to ring + evaluate `--etcd-s3`, decouple `sops-nix` via host SSH keys & move `hashedPassword` out of Git, harden `kube-vip` static pod, tune `kube-reserved`/eviction/sysctls/watchdog/SSH/firewall, and add Btrfs `noatime,compress=zstd`. |
| - [ ] | 08 | [Tune Longhorn Eviction Buffer, NFS Mount Options & Snapshot Hygiene](./08-longhorn-eviction-buffer-and-nfs-modernization.md) | Medium | GitOps PR | Raise `storageMinimalAvailablePercentage` (`10` → `15–20`) above kubelet's 10% eviction cliff, re-enable `upgradeVersionCheck`, remove unused `longhorn-strict-slower-local`, raise `backup-monthly` retain, add NFS `mountOptions`/limits (or plan `csi-driver-nfs`), clean up unused `03_volume-snapshot` webhook cert/issuer. |
| - [ ] | 09 | [Add Workload Probes, Missing Resources & `PriorityClass` Tiers](./09-workload-probes-resources-and-priority-classes.md) | Medium | GitOps PR | Add probes to Vaultwarden (`/alive`), Affine, OpenObserve, Komga, Stash, Seerr, Tdarr, Ownfoil, Gluetun, Valkey & HA companions; add missing resources (`code-server`, `gluetun`, `manga-downloader`, `initContainers`, Radarr, HA stack, Linkwarden `512Mi` → `1.5Gi`); create `PriorityClass` tiers for N+1 memory headroom. |
| - [ ] | 10 | [Harden Workload SecurityContexts, `NetworkPolicy` & PSS Coverage](./10-workload-security-contexts-networkpolicies-and-pss.md) | Medium | GitOps PR | Add `securityContext` hardening across unhardened apps (Vaultwarden first), review `privileged: true` on Home Assistant/Matter & `PUID=0` on `code-server`, enable auth on Mosquitto & Affine Redis, expand `NetworkPolicy` baselines & infra PSS labels, standardize `default-headers` middleware. |
| - [ ] | 11 | [Standardize Charts, MetalLB/Multus & Clean Up Dead Configs](./11-metallb-multus-and-app-standardization-cleanup.md) | Low | GitOps PR + Live Cleanup | Scope MetalLB `L2Advertisement` & split IP pools, fix Multus CIDR/IPv6 & resources, fix dual-domain URL mismatches, align `bjw-s/app-template` `5.0.1` → `5.4.0`, declaratively manage `existingClaim` PVCs + `retain: true`, delete 4 orphaned `k8s/` folders, consolidate `.sops.yaml`, prune leftover live cluster objects (`kiali` CRB, old Intel lease, staging cert). |
| - [ ] | 12 | [Future Architecture & Hardware Evolution Roadmap](./12-future-architecture-and-hardware-roadmap.md) | Low | Planning / Future | Long-term roadmap: TLC/PLP NVMe + 32 GB RAM + UPS/NUT, Gateway API, Cilium + Hubble, Tailscale K8s API Proxy, OIDC SSO (Authentik/Authelia/Pocket ID), OpenTofu Cloudflare IaC, `ValidatingAdmissionPolicy`, and automated CNPG restore drills. |

---

## Suggested Execution Order

1. **Immediate Safety & Active Bugs**:
   - [02-fix-traefik-metallb-tls-and-ingress-hardening.md](./02-fix-traefik-metallb-tls-and-ingress-hardening.md) *(clears live `LoadBalancerFailed` warning and global `insecureSkipVerify`)*
   - [01-backup-home-assistant-paperless-and-offsite-321.md](./01-backup-home-assistant-paperless-and-offsite-321.md) *(Parts A & B done — only Rotation/DR-key check & optional `paperless-export`/`archived-*` cleanup left)*
   - [03-argocd-cascade-delete-guardrails-and-cmp-tuning.md](./03-argocd-cascade-delete-guardrails-and-cmp-tuning.md) *(eliminates accidental GitOps cascade-delete blast radius)*
   - [05-monitoring-dead-mans-switch-and-alert-gaps.md](./05-monitoring-dead-mans-switch-and-alert-gaps.md) *(ensures alerting & NVMe wear visibility cannot fail silently)*

2. **High-Value Resilience & Least Privilege**:
   - [04-database-least-privilege-dr-secrets-and-tuning.md](./04-database-least-privilege-dr-secrets-and-tuning.md)
   - [06-cert-manager-tailscale-and-dns-ha-hardening.md](./06-cert-manager-tailscale-and-dns-ha-hardening.md)
   - [07-nixos-static-ips-boot-rollback-and-host-hardening.md](./07-nixos-static-ips-boot-rollback-and-host-hardening.md)
   - [08-longhorn-eviction-buffer-and-nfs-modernization.md](./08-longhorn-eviction-buffer-and-nfs-modernization.md)

3. **Workload Hardening, Polish & Future Planning**:
   - [09-workload-probes-resources-and-priority-classes.md](./09-workload-probes-resources-and-priority-classes.md)
   - [10-workload-security-contexts-networkpolicies-and-pss.md](./10-workload-security-contexts-networkpolicies-and-pss.md)
   - [11-metallb-multus-and-app-standardization-cleanup.md](./11-metallb-multus-and-app-standardization-cleanup.md)
   - [12-future-architecture-and-hardware-roadmap.md](./12-future-architecture-and-hardware-roadmap.md)
