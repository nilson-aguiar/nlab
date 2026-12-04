# Harden Cluster & Host Security and Pin Mutable Image Tags

- **Priority**: Low
- **Category**: Security
- **Type**: GitOps PR + NixOS Rebuild
- **Status**: Todo
- **Related Files**:
  - [nixos/configuration.nix](../nixos/configuration.nix)
  - [k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml](../k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml)
  - [k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml](../k8s/05_cluster-features/05_argo-cd/values/argocd.values.yaml)
  - [k8s/10_apps/02_media-flix/values/tdarr.values.yaml](../k8s/10_apps/02_media-flix/values/tdarr.values.yaml)
  - [k8s/05_cluster-features/01_database/](../k8s/05_cluster-features/01_database/)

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

### Part A: Pin All Mutable Image Tags (GitOps PR)
1. Check currently running image versions/digests in the cluster (`kubectl get pod -n vaultwarden vaultwarden-0 -o jsonpath='{.status.containerStatuses[0].imageID}'`), then pin exact versions (e.g., `vaultwarden/server:<version>`, `busybox:1.38.0`, and an explicit tag/digest for `travisghansen/argo-cd-helmfile` or a custom pinned image).
2. Let Renovate/Dependabot or intentional PRs manage future updates.

### Part B: Tighten NixOS Host Config ([nixos/configuration.nix](../nixos/configuration.nix))
1. **Enable NixOS firewall** with explicit allowed TCP/UDP ports for k3s (`6443`, `10250`, `2379–2380`), Flannel VXLAN (`8472/udp`), MetalLB (`7946/tcp+udp`), Longhorn (`9500–9503`, `3260/tcp` or intra-node trust), node-exporter (`9100`), Matter (`5540/udp`, `5580/tcp`), and trusted interface `cni0` / `flannel.1` (test carefully on one node before rolling to all 3!).
2. **Restrict kubeconfig permissions**: change `--write-kubeconfig-mode "0644"` to `"0600"` (or `"0640"` with a dedicated group), keeping `kube-vip` unaffected since `kube-vip` runs as root/hostPath.
3. **Harden SSH**:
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
4. **Clean up bootstrap flags**: Remove `--cluster-init` (line 182, now that etcd is initialized) and verify `"k3s/token"` isn't needed before removing it.

### Part C: Cluster Network & Pod Security Posture (Incremental)
1. **Evaluate removing `cloudnative-pg/service/postgres` LoadBalancer** (`192.168.1.192:5432`) if external LAN tools don't need direct DB access — use `kubectl port-forward` or Tailscale proxy when admin access is needed.
2. **Start with non-breaking Pod Security Standards in `audit`/`warn` mode** on app namespaces (`pod-security.kubernetes.io/warn: baseline`), and add `NetworkPolicy` isolation around `vaultwarden` and `cloudnative-pg` (allowing ingress only from namespaces that actually connect to Postgres).

## Verification

- Verify zero `:latest` or `:stable` image tags remain in running pods:
  ```bash
  kubectl get pods -A -o jsonpath='{range .items[*]}{.metadata.namespace}{"/"}{.metadata.name}{" -> "}{range .spec.containers[*]}{.image}{" "}{end}{"\n"}{end}' | grep -E ':latest|:stable'
  ```
- After NixOS firewall rollout on one node, verify k3s, Longhorn replication, MetalLB L2, and pod-to-pod traffic across nodes still succeed (`kubectl get nodes`, `kubectl get volumes.longhorn.io -n longhorn-system`).

## Risks & Dependencies

- **Firewall lockout / split-brain risk**: Never enable `networking.firewall.enable = true` across all 3 nodes simultaneously. Test on `homelab-0` first with a local/console recovery plan, verify Flannel VXLAN (`8472/udp`), etcd (`2379-2380/tcp`), kubelet (`10250/tcp`), Longhorn instance-manager/iSCSI ports, and MetalLB speaker (`7946`) all pass between nodes before rolling to `homelab-1` and `homelab-2`.
- **Flannel/CNI check**: Ensure `networking.firewall.trustedInterfaces = [ "flannel.1" "cni0" ];` (and Longhorn/MetalLB requirements) are properly configured so pod-to-pod and pod-to-service traffic isn't dropped.
