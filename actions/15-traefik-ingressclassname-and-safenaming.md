# Migrate Traefik IngressRoutes to `spec.ingressClassName` and Configure `safeNaming`

- **Priority**: Low
- **Category**: Ingress / Traefik Hygiene & Future-Proofing
- **Type**: GitOps PR
- **Status**: Todo
- **Related Files**:
  - [k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml](../k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml)
  - [k8s/03_ingress-dns/02_traefik/values/extras.values.yaml](../k8s/03_ingress-dns/02_traefik/values/extras.values.yaml)
  - [k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/networking/ingress-route.yml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/networking/ingress-route.yml)
  - [k8s/10_apps/03_tinfoil-switch/charts/tinfoil-hat/templates/ingressRoute.yaml](../k8s/10_apps/03_tinfoil-switch/charts/tinfoil-hat/templates/ingressRoute.yaml)
  - [k8s/10_apps/03_tinfoil-switch/values.yaml](../k8s/10_apps/03_tinfoil-switch/values.yaml)
  - Remaining `IngressRoute` manifests across `k8s/` (39 files total; listed in Part A below)

## Problem & Observed Evidence

1. **Deprecated `kubernetes.io/ingress.class` Annotation on All 38 Live `IngressRoute`s**:
   - Observed in Traefik `v3.8.0` (Helm chart `43.0.0`) logs on all 3 pods (`homelab-0`, `homelab-1`, `homelab-2`), flooding logs on startup and every dynamic config reload:
     ```text
     WRN 'kubernetes.io/ingress.class' is a deprecated annotation, please use spec.ingressClassName instead. providerName=kubernetescrd
     ```
   - Repository audit (`git grep -n "kubernetes.io/ingress.class" k8s/`) shows **40 active occurrences across 39 files** (38 live cluster `IngressRoute`s, including `influxdb/influx-ingress-route` tracked for removal in [14-cleanup-orphaned-resources-and-namespaces.md](./14-cleanup-orphaned-resources-and-namespaces.md), plus 2 unmanaged entries in `k8s/04_monitoring/01_prometheus_backup/ingress.values.yaml`).
   - While still honored in Traefik v3.8, the annotation is deprecated and slated for removal in a future Traefik major version (v4).
2. **`providers.kubernetesCRD.safeNaming` Is Unset**:
   - Observed on every Traefik pod startup:
     ```text
     WRN SafeNaming is not explicitly set: generated routers, middlewares and services will use the legacy naming scheme, under which names can collide across namespaces or resources. It is recommended to explicitly set the SafeNaming option, to `true` on new setups, or to `false` to keep the legacy behavior and silence this warning. providerName=kubernetescrd
     ```
   - Introduced in Traefik `v3.7.11+` and exposed natively in Helm chart `43.0.0` via `providers.kubernetesCRD.safeNaming`.

## Proposed Changes / Step-by-Step Plan

### Part A: Migrate `IngressRoute` Manifests from `kubernetes.io/ingress.class` to `spec.ingressClassName: traefik-external`

In each affected `IngressRoute`, remove `kubernetes.io/ingress.class: traefik-external` from `metadata.annotations` (keep `external-dns.alpha.kubernetes.io/target`, or remove `annotations:` altogether when it becomes empty, as in `traefik-dashboard`) and add `ingressClassName: traefik-external` under `spec:`:

```yaml
# Before
metadata:
  annotations:
    external-dns.alpha.kubernetes.io/target: 192.168.1.200
    kubernetes.io/ingress.class: traefik-external
spec:
  entryPoints:
    - websecure

# After
metadata:
  annotations:
    external-dns.alpha.kubernetes.io/target: 192.168.1.200
spec:
  ingressClassName: traefik-external
  entryPoints:
    - websecure
```

Affected files (39 files with active annotations + 1 Helm template):

