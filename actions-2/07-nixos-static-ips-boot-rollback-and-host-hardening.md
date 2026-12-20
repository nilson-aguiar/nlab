# Harden NixOS Nodes: Static IPs, Boot Rollback, Host SOPS & Kernel Tuning

- **Priority**: High
- **Category**: NixOS / Control Plane / Host Security
- **Type**: NixOS Rebuild (Staggered 1-Node-at-a-Time)
- **Status**: Todo
- **Related Files**:
  - [nixos/configuration.nix](../nixos/configuration.nix)
  - [nixos/hardware-configuration.nix](../nixos/hardware-configuration.nix)
  - [nixos/disko-config.nix](../nixos/disko-config.nix)
  - [nixos/flake.nix](../nixos/flake.nix)
  - [nixos/.sops.yaml](../nixos/.sops.yaml)

## Problem & Observed Evidence

1. **Router DHCP Dependency vs. Hardcoded Static Node IPs**:
   - [hardware-configuration.nix](../nixos/hardware-configuration.nix#L20) sets `networking.useDHCP = lib.mkDefault true;` (conflicting with `networking.networkmanager.enable = true`), relying on router `192.168.1.1` DHCP leases even though `192.168.1.100–102` are hardcoded across k3s, iptables intra-node rules, DNS, and VictoriaMetrics scrapes. If the router loses leases during a power outage recovery, the cluster cannot bootstrap.
2. **Zero Boot Rollback Generations on `homelab-1` & `homelab-2`**:
   - [configuration.nix](../nixos/configuration.nix#L121-L122): `configurationLimit = if meta.hostname == "homelab-0" then 2 else 1;`. Any bad kernel or NixOS rebuild leaves `homelab-1` and `homelab-2` with zero rollback entry in `systemd-boot` (requiring physical/live-USB recovery). Even `homelab-0` (1 GB ESP) is capped at `2`.
3. **Single Master SOPS Age Key on Every Node + Password Hash Committed in Git**:
   - [configuration.nix](../nixos/configuration.nix#L112) uses `/home/naguiar/.config/sops/age/keys.txt` — the exact same master age key that decrypts every Kubernetes secret in the repository. Compromising user `naguiar` on any node yields decryption keys for the entire repo.
   - [configuration.nix](../nixos/configuration.nix#L301) commits `hashedPassword = "$y$j9T$..."` directly in Git (and line 304 keeps a legacy `ssh-rsa` key).
4. **Control-Plane & Kubelet Reliability Gaps**:
   - **k3s star bootstrap**: Both `homelab-1` and `homelab-2` pass `--server https://homelab-0:6443` ([configuration.nix](../nixos/configuration.nix#L229-L233)) — if `homelab-0` is offline during a 2-node cold boot, both surviving servers target the dead node.
   - **No off-node etcd snapshots**: Local snapshots live on the same >200%-worn QLC NVMe drives (`--etcd-s3` unset).
   - **Tight kubelet reservations & eviction**: `kube-reserved=cpu=200m,memory=500Mi` underestimates k3s + etcd + containerd (~1–1.5 GiB), and `eviction-hard=memory.available<200Mi` (line 224) leaves almost no margin before the Linux OOM killer hits etcd/k3s (missing `eviction-soft` and `imagefs.available`).
   - **`kube-vip` static pod**: Mounts `/etc/rancher/k3s/k3s.yaml` **read-write** ([configuration.nix](../nixos/configuration.nix#L68-L70)) and omits `readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, and `seccompProfile: RuntimeDefault`.
   - **Missing sysctls, watchdog, Btrfs mount options & SSH/firewall scoping**:
     - Missing `fs.inotify.max_user_instances`, `vm.max_map_count`, `net.netfilter.nf_conntrack_max`, `kernel.panic = 10`, `kernel.panic_on_oops = 1`, and systemd `RuntimeWatchdogSec`.
     - [disko-config.nix](../nixos/disko-config.nix#L31-L67) omits `noatime` and `compress=zstd` on `/rootfs` and `/data`, increasing write amplification on the QLC NVMe drives (and uses unstable `/dev/nvme0n1` / `/dev/sda` paths).
     - OpenSSH omits `AllowUsers = [ "naguiar" ]`, `X11Forwarding = false`, `MaxAuthTries = 3`, `LoginGraceTime = 30`; intra-node iptables rules (`lines 389-393`) omit `-i enp2s0`.

## Proposed Changes / Step-by-Step Plan

### Part A: Declarative Static IPs & Boot Rollback
1. Declare per-host static IPv4 (`192.168.1.100/24`, `.101/24`, `.102/24`, gateway `192.168.1.1`, DNS `1.1.1.1` / `9.9.9.9`) on `enp2s0` in [nixos/configuration.nix](../nixos/configuration.nix) / `flake.nix` metadata and set `networking.useDHCP = false`.
2. Raise `boot.loader.systemd-boot.configurationLimit` on `homelab-0` to `8`. Check `/boot` usage on `homelab-1` and `homelab-2` (`df -h /boot`): if 2 kernels fit comfortably (<110 MB), raise to `2`; otherwise plan an ESP resize during the NVMe swap in [actions/01](../actions/01-ssd-endurance-and-btrfs-write-amplification.md).

### Part B: Host Secrets, SSH & Firewall Hardening
1. **Decouple NixOS `sops-nix` keys**: Configure `sops.age.sshKeyPaths = [ "/etc/ssh/ssh_host_ed25519_key" ];`, derive each node's age public key (`ssh-to-age`), add them to [nixos/.sops.yaml](../nixos/.sops.yaml) alongside your admin recovery key, and re-encrypt `nixos/secrets/secrets.yaml`. *(Note: only remove `/home/naguiar/.config/sops/age/keys.txt` from nodes if/when you also move ArgoCD's SOPS key to a Kubernetes `Secret`.)*
2. **Move `hashedPassword` out of Git**: Store the hash in `nixos/secrets/secrets.yaml` and reference `users.users.naguiar.hashedPasswordFile = config.sops.secrets."naguiar/hashedPassword".path;` (with `neededForUsers = true`). Rotate the password if the repo is public, and replace the legacy `ssh-rsa` key with `ssh-ed25519`.
3. **Tighten OpenSSH & Firewall**: Add `AllowUsers = [ "naguiar" ]`, `X11Forwarding = false`, `MaxAuthTries = 3`, `LoginGraceTime = 30`; add `-i enp2s0` to intra-node `iptables` allow rules in `extraCommands`.

### Part C: Control Plane, Kubelet, `kube-vip` & Filesystem Tuning
1. **k3s ring peers & off-node etcd snapshots**:
   - Switch `--server` flags to a ring (`homelab-0 → homelab-1`, `homelab-1 → homelab-2`, `homelab-2 → homelab-0`).
   - Optionally enable `--etcd-s3` (using Cloudflare R2 / Backblaze B2 / NAS S3) for automated off-node etcd snapshots.
2. **Kubelet & kernel tuning**:
   - Raise `kube-reserved=cpu=300m,memory=1Gi`, set `eviction-hard=memory.available<500Mi,nodefs.available<10%,imagefs.available<15%`, and add `eviction-soft=memory.available<1Gi` (`eviction-soft-grace-period=memory.available=2m`).
   - Add sysctls: `fs.inotify.max_user_instances = 1024`, `vm.max_map_count = 262144`, `net.netfilter.nf_conntrack_max = 131072`, `kernel.panic = 10`, `kernel.panic_on_oops = 1`.
   - Enable systemd watchdog (`RuntimeWatchdogSec = "30s"`, `RebootWatchdogSec = "5min"`).
3. **Harden `kube-vip` static pod**: Add `readOnly: true` to `/etc/kubernetes/admin.conf` mount, `readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, `seccompProfile: RuntimeDefault`; remove the duplicate `tmpfiles.rules` / `activationScripts` write (keep one canonical mechanism).
4. **Btrfs write reduction & dead config cleanup**:
   - Add `noatime` and `compress=zstd:1` to `/` mount options (and `noatime` to `/data`) in NixOS `fileSystems` / `disko-config.nix` (apply carefully — confirm `disko-config.nix` doesn't fight `hardware-configuration.nix`).
   - Remove unused `virtualisation.docker.logDriver = "json-file"`, duplicate `sops-nix` import in `configuration.nix:85`, and review whether `hardware.bluetooth.enable = true` is needed on all 3 nodes.

## Verification

- Roll out **one node at a time** (`homelab-0` canary first via `sudo nixos-rebuild switch --flake ...`), verifying after each node:
  - Static IP (`ip -4 addr show enp2s0`), SSH login, k3s Ready & etcd voting (`kubectl get nodes`), `kube-vip` healthy (`kubectl get pods -n kube-system -l ...`), and Btrfs mount options (`findmnt / /data`).
  - `sysctl fs.inotify.max_user_instances vm.max_map_count net.netfilter.nf_conntrack_max`.

## Risks & Dependencies

- **Static IP lockout risk**: Double-check `enp2s0` interface name, `/24` prefix, and gateway `192.168.1.1` on each node before rebuilding, and test `nixos-rebuild test` on `homelab-0` first so a reboot reverts automatically if networking breaks.
- **ESP space on `homelab-1`/`homelab-2`**: Check `df -h /boot` before bumping `configurationLimit` from `1` to `2` on the 128 MB ESP nodes so `nixos-rebuild` doesn't fail with `No space left on device`.
- **`kube-reserved` bump**: Raising `kube-reserved` memory from `500Mi` to `1Gi` reduces allocatable RAM by `500Mi` per node — check `kubectl describe nodes` headroom before applying.
