# Refactor 5x Per-Minute `stash` CronJobs and Secretize API Token

- **Priority**: Critical
- **Category**: Workload Efficiency / Storage Endurance / Security
- **Type**: GitOps PR
- **Status**: Done (2026-12-04)
- **Related Files**:
  - [k8s/10_apps/04_stash/cronjob.values.yaml](../k8s/10_apps/04_stash/cronjob.values.yaml)
  - [k8s/10_apps/04_stash/helmfile.yaml](../k8s/10_apps/04_stash/helmfile.yaml)
  - [k8s/10_apps/04_stash/charts/ytdlp/](../k8s/10_apps/04_stash/charts/ytdlp/)
  - [k8s/10_apps/04_stash/charts/ytdlp/files/watcher.py](../k8s/10_apps/04_stash/charts/ytdlp/files/watcher.py)
  - [01-ssd-endurance-and-btrfs-write-amplification.md](./01-ssd-endurance-and-btrfs-write-amplification.md)
  - [06-fix-oomkills-vmsingle-jellyfin.md](./06-fix-oomkills-vmsingle-jellyfin.md)

## Resolution (2026-12-04)

- Replaced the per-minute `ytdlp` `CronJob`s with per-channel `Deployment`s (`replicas: 1`, `strategy: Recreate`, soft `topologySpreadConstraints` across `homelab-0`/`1`/`2`), omitting expired `until` channels (`Europe/Amsterdam`).
- Added [watcher.py](../k8s/10_apps/04_stash/charts/ytdlp/files/watcher.py) with warm in-process `yt_dlp` availability probing, `PYTHONPYCACHEPREFIX=/tmp/pycache` in RAM `emptyDir`, `45s` startup jitter, crash-safe `.part` recovery, `MAX_DURATION_SECONDS` (`1800s`) `SIGINT` segmenting, and immediate Stash `MetadataScan` triggers on finalized recordings.
- Moved `TOKEN` / `STASH_TOKEN` into `Secret/stash-downloader-stash-token` (`secretKeyRef`), pinned `stash-downloader-stash-update` to `busybox:1.38`, and added resource requests/limits and `ttlSecondsAfterFinished: 3600`.
- **Live verification (2026-12-04)**: `kubectl get deploy,pods -n stash -o wide` and `kubectl top pods -n stash` confirm 6 per-channel `Deployment`s running evenly across all 3 nodes (`0m` CPU, `57–64Mi` RAM each, `0` restarts over 20–23h), and `cronjob.batch/stash-downloader-stash-update` references `secretKeyRef` (`stash-downloader-stash-token`).
- **Remaining follow-up**: Confirm the Stash API key in `k8s/10_apps/04_stash/secrets/cronjob.values.secret.yaml` has been rotated in the Stash UI (since the old token was previously deployed in plaintext).

## Problem & Observed Evidence