1. **Custom Helm Chart Templates (2 charts — update templates as well as values)**:
   - [k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/networking/ingress-route.yml](../k8s/02_storage/02_longhorn-storage/longhorn-custom-definitions/templates/networking/ingress-route.yml): remove `kubernetes.io/ingress.class: traefik-external` from `metadata.annotations` and add `ingressClassName: traefik-external` under `spec:`.
   - [k8s/10_apps/03_tinfoil-switch/charts/tinfoil-hat/templates/ingressRoute.yaml](../k8s/10_apps/03_tinfoil-switch/charts/tinfoil-hat/templates/ingressRoute.yaml): render `spec.ingressClassName` from `.Values.ingressRoute.ingressClassName`:
     ```yaml
     spec:
       {{- with .Values.ingressRoute.ingressClassName }}
       ingressClassName: {{ . }}
       {{- end }}
     ```
     and in [k8s/10_apps/03_tinfoil-switch/values.yaml](../k8s/10_apps/03_tinfoil-switch/values.yaml), move `kubernetes.io/ingress.class: traefik-external` out of `ingressRoute.annotations` to `ingressRoute.ingressClassName: traefik-external`.

2. **Standalone Kustomize / Raw YAML Manifests (9 files)**:
   - [k8s/03_ingress-dns/04_network-resources/kustomize/ds412-ingressroute.yaml](../k8s/03_ingress-dns/04_network-resources/kustomize/ds412-ingressroute.yaml)
   - [k8s/04_monitoring/01_victoriametrics/kustomize/alertmanager-ingress.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/alertmanager-ingress.yaml)
   - [k8s/04_monitoring/01_victoriametrics/kustomize/grafana-ingress.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/grafana-ingress.yaml)
   - [k8s/04_monitoring/01_victoriametrics/kustomize/vm-ingress.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/vm-ingress.yaml)
   - [k8s/04_monitoring/01_victoriametrics/kustomize/vmagent-ingress.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/vmagent-ingress.yaml)
   - [k8s/04_monitoring/01_victoriametrics/kustomize/vmsingle-ingress.yaml](../k8s/04_monitoring/01_victoriametrics/kustomize/vmsingle-ingress.yaml)
   - [k8s/05_cluster-features/05_argo-cd/kustomize/ingress.yaml](../k8s/05_cluster-features/05_argo-cd/kustomize/ingress.yaml)
   - [k8s/10_apps/01_home-assistant/base/home-assistant/ingress-route.yaml](../k8s/10_apps/01_home-assistant/base/home-assistant/ingress-route.yaml)
   - [k8s/10_apps/06_n8n/kustomize/ingress.yaml](../k8s/10_apps/06_n8n/kustomize/ingress.yaml)

3. **`raw/raw` Chart Values Files (3 active + 2 legacy/backup)**:
   - Active:
     - [k8s/03_ingress-dns/02_traefik/values/extras.values.yaml](../k8s/03_ingress-dns/02_traefik/values/extras.values.yaml) (also drop the now-empty `annotations:` block on `traefik-dashboard`)
     - [k8s/03_ingress-dns/03_pihole-dns/values/pihole.ingress.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/pihole.ingress.values.yaml) (2 `IngressRoute` entries: `pihole-ingress-route` and `pihole-secondary-ingress-route`)
     - [k8s/04_monitoring/03_telemetry/values/otlp.ingress.values.yaml](../k8s/04_monitoring/03_telemetry/values/otlp.ingress.values.yaml)
   - Legacy / backup:
     - [k8s/05_cluster-features/02_influxdb/values/ingress.values.yaml](../k8s/05_cluster-features/02_influxdb/values/ingress.values.yaml) (abandoned; skip if deleted via [14-cleanup-orphaned-resources-and-namespaces.md](./14-cleanup-orphaned-resources-and-namespaces.md))
     - [k8s/04_monitoring/01_prometheus_backup/ingress.values.yaml](../k8s/04_monitoring/01_prometheus_backup/ingress.values.yaml) (2 `IngressRoute` entries; backup-only)

