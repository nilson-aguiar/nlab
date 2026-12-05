# Improve Cluster and LAN DNS High Availability (`coredns` & `pihole`)

- **Priority**: High
- **Category**: Networking / DNS
- **Type**: GitOps PR + k3s Addon Config
- **Status**: In Progress (PR ready — pending merge, ArgoCD sync, NixOS rebuild, and router DHCP update)
- **Related Files**:
  - [k8s/03_ingress-dns/01_coredns/helmfile.yaml](../k8s/03_ingress-dns/01_coredns/helmfile.yaml)
  - [k8s/03_ingress-dns/01_coredns/kustomize/kustomization.yaml](../k8s/03_ingress-dns/01_coredns/kustomize/kustomization.yaml)
  - [k8s/03_ingress-dns/01_coredns/kustomize/hpa.yaml](../k8s/03_ingress-dns/01_coredns/kustomize/hpa.yaml)
  - [k8s/03_ingress-dns/01_coredns/kustomize/pdb.yaml](../k8s/03_ingress-dns/01_coredns/kustomize/pdb.yaml)
  - [k8s/03_ingress-dns/01_coredns/kustomize/coredns-custom.yaml](../k8s/03_ingress-dns/01_coredns/kustomize/coredns-custom.yaml)
  - [k8s/05_cluster-features/05_argo-cd/applications/coredns.yaml](../k8s/05_cluster-features/05_argo-cd/applications/coredns.yaml)
  - [k8s/03_ingress-dns/03_pihole-dns/helmfile.yaml](../k8s/03_ingress-dns/03_pihole-dns/helmfile.yaml)
  - [k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml)
  - [k8s/03_ingress-dns/03_pihole-dns/values/pihole-secondary.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole-secondary.values.yaml)
  - [k8s/03_ingress-dns/03_pihole-dns/values/externaldns.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/externaldns.values.yaml)
  - [k8s/03_ingress-dns/03_pihole-dns/values/externaldns-secondary.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/externaldns-secondary.values.yaml)
  - [k8s/03_ingress-dns/03_pihole-dns/values/pihole.ingress.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.ingress.values.yaml)
  - [nixos/configuration.nix](../nixos/configuration.nix)

## Problem & Observed Evidence

1. **`kube-system/coredns` runs a single replica (`1/1`)**:
   - Even though `Deployment/coredns` already defines `topologySpreadConstraints` across `kubernetes.io/hostname`, `spec.replicas` is `1` (currently pinned on `homelab-2`).
   - If `homelab-2` reboots or `coredns` restarts, **all in-cluster DNS fails** until rescheduled.
