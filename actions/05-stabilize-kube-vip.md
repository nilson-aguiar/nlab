# Stabilize `kube-vip` Control-Plane Static Pods

- **Priority**: High
- **Category**: Control Plane Reliability / NixOS
- **Type**: NixOS Rebuild (via GitOps PR)
- **Status**: Done (2026-12-04)
- **Related Files**:
  - [nixos/configuration.nix](../nixos/configuration.nix)

## Resolution (2026-12-04)

- Updated `kubeVipManifest` in [nixos/configuration.nix](../nixos/configuration.nix#L8-L80) (merged to `main` in `fd4dee9`):
  - Upgraded `ghcr.io/kube-vip/kube-vip` from `v1.1.2` to `v1.3.2` (fixing the `RemoveIPVSLB` nil-channel panic on leadership loss).
  - Relaxed leader-election timers (`vip_leaseduration: "15"`, `vip_renewdeadline: "10"`, `vip_retryperiod: "2"`).
  - Added `priorityClassName: system-node-critical` (`Priority: 2000001000`) and `Burstable` resource requests/limits (`requests: 25m/32Mi`, `limits: 128Mi`).
  - Cleaned up env vars (`vip_subnet: "32"`, `vip_nodename` via Downward API) and added `drop: [ALL]` to `securityContext.capabilities`.
- Rolled out via `nixos-rebuild switch` across `homelab-0`, `homelab-1`, and `homelab-2` and verified live: all 3 `kube-vip-homelab-*` pods are `1/1 Running` (`0` restarts) on `v1.3.2` with `plndr-cp-lock` actively renewing (`leaseDurationSeconds: 15`, `holderIdentity: homelab-0`).

## Problem & Observed Evidence

All three `kube-vip` static pods (`kube-vip-homelab-0`, `kube-vip-homelab-1`, `kube-vip-homelab-2` in `kube-system`, running `ghcr.io/kube-vip/kube-vip:v1.1.2`) are crashing roughly once per day:

1. **Restart counts (`kubectl get pods -n kube-system`)**:
   - `kube-vip-homelab-0`: **33 restarts** (in 33 days)
   - `kube-vip-homelab-1`: **34 restarts** (in 33 days)
   - `kube-vip-homelab-2`: **34 restarts** (in 33 days)
   - Last termination state on all three: `Reason: Error`, `Exit Code: 2`.
2. **Crash log (`kubectl logs -n kube-system kube-vip-homelab-0 --previous`)**:
   ```text
   E1203 06:51:53.709708 1 leaderelection.go:445] "Failed to update lease optimistically, falling back to slow path" err="Put \"https://kubernetes:6443/apis/coordination.k8s.io/v1/namespaces/kube-system/leases/plndr-cp-lock?timeout=10s\": context deadline exceeded" lock="kube-system/plndr-cp-lock"
   2026/12/03 06:51:55 INFO This node is becoming a follower within the cluster
   ...
   2026/12/03 06:51:55 ERROR lost leadership, restarting kube-vip
   panic: close of nil channel
   github.com/kube-vip/kube-vip/pkg/loadbalancer.(*IPVSLoadBalancer).RemoveIPVSLB(...)
   ```
   - Notice two things:
     1. Very aggressive leader-election timers in [nixos/configuration.nix](../nixos/configuration.nix#L42-L47) (`vip_leaseduration: "5"`, `vip_renewdeadline: "3"`, `vip_retryperiod: "1"`) cause `kube-vip` to drop the `192.168.1.121` VIP on any brief 3-second API/etcd hiccup.
     2. `kube-vip v1.1.2` hits a `panic: close of nil channel` inside `IPVSLoadBalancer.RemoveIPVSLB` during leadership loss when `lb_enable: "true"` is set.
3. **Missing PriorityClass & Resource Requests**:
   - `kube-vip` pods run with `Priority: 0` and `QoS Class: BestEffort` (`0` CPU/memory requests), making them vulnerable to preemption or throttling under node load.

## Proposed Changes / Step-by-Step Plan

1. **Update `kubeVipManifest` in [nixos/configuration.nix](../nixos/configuration.nix#L8-L71)**:
   - Increase leader election timers to standard Kubernetes defaults so brief API/etcd pauses don't flap the VIP:
     ```yaml
     - name: vip_leaseduration
       value: "15"
     - name: vip_renewdeadline
       value: "10"
     - name: vip_retryperiod
       value: "2"
     ```
   - Add `priorityClassName: system-node-critical` under `spec:` so `kube-vip` is never evicted/preempted before normal workloads.
   - Add modest resource requests (e.g., `requests: { cpu: "25m", memory: "32Mi" }`, `limits: { memory: "128Mi" }`) so it isn't `BestEffort`.
   - Upgrade `ghcr.io/kube-vip/kube-vip` to a newer patched tag where the `RemoveIPVSLB` nil-channel panic on leadership loss is resolved (or verify whether `lb_enable: "true"` is needed at all if clients talk directly to the ARP VIP `192.168.1.121:6443` on the leader node).
2. **Commit & push via GitOps PR** (rebased on `origin/main`) so the flake source on GitHub is updated.
3. **Apply rolling NixOS rebuild one node at a time** (start with a non-VIP-holder node first):
   ```bash
   sudo nixos-rebuild switch --upgrade --refresh --flake github:nilson-aguiar/nlab?dir=nixos
   ```
   Confirm `kube-vip-homelab-<n>` restarts cleanly with the new spec before moving to the next node.

## Verification

- Inspect the updated static pod specs and confirm `Priority: 2000001000` (`system-node-critical`), updated lease env vars, and `Ready: True`:
  ```bash
  kubectl describe pod -n kube-system kube-vip-homelab-0 kube-vip-homelab-1 kube-vip-homelab-2
  ```
- Monitor `RESTARTS` over several days to verify the daily crash loop has stopped:
  ```bash
  kubectl get pods -n kube-system -l '!k8s-app'
  kubectl get leases -n kube-system plndr-cp-lock -o yaml
  ```

## Risks & Dependencies

- **VIP brief failover**: When `nixos-rebuild switch` updates `/var/lib/rancher/k3s/agent/pod-manifests/kube-vip.yaml`, kubelet restarts that node's `kube-vip` pod. Rebuilding one node at a time ensures the other two nodes retain the `192.168.1.121` VIP seamlessly.
- **Note on NixOS rebuild**: Do not run `--upgrade` blindly if you only want your `configuration.nix` change without bumping `flake.lock` inputs—omit `--upgrade` if you want a targeted config-only rebuild (`sudo nixos-rebuild switch --refresh --flake ...`).