4. **`bjw-s/app-template` `rawResources` Values Files (23 files)**:
   - [k8s/04_monitoring/03_telemetry/values/openobserve.values.yaml](../k8s/04_monitoring/03_telemetry/values/openobserve.values.yaml)
   - [k8s/10_apps/02_media-flix/values/lidarr.values.yaml](../k8s/10_apps/02_media-flix/values/lidarr.values.yaml)
   - [k8s/10_apps/02_media-flix/values/maintainerr.values.yaml](../k8s/10_apps/02_media-flix/values/maintainerr.values.yaml)
   - [k8s/10_apps/02_media-flix/values/plex.values.yaml](../k8s/10_apps/02_media-flix/values/plex.values.yaml)
   - [k8s/10_apps/02_media-flix/values/prowlarr.values.yaml](../k8s/10_apps/02_media-flix/values/prowlarr.values.yaml)
   - [k8s/10_apps/02_media-flix/values/qb.values.yaml](../k8s/10_apps/02_media-flix/values/qb.values.yaml)
   - [k8s/10_apps/02_media-flix/values/radarr.values.yaml](../k8s/10_apps/02_media-flix/values/radarr.values.yaml)
   - [k8s/10_apps/02_media-flix/values/seerr.values.yaml](../k8s/10_apps/02_media-flix/values/seerr.values.yaml)
   - [k8s/10_apps/02_media-flix/values/sonarr.values.yaml](../k8s/10_apps/02_media-flix/values/sonarr.values.yaml)
   - [k8s/10_apps/02_media-flix/values/tautulli.values.yaml](../k8s/10_apps/02_media-flix/values/tautulli.values.yaml)
   - [k8s/10_apps/02_media-flix/values/tdarr.values.yaml](../k8s/10_apps/02_media-flix/values/tdarr.values.yaml)
   - [k8s/10_apps/04_stash/stash.values.yaml](../k8s/10_apps/04_stash/stash.values.yaml)
   - [k8s/10_apps/07_reader/komga.values.yaml](../k8s/10_apps/07_reader/komga.values.yaml)
   - [k8s/10_apps/08_affine/values/affine.values.yaml](../k8s/10_apps/08_affine/values/affine.values.yaml)
   - [k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml](../k8s/10_apps/09_vaultwarden/values/vaultwarden.values.yaml)
   - [k8s/10_apps/10_nbot/values/nbot.values.yaml](../k8s/10_apps/10_nbot/values/nbot.values.yaml)
   - [k8s/10_apps/11_actual/values/actual.values.yaml](../k8s/10_apps/11_actual/values/actual.values.yaml)
   - [k8s/10_apps/13_paperless/values/paperless.values.yaml](../k8s/10_apps/13_paperless/values/paperless.values.yaml)
   - [k8s/10_apps/14_linkwarden/values/linkwarden.values.yaml](../k8s/10_apps/14_linkwarden/values/linkwarden.values.yaml)
   - [k8s/10_apps/15_stirling-pdf/values/stirling-pdf.values.yaml](../k8s/10_apps/15_stirling-pdf/values/stirling-pdf.values.yaml)
   - [k8s/10_apps/16_gaming/values/romm.values.yaml](../k8s/10_apps/16_gaming/values/romm.values.yaml)
   - [k8s/10_apps/17_it-tools/values/it-tools.values.yaml](../k8s/10_apps/17_it-tools/values/it-tools.values.yaml)
   - [k8s/10_apps/18_will-be-done/values/will-be-done.values.yaml](../k8s/10_apps/18_will-be-done/values/will-be-done.values.yaml)

### Part B: Explicitly Configure `providers.kubernetesCRD.safeNaming`