2. **`pihole-system/pihole` runs a single replica (`1/1`) with `BestEffort` QoS**:
   - [pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml#L6-L147) sets `replicaCount: 1` and `resources: {}` with no `priorityClassName`.
   - Pi-hole holds a `500Mi` `RWX` Longhorn PVC (`pihole-system/pihole`) and runs `externalTrafficPolicy: Local` on `192.168.1.250`.
3. **Observed DNS Failures**:
   - `cloudflared` pods across all 3 nodes restarted on 2026-12-02 with:
     `lookup _v2-origintunneld._tcp.argotunnel.com on 10.43.0.10:53: server misbehaving`.

## Proposed Changes / Step-by-Step Plan

1. **Scale `coredns` to 2–3 replicas**:
   - Because k3s manages `coredns` via its embedded addon (`objectset.rio.cattle.io/owner-name: coredns`), manually running `kubectl scale` is overwritten by k3s on restarts.
   - Check how k3s deploys CoreDNS (`HelmChart` vs static addon manifest in `/var/lib/rancher/k3s/server/manifests/coredns.yaml` on server nodes). In k3s, you can manage a `HelmChartConfig` (if helm-managed) or deploy a custom `PodDisruptionBudget` (`minAvailable: 1` if `replicas >= 2`) + `HorizontalPodAutoscaler` (`minReplicas: 2`, `maxReplicas: 3`) targeting `coredns` in `kube-system` so k3s doesn't revert `replicas: 1`—or disable k3s's built-in `coredns` (`--disable coredns` in `nixos/configuration.nix`) and manage CoreDNS declaratively via ArgoCD/Helmfile.
2. **Prevent CoreDNS -> Pi-hole Circular Loops**:
   - Inspect `/etc/resolv.conf` on `homelab-0/1/2` (from NetworkManager). If the nodes' upstream DNS points to Pi-hole (`192.168.1.250`), then `coredns` (`forward . /etc/resolv.conf`) depends on Pi-hole, while `externaldns-pihole` and pods inside the cluster depend on `coredns`—a reboot deadlock if Pi-hole is down.
   - Fix by either setting explicit upstream resolvers in `/etc/coredns/custom/*.override` (e.g., `1.1.1.1` / `9.9.9.9` or router `192.168.1.1` with a `forward local.naguiar.dev 192.168.1.250` split) OR configuring NixOS host DNS cleanly.
3. **Harden `pihole` in [k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.values.yaml)**:
   - Add resource requests and limits (e.g., `requests: { cpu: 50m, memory: 128Mi }`, `limits: { memory: 512Mi }`).
   - Consider running a second independent Pi-hole release (`pihole-secondary` with `antiaff.enabled: true` and a dedicated MetalLB IP, plus a second `external-dns` instance) or configuring a reliable secondary DNS on your LAN DHCP server.
   - Note: `pihole-dns` ArgoCD app currently has manual sync (`OutOfSync` — see [11-argocd-drift-pdb-and-dex-cleanup.md](./11-argocd-drift-pdb-and-dex-cleanup.md)). Sync/review it before applying changes, and migrate Pi-hole's PVC from `RWX` to `RWO` if keeping `replicaCount: 1` ([10-longhorn-tuning-and-rwx-to-rwo-migration.md](./10-longhorn-tuning-and-rwx-to-rwo-migration.md)).

## Verification

- Confirm CoreDNS runs >=2 replicas spread across different nodes:
  ```bash
  kubectl get pods -n kube-system -l k8s-app=kube-dns -o wide
  ```
- Confirm `pihole` has requests/limits and responds on `192.168.1.250`:
  ```bash
  kubectl describe pod -n pihole-system -l app=pihole
  ```
- Check `cloudflared` logs for absence of `10.43.0.10:53: server misbehaving`:
  ```bash
  kubectl logs -n cloudflare -l app.kubernetes.io/name=cloudflared --tail=20
  ```

## Rollout Sequence (Post-Merge)

1. Merge PR to `main`.
2. In ArgoCD UI, review diff and sync `pihole-dns` first (brings up `pihole-secondary` on `192.168.1.249`, hardens primary `pihole` on `192.168.1.250`, upgrades to `2.39.0` / `external-dns 1.24.0`, prunes stale `Ingress/pihole`, drops unused `lan-bridge` annotation). Verify both `pihole` and `pihole-secondary` pods are Ready on different nodes and answering DNS on `192.168.1.250` and `192.168.1.249`.
3. In ArgoCD UI, sync `argo-cd` (registers the `coredns` Application, which auto-syncs `HPA/coredns`, `PDB/coredns`, and `ConfigMap/coredns-custom` in `kube-system`). Verify 2 `coredns` pods are Ready on different nodes.
4. On each NixOS node (`homelab-0`, `homelab-1`, `homelab-2`), one at a time, run:
   ```bash
   sudo nixos-rebuild switch --upgrade --refresh --flake github:nilson-aguiar/nlab?dir=nixos
   ```
   Verify `cat /etc/resolv.conf` shows only `1.1.1.1` and `9.9.9.9` (no `192.168.1.250`) and `getent hosts homelab-0 homelab-1 homelab-2` resolves statically.
5. Run `kubectl rollout restart deploy/coredns -n kube-system` so existing CoreDNS pods recreate with the new `/etc/resolv.conf` (`1.1.1.1` / `9.9.9.9`).
6. Update LAN router DHCP DNS2 from `192.168.1.1` to `192.168.1.249` (keeping DNS1 = `192.168.1.250`). Optionally use Pi-hole Teleporter (`Settings -> Teleporter`) to copy custom domain rules from primary to secondary Pi-hole.

## Risks & Dependencies

- **Do not disable k3s CoreDNS without a replacement ready**: If switching to GitOps-managed CoreDNS, keep the cluster DNS ClusterIP `10.43.0.10` unchanged so kubelet `--cluster-dns` continues working without node restarts.
- **Related**: [11-argocd-drift-pdb-and-dex-cleanup.md](./11-argocd-drift-pdb-and-dex-cleanup.md) (`pihole-dns` `OutOfSync`), [10-longhorn-tuning-and-rwx-to-rwo-migration.md](./10-longhorn-tuning-and-rwx-to-rwo-migration.md) (Pi-hole `RWX` PVC).
