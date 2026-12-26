# Homelab

[![Views](https://hits.sh/github.com/nilson-aguiar/nlab.svg?view=today-total&label=Views)](https://hits.sh/github.com/nilson-aguiar/nlab/)


This is the companion configuration that goes with the video from [Dreams of Autonomy](https://youtu.be/2yplBzPCghA).

This project is split into different directories depending on each service used.

## Requirements

To use this, you'll need the following installed on your sysetm

- nix
- kubectl
- helmfile
- helm
- git

Additionally, you'll also want to make changes to the user information found in the `nixos/configuration.nix`

## nixos

This directory contains the nixos configuration for setting
up each node with k3s.

The configuration makes use of nix flakes under the hood, with each node configuration being:

```
homelab-0
homelab-1
homelab-2
```

To set up a node from fresh, you can use [nixos-anywhere](https://github.com/nix-community/nixos-anywhere). This requires loading the nixos installer and then booting the node into it. You can then install remotely once you've set the nodes password using the `passwd` command. 

The command I use is as follows:

(you should run the command below in the directory where nixos configuration is located)
```shell
nix run github:nix-community/nixos-anywhere \
--extra-experimental-features "nix-command flakes" \
-- --flake '.#homelab-0' nixos@192.168.1.100 --build-on-remote
```

`--build-on-remote` is added in the end of the command in case you don't have a laptop with the same architecture, but cache won't be re-used in this case.

make sure to replace with your own ip.

After finished you can copy the connection details from `homelab-0` with:

```shell
scp -r naguiar@homelab-0:/etc/rancher/k3s/k3s.yaml .kube/config
```

Then open `.kube/config` and set the server endpoint to the Control Plane HA Virtual IP (VIP):
```yaml
server: https://192.168.1.121:6443
```
(or `https://k8s-api.local.naguiar.dev:6443` once internal DNS is mapped).

When changes are made you can update the node using:

```shell
sudo nixos-rebuild switch --upgrade --refresh --flake github:nilson-aguiar/nlab?dir=nixos
```

## helm

This directory is used to store the helm configuration of the node and is managed using [helmfile](https://github.com/helmfile/helmfile), which is a declarative spec for defining helm charts.

To install this on your cluster, you can simply use the following command.

```
helmfile apply
```


## kustomize

Kustomize allows you to manage multiple manifest files in a `Kustomize.yaml`, which also allows you to override values if you need to.

I don't use Kustomize that much in the video, but it's a tool I do often use and is available in `kubectl`.




## Nixos 

### update

```bash
sudo nixos-rebuild switch --upgrade --refresh --flake github:nilson-aguiar/nlab?dir=nixos
```


### clean up boot

```bash
nixos-rebuild list-generations

# Keep only the last two generations:
sudo nix-env -p /nix/var/nix/profiles/system --delete-generations +2

# Last resort, it will delete all previous generations and only the current
#sudo nix-collect-garbage -d

# As a separation of concerns - you will need to run this command to clean out boot
#sudo /run/current-system/bin/switch-to-configuration boot
```

## Operations & Runbooks

- [Cluster Shutdown & Physical Relocation Runbook](./docs/cluster_shutdown_and_relocation.md) — safe shutdown and startup scripts ([cluster-shutdown.sh](./scripts/cluster-shutdown.sh), [cluster-startup.sh](./scripts/cluster-startup.sh)) for moving the NixOS PCs and Synology NAS
- [Backup & Off-Site 3-2-1 Architecture](./docs/backup_architecture.md) — Longhorn, CloudNativePG, NFS StorageClasses, and Synology Hyper Backup schedule/scope
- [PostgreSQL Backup & Restore Runbook](./k8s/05_cluster-features/01_database/BACKUP_AND_RESTORE.md) — CloudNativePG backups and disaster recovery
- [CloudNativePG Database Troubleshooting Guide](./docs/database_troubleshooting_guide.md) — replication-slot WAL exhaustion and PVC resize recovery
- [Alerting Architecture](./docs/alerting_architecture.md) — `VMRule` discovery and placement conventions