In [k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml](../k8s/03_ingress-dns/02_traefik/values/traefik.values.yaml#L42-L49), set `safeNaming` explicitly under `providers.kubernetesCRD:`:

- **Option 1 (`safeNaming: true`, recommended for long-term hygiene)**: Switches internal CRD router, middleware, and service names from legacy `<namespace>-<name>-<hash>` to collision-safe `<namespace>_<name>_<index>`. Repo audit confirmed zero active `traefik.ingress.kubernetes.io/*` cross-provider annotations in `k8s/` (only a commented-out line in [k8s/10_apps/06_n8n/values/n8n.values.yaml](../k8s/10_apps/06_n8n/values/n8n.values.yaml#L267)), and zero `k8s/` references to `traefik_router*` or `traefik_service*` metric names. Check any custom Grafana dashboards or VictoriaMetrics queries filtering by `router` or `service` labels.
- **Option 2 (`safeNaming: false`, zero-impact)**: Explicitly opts out to keep legacy naming and preserve existing Prometheus/OTLP metric label continuity while silencing the startup warning.

```yaml
providers:  # @schema additionalProperties: false
  kubernetesCRD:
    enabled: true
    ingressClass: "traefik-external"
    safeNaming: true # or false to keep legacy router/service naming
```

### Part C: Validate & Deploy via GitOps PR

1. Work on a feature branch rebased on `origin/main`.
2. Validate rendered manifests locally with `helmfile template` / `./k8s/diff-all.sh` (do **not** run `helmfile apply` or `./k8s/update-all.sh`).
3. Commit and push via PR so ArgoCD syncs the updated manifests.

## Verification

- Confirm no active `kubernetes.io/ingress.class` annotations remain in `k8s/` (only commented-out lines in `pihole.values.yaml` and `openwebui.values.yaml` should remain):
  ```bash
  git grep -n "kubernetes.io/ingress.class" k8s/
  ```
- Confirm all active `IngressRoute` resources in the cluster use `spec.ingressClassName: traefik-external` and no longer carry the legacy annotation:
  ```bash
  kubectl get ingressroute -A -o custom-columns='NS:.metadata.namespace,NAME:.metadata.name,CLASS:.spec.ingressClassName,LEGACY:.metadata.annotations.kubernetes\.io/ingress\.class'
  ```
- After ArgoCD syncs all affected applications, confirm both warnings are gone from Traefik pod logs:
  ```bash
  kubectl logs -n traefik-system -l app.kubernetes.io/name=traefik --tail=-1 | grep -E "ingress\.class|SafeNaming"
  ```
- Confirm `traefik_config_reloads_failure_total` is `0` (or absent) on `:9100/metrics` and smoke-test representative HTTPS routes (`traefik.local.naguiar.dev`, `argocd.local.naguiar.dev`, `grafana.local.naguiar.dev`, `ha.local.naguiar.dev`, `n8n.local.naguiar.dev`, `tinfoil.local.naguiar.dev`).

## Risks & Dependencies

- **`tinfoil-hat` chart template ordering**: Must update [ingressRoute.yaml](../k8s/10_apps/03_tinfoil-switch/charts/tinfoil-hat/templates/ingressRoute.yaml) to render `spec.ingressClassName` in the same commit as removing the annotation from [values.yaml](../k8s/10_apps/03_tinfoil-switch/values.yaml), or Traefik (`providers.kubernetesCRD.ingressClass: traefik-external`) will ignore `tinfoil-hat-ingress-route`.
- **`pihole-dns` `OutOfSync` status ([11-argocd-drift-pdb-and-dex-cleanup.md](./11-argocd-drift-pdb-and-dex-cleanup.md))**: `pihole-dns` has auto-sync disabled, so the `pihole.ingress.values.yaml` update requires manually syncing `pihole-dns` in ArgoCD to take effect in-cluster.
- **Abandoned `influxdb` namespace ([14-cleanup-orphaned-resources-and-namespaces.md](./14-cleanup-orphaned-resources-and-namespaces.md))**: `influxdb/influx-ingress-route` will continue triggering the annotation warning until that namespace is deleted or its manifest is updated.
- **Metric series rename with `safeNaming: true`**: Changes `service` and `router` label values in `traefik_*` Prometheus/OTLP metrics (one-time series break); choose `safeNaming: false` if historical metric label continuity matters more.
- **ExternalDNS**: ExternalDNS does not depend on `kubernetes.io/ingress.class`. However, ExternalDNS `v0.24.0` deprecated the `external-dns.alpha.kubernetes.io/` prefix (currently kept active via `--enable-legacy-annotation-prefix` in [externaldns.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/externaldns.values.yaml) and [externaldns-secondary.values.yaml](../k8s/03_ingress-dns/03_pihole-dns/values/externaldns-secondary.values.yaml)), so this `IngressRoute` sweep is a good opportunity to also migrate `external-dns.alpha.kubernetes.io/target` -> `external-dns.kubernetes.io/target` across the same manifests and drop `--enable-legacy-annotation-prefix`.