1. **7,200 Pods / 14,400 Containers Created Every Day**:
   - In [k8s/10_apps/04_stash/cronjob.values.yaml](../k8s/10_apps/04_stash/cronjob.values.yaml#L10), `configs.schedule` is `"*/1 * * * *"`.
   - Five `stash-downloader-ytdlp-*` CronJobs run every single minute, each creating an `initContainer` (`init-rename-part-files`, `busybox:1.38`) plus a main `ytdlp-runner` container (`jauderho/yt-dlp:2026.11.23`), totaling **7,200 Pods and 14,400 containers/day**.
   - **Cluster-wide blast radius**:
     - **Etcd & API churn**: Constant Pod/Job creation and deletion accelerates NVMe SSD wear across all 3 control-plane/etcd nodes (`PercentageUsed` already 196–221%).
     - **VictoriaMetrics cardinality explosion**: Each Pod gets a unique name (`...-29938452-v5tlk`), producing ~50,000+ unique ephemeral pod/container time series over `vmsingle`'s 7-day retention window. This directly drove the slow `kube_pod_container_resource_limits` / `kube_pod_status_phase` queries seen in `vmsingle`'s OOMKill logs.
     - **Stale Failed Jobs**: `failedJobsHistoryLimit: 1` leaves old failed Jobs around indefinitely (some 20–60 days old).
2. **Plaintext API Token Embedded in CronJob Spec**:
   - `cronjob.batch/stash-downloader-stash-update` embeds a hardcoded plaintext `TOKEN` environment variable directly in its container spec instead of sourcing it from a Kubernetes `Secret` (`valueFrom.secretKeyRef`).
3. **Missing Resource Requests/Limits & Drift**:
   - `stash-downloader-*` CronJob containers have `resources: {}` (`BestEffort`), and the deployed `yt-dlp` image tag (`2026.11.23`) differs from `cronjob.values.yaml` (`2026.10.26`).

## Proposed Changes / Step-by-Step Plan

1. **Eliminate Per-Minute Pod Churn** (choose Approach A for maximum impact, or Approach B as an immediate quick fix):
   - **Approach A (Recommended — Single Long-Lived Polling Deployment)**:
     - Replace the 5 per-minute CronJobs in [k8s/10_apps/04_stash/charts/ytdlp/](../k8s/10_apps/04_stash/charts/ytdlp/) with a lightweight long-lived `Deployment` (`replicas: 1`, `strategy: Recreate`) running the 5 watchers in parallel or sequentially on a `sleep 60`–`300` loop inside one pod (preserving the `SIGTERM -> SIGINT` graceful trap and `.part` rename logic).
     - Result: drops from **7,200 Pods/day to 1 Pod total**, cutting etcd writes, containerd overlayfs churn, and VictoriaMetrics cardinality dramatically.
   - **Approach B (Quick Mitigation if keeping CronJobs)**:
     - Change `configs.schedule` in [cronjob.values.yaml](../k8s/10_apps/04_stash/cronjob.values.yaml#L10) from `"*/1 * * * *"` to `"*/10 * * * *"` or `"*/15 * * * *"` (90–93% reduction in pod creation).
     - Set `ttlSecondsAfterFinished: 300` on the Job template so completed/failed Jobs are auto-pruned cleanly.
2. **Add Resource Requests/Limits and Sync Tag**:
   - Define `resources` on the runner (e.g., `requests: { cpu: 25m, memory: 64Mi }`, `limits: { memory: 512Mi }`).
   - Align `image.tag` in `cronjob.values.yaml` with the intended pinned tag.
3. **Move Stash API `TOKEN` into a SOPS-Encrypted Secret**:
   - Update the `stash-downloader-stash-update` template to read `TOKEN` via `valueFrom.secretKeyRef` (referencing a Secret managed by `secrets/cronjob.values.secret.yaml`).
   - Add placeholder in `k8s/10_apps/04_stash/secrets/cronjob.values.secret.yaml`:
     ```yaml
     stashUpdate:
       apiKey: "<REPLACE_WITH_STASH_API_KEY>"
     ```
   - Rotate the exposed API key in Stash UI (since the old token was committed/deployed in plaintext), put the new token in the secret file, and encrypt with SOPS (`sops -e -i k8s/10_apps/04_stash/secrets/cronjob.values.secret.yaml`).
4. **Commit on a feature branch rebased on `origin/main` and push PR** (do not run `helmfile apply`).

## Verification

- Confirm no per-minute Pods are being spawned in `stash`:
  ```bash
  kubectl get cronjobs,jobs,pods -n stash
  ```
- Confirm `stash-downloader-stash-update` references a `Secret` rather than a literal `value:`:
  ```bash
  kubectl get cronjob stash-downloader-stash-update -n stash -o yaml
  ```
- Watch VictoriaMetrics memory usage stabilize over the next 24–48 hours (`kubectl top pods -n monitoring`).

## Risks & Dependencies

- **Wait for active downloads**: If switching from CronJobs to a Deployment, time the ArgoCD sync when no active download is running, or keep `init-rename-part-files` logic at container startup so interrupted `.part` files aren't lost.
- **Impacts**: Directly relieves pressure for [01-ssd-endurance-and-btrfs-write-amplification.md](./01-ssd-endurance-and-btrfs-write-amplification.md) and [06-fix-oomkills-vmsingle-jellyfin.md](./06-fix-oomkills-vmsingle-jellyfin.md).
