# Disable Unused MetalLB FRR Stack and Fix IPAddressPool Range

- **Priority**: Medium
- **Category**: Networking
- **Type**: GitOps PR
- **Status**: In Progress (PR ready — pending merge and manual ArgoCD sync of networking)
- **Related Files**:
  - [k8s/01_setup/01_networking/helmfile.yaml](../k8s/01_setup/01_networking/helmfile.yaml)
  - [k8s/01_setup/01_networking/metallb.values.yaml](../k8s/01_setup/01_networking/metallb.values.yaml)
  - [k8s/01_setup/01_networking/metallb-configs.values.yaml](../k8s/01_setup/01_networking/metallb-configs.values.yaml)
  - [11-argocd-drift-pdb-and-dex-cleanup.md](./11-argocd-drift-pdb-and-dex-cleanup.md)

## Implementation & Post-Merge Rollout

- **Verified chart schema (`metallb/metallb:0.16.2`)**: Confirmed via `helm show values`, `helm template`, and `helmfile template` that setting `frrk8s.enabled: false` and `speaker.frr.enabled: false` in [metallb.values.yaml](../k8s/01_setup/01_networking/metallb.values.yaml) removes `DaemonSet/metallb-frr-k8s`, `Deployment/metallb-frr-k8s-statuscleaner`, `Service/frr-k8s-webhook-service`, `ValidatingWebhookConfiguration/frr-k8s-validating-webhook-configuration`, FRR RBAC/Secret/ConfigMap, and `METALLB_BGP_TYPE=frr-k8s` while keeping native `metallb-speaker` (L2 + memberlist) and `metallb-controller` intact.
- **Updated `IPAddressPool/pool` in [metallb-configs.values.yaml](../k8s/01_setup/01_networking/metallb-configs.values.yaml)**: Split `addresses` to `192.168.1.192-192.168.1.229` and `192.168.1.240-192.168.1.250` with `avoidBuggyIPs: true`. This excludes the `.255` LAN broadcast address and carves out `.230–.239` (actively occupied by static Multus Home Assistant pods `.230`–`.233` on `lan-bridge`) while preserving all active `LoadBalancer` IPs (`.192`, `.193`, `.200`, `.205`, `.240`, `.249`, `.250`).
- **Pre-sync cluster check**: Confirmed `Application/networking` is already `Synced` and `Healthy` at `7e66de8`, and the 3 `FRRNodeState` objects (`homelab-0`, `homelab-1`, `homelab-2`) have empty default configs and no finalizers.
- **Post-merge rollout**:
  1. Merge this PR into `main`.
  2. In ArgoCD UI, inspect the diff for `Application/networking` and click **Sync** with **Prune** enabled (do not run `helmfile apply`).
  3. Run the verification commands below, then mark Action 09 as Done in this file and [actions/README.md](./README.md).

## Problem & Observed Evidence

1. **Unused FRR Stack Running 16 Extra Containers**:
   - `kubectl get ipaddresspools,l2advertisements,bgppeers,bgpadvertisements -n metallb-system` confirms you only use `L2Advertisement/pool` (zero `BGPPeer` or `BGPAdvertisement` resources).
   - However, [k8s/01_setup/01_networking/helmfile.yaml](../k8s/01_setup/01_networking/helmfile.yaml#L11-L14) installs `metallb/metallb` (`0.16.2`) without a values file, enabling `frr-k8s` by default.
   - As a result, `metallb-frr-k8s` runs **5 containers per node (15 total)** plus `metallb-frr-k8s-statuscleaner` (17–21 restarts on FRR pods, consuming ~300 MiB RAM across the cluster and adding a validating webhook).
2. **`IPAddressPool/pool` Includes the LAN Broadcast Address (`.255`)**:
   - [k8s/01_setup/01_networking/metallb-configs.values.yaml](../k8s/01_setup/01_networking/metallb-configs.values.yaml#L26-L28) defines:
     - `addresses: ["192.168.1.192/26"]` (covers `.192` through `.255`)
     - `avoidBuggyIPs: false` (observed live via `kubectl get ipaddresspools -n metallb-system`)
   - On a `192.168.1.0/24` LAN, `192.168.1.255` is the **subnet broadcast address** (`.192` can also be avoided if desired via `avoidBuggyIPs`). If MetalLB ever assigns `.255`, traffic breaks badly across the LAN.

## Proposed Changes / Step-by-Step Plan

1. **Create `k8s/01_setup/01_networking/metallb.values.yaml`** to switch MetalLB back to native L2/memberlist mode without FRR:
   ```yaml
   frrk8s:
     enabled: false
   speaker:
     frr:
       enabled: false
   ```
   *(Double-check the exact chart schema for `metallb/metallb:0.16.2` via `helm show values metallb/metallb --version 0.16.2` before committing, as chart keys occasionally change between minor releases.)*
2. **Reference `metallb.values.yaml` in [k8s/01_setup/01_networking/helmfile.yaml](../k8s/01_setup/01_networking/helmfile.yaml#L11-L14)**:
   ```yaml
   - name: metallb
     chart: metallb/metallb
     namespace: metallb-system
     version: 0.16.2
     values:
       - ./metallb.values.yaml
   ```
3. **Exclude `.255` (and `.192`) in [k8s/01_setup/01_networking/metallb-configs.values.yaml](../k8s/01_setup/01_networking/metallb-configs.values.yaml#L26-L28)**:
   ```yaml
   addresses:
     - 192.168.1.192-192.168.1.250
   avoidBuggyIPs: true
   ```
   *(Current LoadBalancer IPs observed: `.192`, `.193`, `.194`, `.200`, `.205`, `.240`, `.250` — all fit safely inside `.192–.250`.)*
4. **Commit on a feature branch rebased on `origin/main` and open a PR**:
   - Note that the `networking` ArgoCD Application currently has manual sync (`AUTOSYNC: <none>` and `Status: OutOfSync` — see [11-argocd-drift-pdb-and-dex-cleanup.md](./11-argocd-drift-pdb-and-dex-cleanup.md)). Review the diff in ArgoCD before clicking Sync (do not run `helmfile apply`).

## Verification

- Verify `metallb-frr-k8s-*` pods and `frr-k8s-validating-webhook-configuration` are removed:
  ```bash
  kubectl get pods,svc -n metallb-system
  ```
- Verify `IPAddressPool/pool` excludes `.255` and has `AVOID BUGGY IPS: true`:
  ```bash
  kubectl get ipaddresspools,l2advertisements -n metallb-system
  ```
- Confirm existing LoadBalancer services (`192.168.1.200` Traefik, `192.168.1.250` Pi-hole, `192.168.1.240` Mosquitto, etc.) remain reachable.

## Risks & Dependencies

- **Networking `OutOfSync` prerequisite**: Check what is currently `OutOfSync` in `Application/networking` ([11-argocd-drift-pdb-and-dex-cleanup.md](./11-argocd-drift-pdb-and-dex-cleanup.md)) before syncing this PR so you don't accidentally revert or prune an unintended manual resource.
- **Brief ARP/L2 reconvergence**: Restarting `metallb-speaker` takes a few seconds per node; existing connections may experience a momentary L2 blip during speaker rollout.
