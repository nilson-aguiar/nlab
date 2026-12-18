# Harden Cluster & Host Security and Pin Mutable Image Tags

- **Priority**: Low
- **Category**: Security
- **Type**: GitOps PR + NixOS Rebuild
- **Status**: In Progress (Parts A & C in GitOps PR; Part B NixOS deferred to separate PR)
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

### Part A: Pin All Mutable Image Tags (GitOps PR — Implemented)
1. Pinned `vaultwarden/server:latest` -> `1.37.5` in [vaultwarden.values.yaml](../k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml).
2. Pinned `travisghansen/argo-cd-helmfile:latest` -> `travisghansen/argo-cd-helmfile:latest@sha256:aca0876bbb1dc76e50858364abe64dae72c8c93dc6496e2b5af103fd2c570fd6` in [argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml) (upstream has no tagged release since `v0.3.13` in 2024-10; digest pinning keeps it immutable while allowing Renovate digest updates).
3. Pinned all 5 `busybox:latest` initContainers in `media-flix` to `busybox:1.38.0` (matching the live digest): `tdarr` (`permissions-config`, `permissions-server`), `tautulli` (`permissions-config`), `maintainerr` (`permissions-config`), and `seerr` (`permissions-config`).

### Part B: Tighten NixOS Host Config ([nixos/configuration.nix](../nixos/configuration.nix) — Deferred to Follow-Up PR)
1. **Enable NixOS firewall** with canary gating on `homelab-0` first (`networking.firewall.enable = (meta.hostname == "homelab-0");`), `networking.firewall.checkReversePath = "loose"` (required for MetalLB/Flannel asymmetric traffic), trusted interfaces `cni0` / `flannel.1`, and explicit allowed TCP/UDP ports:
   - Core k3s/MetalLB/Longhorn/monitoring/Matter ports: `6443`, `10250`, `2379–2380`, `8472/udp`, `7946/tcp+udp`, `9500–9503`, `3260/tcp`, `9100`, `5540/udp`, `5580/tcp`.
   - Additional live host/scrape ports discovered during audit: `2381/tcp` (etcd metrics), `10249/tcp` / `10257/tcp` / `10259/tcp` (k3s control-plane metrics), `2112/tcp` (kube-vip metrics), `9120/tcp` (metallb-speaker metrics), `20211/tcp` (`netalertx` `hostNetwork`), and `5353/udp` (mDNS for Matter).
2. **Restrict kubeconfig permissions**: change `--write-kubeconfig-mode "0644"` to `"0600"` (or `"0640"` with a dedicated group), keeping `kube-vip` unaffected since `kube-vip` runs as root/hostPath.
3. **Harden SSH** (keep both existing authorized keys, including the `"home"` `ssh-rsa` key, to avoid lockout):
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
4. **Clean up bootstrap flags**: Remove `--cluster-init` (now that etcd is initialized) and verify `"k3s/token"` isn't needed before removing it.

### Part C: Cluster Network & Pod Security Posture (GitOps PR — Implemented)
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
