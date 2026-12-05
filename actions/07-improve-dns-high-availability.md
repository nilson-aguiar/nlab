# Improve Cluster and LAN DNS High Availability (`coredns` & `pihole`)

- **Priority**: High
- **Category**: Networking / DNS
- **Type**: GitOps PR + k3s Addon Config
- **Status**: Done (2026-12-05)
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

## Resolution & Live Verification (2026-12-05)

- **CoreDNS HA & Split-DNS (`kube-system`)**: Registered ArgoCD `Application/coredns` (`Synced` / `Healthy`) managing `HPA/coredns` (`minReplicas: 2`, `maxReplicas: 3`), `PDB/coredns` (`minAvailable: 1`), and `ConfigMap/coredns-custom` (`local.naguiar.dev:53` sequential to `192.168.1.250` -> `192.168.1.249`; `home:53` to `192.168.1.1`). Verified `2/2` freshly restarted CoreDNS pods running across `homelab-1` and `homelab-2` (`0` restarts).
- **Host / CoreDNS Circular Loop Removed (`homelab-0`, `homelab-1`, `homelab-2`)**: Rebuilt all 3 NixOS nodes with static `networking.hosts` for `homelab-0/1/2`, static `networking.nameservers = [ "1.1.1.1" "9.9.9.9" ]`, `networking.networkmanager.dns = "none"`, and `deny_interfaces="NetworkManager"`. Verified `/etc/resolv.conf` on all 3 nodes lists only `1.1.1.1` and `9.9.9.9` and CoreDNS rolled out onto the updated host DNS configuration.
- **Pi-hole Hardening & Secondary Redundancy (`pihole-system`)**: Hardened primary `pihole` (`192.168.1.250`, `homelab-0`, `Burstable` `50m`/`128Mi` requests and `512Mi` limit, `system-cluster-critical`, `maxDBdays = 30`, `dnsHostPort` disabled, anti-affinity) and deployed `pihole-secondary` (`192.168.1.249`, `homelab-1`, `500Mi` `RWO` Longhorn PVC, `Recreate` strategy) plus `externaldns-pihole-secondary` (`bjw-s/app-template`).
- **ExternalDNS v0.24.0 Sync Fix**: Switched both `externaldns-pihole` (`homelab-2`) and `externaldns-pihole-secondary` (`homelab-0`) to `registry: noop`, `policy: upsert-only`, and `--enable-legacy-annotation-prefix` (`external-dns.alpha.kubernetes.io/target`). Verified both report `71` source endpoints, `42` verified `*.local.naguiar.dev` A records, and `0` registry errors, with all `42` records populated in `pihole-secondary` and primary backfilled (`56` local A records).
- **Remaining Manual LAN Step**: Update the LAN router DHCP DNS2 from `192.168.1.1` to `192.168.1.249` (keeping DNS1 = `192.168.1.250`) and optionally Teleporter-copy custom domain rules (`Settings -> Teleporter`) to secondary Pi-hole. (Primary PVC `RWX -> RWO` migration remains tracked in [10-longhorn-tuning-and-rwx-to-rwo-migration.md](./10-longhorn-tuning-and-rwx-to-rwo-migration.md).)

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
