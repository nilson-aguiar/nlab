# Harden Cluster & Host Security and Pin Mutable Image Tags

- **Priority**: Low
- **Category**: Security
- **Type**: GitOps PR + NixOS Rebuild
- **Status**: Done (2026-12-19)
- **Related Files**:
  - [nixos/configuration.nix](../nixos/configuration.nix)
  - [k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml](../k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml)
  - [k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml)
  - [k8s/10_apps/02_media-flix/values/tdarr.values.yaml](../k8s/10_apps/02_media-flix/values/tdarr.values.yaml)
  - [k8s/10_apps/02_media-flix/values/tautulli.values.yaml](../k8s/10_apps/02_media-flix/values/tautulli.values.yaml)
  - [k8s/10_apps/02_media-flix/values/maintainerr.values.yaml](../k8s/10_apps/02_media-flix/values/maintainerr.values.yaml)
  - [k8s/10_apps/02_media-flix/values/seerr.values.yaml](../k8s/10_apps/02_media-flix/values/seerr.values.yaml)
  - [k8s/10_apps/06_n8n/values/n8n.values.yaml](../k8s/10_apps/06_n8n/values/n8n.values.yaml)
  - [k8s/05_cluster-features/01_database/](../k8s/05_cluster-features/01_database/)
  - [k8s/05_cluster-features/05_argo-cd/applications/](../k8s/05_cluster-features/05_argo-cd/applications/)

## Problem & Observed Evidence

