# Standardize Charts, MetalLB/Multus & Clean Up Dead Configs

- **Priority**: Low
- **Category**: Hygiene / Standardization / Cleanup
- **Type**: GitOps PR + Live Cleanup
- **Status**: Todo
- **Related Files**:
  - [k8s/01_setup/01_networking/metallb-configs.values.yaml](../k8s/01_setup/01_networking/metallb-configs.values.yaml)
  - [k8s/01_setup/01_networking/multus.values.yaml](../k8s/01_setup/01_networking/multus.values.yaml)
  - [k8s/01_setup/01_networking/multus-config.values.yaml](../k8s/01_setup/01_networking/multus-config.values.yaml)
  - [k8s/01_setup/04_intel-gpu-plugin/kustomize/daemonset.yaml](../k8s/01_setup/04_intel-gpu-plugin/kustomize/daemonset.yaml)
  - [k8s/04_monitoring/01_prometheus_backup/](../k8s/04_monitoring/01_prometheus_backup/)
  - [k8s/05_cluster-features/01_database/backup-restore/](../k8s/05_cluster-features/01_database/backup-restore/)
  - [k8s/05_cluster-features/03_smart-device-manager/](../k8s/05_cluster-features/03_smart-device-manager/)
  - [k8s/05_cluster-features/04_telegram-bot-notifier/](../k8s/05_cluster-features/04_telegram-bot-notifier/)
  - [k8s/10_apps/05_ai/](../k8s/10_apps/05_ai/)
  - [k8s/10_apps/](../k8s/10_apps/)

## Problem & Observed Evidence

