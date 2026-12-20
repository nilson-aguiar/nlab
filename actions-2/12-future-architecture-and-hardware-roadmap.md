# Future Architecture & Hardware Evolution Roadmap

- **Priority**: Low (Future Planning)
- **Category**: Architecture / Hardware / Automation
- **Type**: Long-Term Roadmap (Multi-Session / Hardware Refresh)
- **Status**: Idea Backlog
- **Related Files**:
  - [actions/01-ssd-endurance-and-btrfs-write-amplification.md](../actions/01-ssd-endurance-and-btrfs-write-amplification.md)
  - [nixos/configuration.nix](../nixos/configuration.nix)
  - [k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml](../k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml)
  - [k8s/05_cluster-features/07_tailscale-operator/values/tailscale-operator.values.yaml](../k8s/05_cluster-features/07_tailscale-operator/values/tailscale-operator.values.yaml)

## Purpose

This document tracks larger hardware upgrades and architectural evolutions identified during the **2026-12-19** cluster audit that are worth planning over the coming months rather than rushing into immediate PRs.

---

## 1. Hardware Resilience Refresh (Next Few Months)

1. **High-Endurance TLC / Enterprise PLP SSD Swap** *(tracked in [actions/01](../actions/01-ssd-endurance-and-btrfs-write-amplification.md))*:
   - Replace the 3x Crucial P3 Plus QLC NVMe drives (`200%–226%` TBW wear) and failing `homelab-1` Intel SATA SSD with high-TBW TLC or used enterprise SSDs with Power-Loss Protection (PLP) (e.g., **WD Red SN700**, **Kingston DC600M**, **Micron 7450**, **Samsung PM9A3** — 600–2,000+ TBW).
   - **Isolate etcd/OS from Longhorn data I/O**: Put OS + etcd on one drive/partition and Longhorn `/var/lib/longhorn` on a separate dedicated drive (formatted `ext4` or `xfs` with `noatime`, or Btrfs `nodatacow,noatime`) to eliminate the `raft proposal dropped` and controller leader-election timeout restarts (`snapshot-controller` 36 restarts, `nfs-provisioner` 27–31 restarts).
   - Resize ESP on `homelab-1` and `homelab-2` from `128 MB` → `1 GB` during disk replacement so all 3 nodes support 8–10 NixOS rollback generations.
2. **RAM Upgrade: 16 GB → 32 GB per Node**:
   - Current cluster RAM usage is **25.0 GiB actual / 26.4 GiB requested** against `28.7 GiB` 2-node survival capacity (~87–92% post-failure utilization).
   - Upgrading to 32 GB per node drops post-failure utilization to **<45%**, unlocking true N+1 fault tolerance plus comfortable headroom for heavier apps, PostgreSQL `shared_buffers`, or local AI/automation workloads.
3. **UPS + NUT (`nut_exporter`) Monitoring**:
   - Live SMART telemetry recorded **32–43 unsafe shutdowns on the NVMes** and **526 on `homelab-2`'s SATA SSD**.
   - Adding a modest UPS with **NUT** on NixOS (plus a `nut_exporter` scrape into VictoriaMetrics) enables automated graceful shutdowns before battery exhaustion, drastically reducing Btrfs/etcd corruption risk.

---

## 2. Networking & Zero-Trust Access Evolution

1. **Tailscale Kubernetes API Server Proxy & LAN Lockdown**:
   - Enable `apiServerProxyConfig.mode: "auth"` in `tailscale-operator` so `kubectl` access is authenticated via Tailscale identity/ACLs instead of exposing port `6443` (and SSH `22`) to the entire flat `192.168.1.0/24` LAN (which includes IoT devices).
   - Once verified, restrict ports `6443` and `22` in the NixOS host firewall to your workstation IP(s) / Tailscale interface only.
2. **Declarative Cloudflare Tunnel & Access via OpenTofu / Terraform**:
   - Manage Cloudflare Zero Trust Access policies, OAuth rules, DNS records, and Tunnel ingress config as code in a `terraform/` (or `tofu/`) directory so your OAuth protection is versioned, auditable, and reproducible alongside `k8s/` and `nixos/`.
3. **Self-Hosted OIDC SSO (`Pocket ID` / `Authentik` / `Authelia`)**:
   - Provides native OIDC SSO for **ArgoCD**, **Grafana**, **Paperless**, **Linkwarden**, **Affine**, **RomM**, and **OpenObserve**, eliminating local admin passwords and unifying LAN + remote auth.
4. **Kubernetes Gateway API Migration**:
   - Traefik v3.8 already supports Gateway API (`providers.kubernetesGateway.enabled: true` in [traefik.values.yaml](../k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml#L54-L59)). Migrating gradually from Traefik-specific `IngressRoute` CRDs to standard `Gateway` / `HTTPRoute` resources makes the ingress layer vendor-neutral.
5. **Cilium CNI + Hubble Evaluation** *(replacing Flannel + kube-proxy)*:
   - Provides eBPF-based L3/L4/L7 `CiliumNetworkPolicy`, **Hubble UI** real-time flow visualization (making strict least-privilege NetworkPolicies far easier to author and debug), WireGuard transparent pod-to-pod encryption, and optional native L2 Service announcements (potentially simplifying MetalLB).

---

## 3. Governance & Automated Disaster Recovery Drills

1. **Kubernetes `ValidatingAdmissionPolicy` (Built-In) or Kyverno**:
   - Prevent configuration regressions automatically at admission time: block `:latest` tags, warn/block missing `resources` or `probes`, and enforce baseline security policies on newly added apps.
2. **Automated Monthly PostgreSQL Restore-Verification CronJob**:
   - Schedule a monthly job that spins up a temporary CNPG cluster recovered from the latest `VolumeSnapshot` backup (`longhorn-backup-vsc`), verifies database connectivity and row counts across all 12 app databases, emits a `postgres_restore_drill_last_success_timestamp` metric (via Pushgateway/VictoriaMetrics), and tears down the temporary cluster.
3. **Staggered Automated NixOS Update Checks & NTP/Chrony Monitoring**:
   - Add a `VMRule` for `node_timex_offset_seconds` (tight clock sync is critical for etcd Raft and TLS) and consider an automated weekly flake-update PR workflow (like Renovate for `nixos/flake.lock`) paired with your staggered canary rollout (`homelab-0` → `homelab-1` → `homelab-2`).