1. **Unpinned Mutable Container Image Tags (`:latest` / `:stable`)**:
   - `vaultwarden`: `vaultwarden/server:latest` ([vaultwarden.values.yaml](../k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml#L28-L29)) — your password manager runs an unpinned rolling tag!
   - `argocd-repo-server`: `travisghansen/argo-cd-helmfile:latest` ([argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml#L762))
   - `tdarr` initContainers: `busybox:latest` ([tdarr.values.yaml](../k8s/10_apps/02_media-flix/values/tdarr.values.yaml#L20-L31))
   - ~~`stash-downloader-stash-update`: `busybox:stable`~~ *(pinned to `busybox:1.38` in [04-refactor-stash-cronjobs.md](./04-refactor-stash-cronjobs.md))*
2. **NixOS Host Security & k3s Flag Hygiene ([nixos/configuration.nix](../nixos/configuration.nix))**:
   - Line 283: `networking.firewall.enable = false;` completely disables host firewalls on all 3 nodes.
   - Line 181: `--write-kubeconfig-mode "0644"` leaves `/etc/rancher/k3s/k3s.yaml` (which embeds cluster-admin client certs) world-readable to any local user/process on the hosts.
   - Line 277: `services.openssh.enable = true;` without explicitly setting `settings.PasswordAuthentication = false` and `settings.PermitRootLogin = "no"`.
   - Lines 182 & 191–195: `services.k3s.extraFlags` passes both `--cluster-init` and `--server https://homelab-*:6443` simultaneously, and `sops.secrets` defines an unused `"k3s/token"` alongside `"k3s/tokenFile"`.
   - Also check `users.users.naguiar.openssh.authorizedKeys.keys` (line 228) includes a legacy `ssh-rsa` key alongside `ssh-ed25519`.
3. **PostgreSQL Exposed on LAN LoadBalancer IP**:
   - `cloudnative-pg/service/postgres` (`LoadBalancer`, `192.168.1.192:5432`) exposes port 5432 to the entire `192.168.1.0/24` LAN.
4. **No `NetworkPolicy` or `PodSecurityAdmission` in Workload Namespaces**:
   - `kubectl get networkpolicy -A` shows policies only in `longhorn-system` and orphaned `influxdb`. No Pod Security Standards (`pod-security.kubernetes.io/enforce` or `audit`) are configured on user namespaces.

## Proposed Changes / Step-by-Step Plan

### Part A: Pin All Mutable Image Tags (Done — merged in `c41127f` & validated live)
1. Pinned `vaultwarden/server:latest` -> `1.37.5` in [vaultwarden.values.yaml](../k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml).
2. Pinned `travisghansen/argo-cd-helmfile:latest` -> `travisghansen/argo-cd-helmfile:latest@sha256:aca0876bbb1dc76e50858364abe64dae72c8c93dc6496e2b5af103fd2c570fd6` in [argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml) (upstream has no tagged release since `v0.3.13` in 2024-10; digest pinning keeps it immutable while allowing Renovate digest updates).
3. Pinned all 5 `busybox:latest` initContainers in `media-flix` to `busybox:1.38.0` (matching the live digest): `tdarr` (`permissions-config`, `permissions-server`), `tautulli` (`permissions-config`), `maintainerr` (`permissions-config`), and `seerr` (`permissions-config`).

### Part B: Tighten NixOS Host Config ([nixos/configuration.nix](../nixos/configuration.nix) — Done, merged in `3daf9f7` & `d38095f` & validated live)
1. **NixOS host firewall** (`networking.firewall.enable = true;` persisted and validated live across `homelab-0`, `homelab-1`, and `homelab-2`):
   - `checkReversePath = "loose"` and `logReversePathDrops = true` (prevents MetalLB L2 / Flannel asymmetric packet drops and logs any RPF drops).
   - `trustedInterfaces = [ "cni0" "flannel.1" ]` for CNI pod bridge and Flannel VXLAN overlay traffic.
   - LAN-accessible host ports: `22/tcp` (auto-opened by `services.openssh`), `6443/tcp` (k3s API / kube-vip VIP), `5353/udp` (mDNS for Matter/Thread), and `5540/udp` (Matter operational protocol).
   - Intra-node allowlist via `networking.firewall.extraCommands` (`192.168.1.100`, `192.168.1.101`, `192.168.1.102`) covering etcd `2379–2381`, Flannel VXLAN `8472/udp`, MetalLB speaker `7946` + `9120`, kubelet/k3s metrics `10249`/`10250`/`10257`/`10259`, node-exporter `9100`, kube-vip `2112`, Matter WS `5580`, and NetAlertX `20211` without exposing them to the rest of the LAN.
   - **Validated (2026-12-19)**: `firewall`, `sshd`, and `k3s` active and persisted on all 3 nodes; `k3s.yaml` `0600`; LAN access restricted to `22`/`6443` (and `5353`/`5540` UDP), with `2379`, `9100`, `10250`, `20211`, and `5580` blocked from LAN; `52/52` VictoriaMetrics targets `up`; `36/36` Longhorn volumes healthy; `3/3` CNPG instances healthy; `35/35` ArgoCD apps Synced/Healthy.
2. **Restricted kubeconfig permissions**: changed `--write-kubeconfig-mode "0644"` to `"0600"` (`kube-vip` runs as root/hostPath and is unaffected).
3. **Hardened SSH** (kept both existing authorized keys, including the `"home"` `ssh-rsa` key, to avoid lockout):
   ```nix
   services.openssh = {
     enable = true;
     settings = {
       PasswordAuthentication = false;
       KbdInteractiveAuthentication = false;
       PermitRootLogin = "no";
     };
   };
   ```
4. **Cleaned up bootstrap flags & unused secret**: removed `--cluster-init` from `services.k3s.extraFlags` and removed unused `sops.secrets."k3s/token"` (keeping `"k3s/tokenFile"`).

### Part C: Cluster Network & Pod Security Posture (Done — merged in `c41127f` & validated live)
1. **Removed `cloudnative-pg/service/postgres` LoadBalancer** (`192.168.1.192:5432`): deleted [service.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/service.yaml), removed it from [kustomization.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/kustomization.yaml), and switched `n8n` from `postgres.cloudnative-pg.svc.cluster.local` to `postgres-rw.cloudnative-pg.svc.cluster.local` in [n8n.values.yaml](../k8s/10_apps/06_n8n/values/n8n.values.yaml). Use `kubectl port-forward` or Tailscale proxy when external admin access is needed.
2. **Added `NetworkPolicy` isolation** for `cloudnative-pg` ([networkpolicy.yaml](../k8s/05_cluster-features/01_database/postgres-cluster/networkpolicy.yaml): `postgres-ingress` allowing intra-namespace 5432/8000, app namespaces on 5432, `monitoring`/`grafana` on 5432, and `monitoring`/`vmagent` on 9187) and `vaultwarden` ([vaultwarden.values.yaml](../k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml): allowing `traefik-system`/`traefik` on TCP 80, keeping `IngressRoute/vaultwarden` name via `forceRename: vaultwarden`).
3. **Configured non-breaking Pod Security Standards (`audit` / `warn: baseline`)** via `managedNamespaceMetadata.labels` across the 18 workload/database ArgoCD `Application` manifests in [k8s/05_cluster-features/05_argo-cd/applications/](../k8s/05_cluster-features/05_argo-cd/applications/).

## Verification

- Verify zero `:latest` or `:stable` image tags remain in running pods:
  ```bash
  kubectl get pods -A -o jsonpath='{range .items[*]}{.metadata.namespace}{"/"}{.metadata.name}{" -> "}{range .spec.containers[*]}{.image}{" "}{end}{"\n"}{end}' | grep -E ':latest|:stable'
  ```
- After NixOS firewall rollout on one node, verify k3s, Longhorn replication, MetalLB L2, and pod-to-pod traffic across nodes still succeed (`kubectl get nodes`, `kubectl get volumes.longhorn.io -n longhorn-system`).

## Risks & Dependencies

- **Firewall lockout / split-brain risk**: Never enable `networking.firewall.enable = true` across all 3 nodes simultaneously. Test on `homelab-0` first with a local/console recovery plan, verify Flannel VXLAN (`8472/udp`), etcd (`2379-2380/tcp`), kubelet (`10250/tcp`), Longhorn instance-manager/iSCSI ports, and MetalLB speaker (`7946`) all pass between nodes before rolling to `homelab-1` and `homelab-2`.
- **Flannel/CNI check**: Ensure `networking.firewall.trustedInterfaces = [ "flannel.1" "cni0" ];` (and Longhorn/MetalLB requirements) are properly configured so pod-to-pod and pod-to-service traffic isn't dropped.
- **Post-rollout follow-up (Matter UDP subscriptions)**: After enabling the firewall on `homelab-2`, `matter-server` began logging recurring `Subscription Liveness timeout` errors on all 6 Matter nodes (`1`, `6`, `7`, `8`, `9`, `10`) followed by immediate re-subscription. Follow up in a targeted NixOS PR to raise `net.netfilter.nf_conntrack_udp_timeout` / `nf_conntrack_udp_timeout_stream` and permit inbound UDP `--sport 5540` from local Thread/LAN subnets (`fd00::/8`, `fe80::/10`, `192.168.1.0/24`).