1. **MetalLB & Multus Hygiene Gaps**:
   - `L2Advertisement` ([metallb-configs.values.yaml](../k8s/01_setup/01_networking/metallb-configs.values.yaml#L33-L40)) omits `interfaces: ["enp2s0"]`, advertising on all host interfaces; a single `IPAddressPool` with `autoAssign: true` mixes static VIPs (`.200`, `.205`, `.240`, `.249`, `.250`) with dynamic allocations.
   - [multus-config.values.yaml](../k8s/01_setup/01_networking/multus-config.values.yaml#L21-L35) configures `"range": "192.168.1.128/28"` (14 IPs) contradicting the documented `.128–.191` (`/26`) in `metallb-configs.values.yaml:24`, injects an unrouted IPv6 ULA `"range": "fd00::/64"`, and Multus/Whereabouts run without resource requests/limits (BestEffort QoS).
   - Also note the macvlan host-isolation caveat: `lan-bridge` pods (`home-assistant`, `esphome`, `zigbee2mqtt`) cannot reach host/MetalLB VIPs on the **same node** unless a host macvlan shim exists in NixOS (verify they only use ClusterIP Service DNS internally).
2. **Dual-Domain URL Mismatches (`.local.naguiar.dev` vs `.naguiar.dev`)**:
   - `vaultwarden` (`DOMAIN: https://vaultwarden.local.naguiar.dev`), `linkwarden` (`NEXTAUTH_URL`), `paperless` (`PAPERLESS_URL`), and `grafana` (`root_url`) hardcode `.local.naguiar.dev` while also served on `.naguiar.dev` (can cause WebAuthn/Passkey, OAuth callback, or email link mismatches externally).
3. **Chart Drift, Unversioned PVCs & Floating Local Defaults**:
   - **13 active releases** lag on `bjw-s/app-template` `5.0.1` while 6 releases use `5.4.0` (`02_media-flix`, `04_stash`, `08_affine`, `09_vaultwarden`, `10_nbot`, `11_actual`, `13_paperless`, `14_linkwarden`, `15_stirling-pdf`, `16_gaming`, `17_it-tools`, `18_will-be-done`, `04_monitoring/03_telemetry`).
   - 10 `existingClaim` PVCs in `02_media-flix` and `stash-config` in `04_stash` have no declarative PVC manifests in Git (would fail on clean GitOps rebuild), and 9 Longhorn-backed apps omit `retain: true` (`helm.sh/resource-policy: keep`).
   - Local chart `values.yaml` defaults in `03_tinfoil-switch/charts/tinfoil-hat/values.yaml` and `07_reader/charts/manga-*/values.yaml` still default to `:latest`; `AGENTS.md` still references `postgres-init:18` while apps use `:19`.
4. **Dead / Orphaned Repository Folders & Duplicated `.sops.yaml`**:
   - **4 unmanaged `k8s/` directories** + 1 stale DB folder (which also pollute `k8s/diff-all.sh` globs):
     - `k8s/04_monitoring/01_prometheus_backup/` (all commented out)
     - `k8s/05_cluster-features/03_smart-device-manager/` (`_helmfile.yaml`, disabled)
     - `k8s/05_cluster-features/04_telegram-bot-notifier/` (0-byte `helmfile.yaml` + leftover secret)
     - `k8s/10_apps/05_ai/` (all commented out; contains hardcoded default password in disabled postgres block)
     - `k8s/05_cluster-features/01_database/backup-restore/` (stale PG 16.4 manifest)
   - **15+ identical `.sops.yaml` files** scattered across `k8s/*/*` instead of a single root `.sops.yaml`.
   - Minor dead snippets: `08_affine/values/affine.values.yaml:1-4` (stale top-level `auth`/`architecture`), `17_it-tools` using `strategy: Recreate` despite being stateless (no PVC), `03_pihole-dns/helmfile.yaml:4-5` unused `bitnami` repo, `02_traefik/helmfile.yaml:37` `raw/raw` `2.0.0` vs `2.0.2`, `04_intel-gpu-plugin` mounting all `/dev` + unused writable `/var/run/cdi`, `docs/database_troubleshooting_guide.md:97` mentioning `helmfile apply`.
5. **Leftover Live Cluster Objects**:
   - Orphaned `ClusterRoleBinding/kiali` (no Kiali/Istio deployed).
   - 474-day-old `Lease/d1c7b6d5.intel.com` in `kube-system` (leftover from old Intel Device Plugins Operator).
   - Unused `Certificate/certificate-staging-tls` in `cert-manager-system` (and reflected copies in `default` & `media-flix`).

## Proposed Changes / Step-by-Step Plan

1. **Tighten MetalLB, Multus & Intel GPU Plugin**:
   - Add `interfaces: ["enp2s0"]` to `L2Advertisement` in [metallb-configs.values.yaml](../k8s/01_setup/01_networking/metallb-configs.values.yaml) and split static VIPs into a `autoAssign: false` pool separate from a small dynamic pool.
   - Reconcile `multus-config.values.yaml` IP range with the documented CIDR, remove unused `"range": "fd00::/64"`, and add resource requests/limits to Multus/Whereabouts.
   - Narrow `04_intel-gpu-plugin/kustomize/daemonset.yaml` `/dev` mount to `/dev/dri` and remove unused `/var/run/cdi` mount.
2. **Standardize Apps & Fix URL Mismatches**:
   - Decide canonical external vs internal URL for `vaultwarden` (`DOMAIN`), `linkwarden` (`NEXTAUTH_URL`), `paperless` (`PAPERLESS_URL`), and `grafana` (`root_url`) — if you primarily access Vaultwarden/Passkeys via `.naguiar.dev`, set `DOMAIN` to `https://vaultwarden.naguiar.dev` (or keep `.local` if LAN-only).
   - Upgrade `bjw-s/app-template` `5.0.1` → `5.4.0` across the 13 lagging releases (verify Helm diff cleanly — `5.x` is minor-compatible).
   - Add declarative PVC manifests for `media-flix`/`stash` `existingClaim`s and add `retain: true` on stateful `bjw-s` PVCs.
   - Switch stateless `it-tools` from `strategy: Recreate` to `RollingUpdate`.
3. **Clean Up Dead Repo Files & Consolidate `.sops.yaml`**:
   - Delete `01_prometheus_backup`, `03_smart-device-manager`, `04_telegram-bot-notifier`, `05_ai`, and `01_database/backup-restore/`.
   - Replace the 15+ duplicate `.sops.yaml` files with a single root `.sops.yaml` (verify `sops` path_regex rules match both `k8s/` and `nixos/` if keeping `nixos/.sops.yaml` separate for host keys in Action `07`).
   - Clean up minor dead config (`affine` lines 1–4, `pihole` unused `bitnami` repo, `docs/database_troubleshooting_guide.md:97`, `AGENTS.md` `postgres-init:19`).
4. **Prune Leftover Live Cluster Objects** (with user confirmation):
   - Delete `clusterrolebinding/kiali` and `lease/d1c7b6d5.intel.com -n kube-system`.
   - Remove `certificate-staging` from `03_cert-manager/helmfile.yaml` (if no longer needed) and confirm its secrets prune cleanly.

## Verification

- Verify `./k8s/diff-all.sh` runs cleanly without choking on empty/commented-out helmfiles.
- Verify all 35 ArgoCD Applications remain `Synced` & `Healthy` after `app-template` `5.4.0` alignment and MetalLB/Multus updates.
- Verify leftover cluster objects are gone:
  ```bash
  kubectl get clusterrolebinding kiali 2>&1
  kubectl get lease d1c7b6d5.intel.com -n kube-system 2>&1
  ```

## Risks & Dependencies

- **Consolidating `.sops.yaml`**: If Action `07` splits `nixos/.sops.yaml` to use per-node SSH host keys, keep a dedicated `nixos/.sops.yaml` (which overrides the root `.sops.yaml` for `nixos/secrets/`) and consolidate only the `k8s/` `.sops.yaml` files into one `k8s/.sops.yaml` (or root `.sops.yaml` with `path_regex`).
- **MetalLB pool split**: Ensure every existing static LoadBalancer IP (`192.168.1.193`, `.200`, `.205`, `.240`, `.249`, `.250`) remains inside a valid pool so MetalLB does not revoke any live IP during the change.
