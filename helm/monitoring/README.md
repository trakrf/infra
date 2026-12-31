# Monitoring (kube-prometheus-stack)

Helm-bootstrapped observability stack: Prometheus, Grafana, Alertmanager,
node-exporter, kube-state-metrics. Deployed to the `monitoring` namespace.

Bootstrapped via Helm rather than ArgoCD because (a) ArgoCD itself is a
consumer of these metrics — circular bootstrap — and (b) the chart's CRDs
have historically been awkward under ArgoCD ownership. ArgoCD adoption is
tracked as an M2 follow-up.

## Bootstrap

```sh
just monitoring-bootstrap
```

Idempotent — safe to re-run. Pulls the chart at the version pinned in
`justfile` and applies overrides from `values.yaml`, then applies the
out-of-chart manifests in `manifests/` (CNPG ServiceMonitor + dashboards
ConfigMap).

## Access

Grafana is exposed publicly at <https://grafana.trakrf.id> on GKE prod
(TRA-894; orange-clouded via Cloudflare). The retired EKS host was
grafana.eks.trakrf.app.
Prometheus and Alertmanager remain cluster-internal; use port-forward.

```sh
just grafana-password   # admin password (still the source of truth)
just grafana-ui         # port-forward to :3000 (local/debug)
just prometheus-ui      # port-forward to :9090
```

## Alerting

Alertmanager posts to the team's Discord `#alerts` channel through a channel
webhook. Routing lives in `values.yaml` under `alertmanager.config`:

| Alerts | Receiver | Behaviour |
|---|---|---|
| `Watchdog` | `null` | Fires constantly by design; never posted |
| `KubeNodePressure` | `discord-warning` | Chart marks it `info`; posted because prod shares its node with preview and monitoring |
| `KubeNodeEviction` | `discord-critical` | Chart marks it `info`; an eviction has already moved a pod, so it pings |
| `severity` `info` or `none` | `null` | Advisory only; still listed in the Alertmanager UI |
| `severity: critical` | `discord-critical` | `@here` ping, red, repeats hourly |
| everything else (`warning`, unlabelled) | `discord-warning` | Silent post, orange, repeats every 12h |

Both receivers post a green resolved message when the alert clears. The
message layout is `templateFiles` → `trakrf-chat.tmpl` in `values.yaml`.
`./scripts/test-alertmanager-config.sh` (run in CI) checks the config with
amtool and asserts the routing above.

Our own rules are `PrometheusRule` manifests in `manifests/`. Besides the
ArgoCD and notification rules, `container-memory-prometheusrule.yaml` posts
when a container is killed for running out of memory (`ContainerOOMKilled`,
once per kill) and when its RSS stays above 90% of its memory limit for 15
minutes (`ContainerMemoryNearLimit`; containers without a limit are skipped).
`./scripts/test-prometheus-rules.sh` (run in CI) checks every rule with
promtool and runs the unit tests in `tests/`.

`device-silent-prometheusrule.yaml` posts `DeviceSilent`, one alert for each
reader or gateway that the backend reports as silent (`device_silent`) for 5
minutes. It is `critical` in `trakrf-prod` and `warning` in every other
namespace, so only prod pings: at least once an hour, and again when another
prod device goes silent or returns. On GKE, Prometheus does not scrape
`trakrf-preview` (see `values-gke.yaml`), so a silent preview device gives no
alert: only prod devices alert today. Check
the device's power, network and broker login. A gateway that never connected
and a backend that could not subscribe give the same alert. A CS463 gives no
alert before its first heartbeat: the backend does not track it until then.
Before the first apply on prod, query
`device_silent{namespace="trakrf-prod"} == 1`: a device that stays in the
result for 5 minutes is in the post that pings. An empty result does not
prove that the readers are healthy: a CS463 whose vendor app sends no MQTT
heartbeat is not tracked, so it can never alert. Turn the heartbeat on for
the prod readers first.
The alert stays for 10 minutes after the series clears, so a backend restart
does not resolve and re-fire it. This also means a resolved message is 10
minutes late. After a restart, the backend first reports each device as not
silent: for 5 minutes for a gateway, for 90 seconds for a CS463 (the backend
defaults). The 10 minutes must cover the downtime plus that time. If the
backend is down for longer than about 5 minutes (gateway) or 8 minutes
(CS463), the alert resolves while the device can still be silent. It then
fires again. While the backend is off the broker, no device
goes silent. To stop the alert for a device that is not expected, set the
scan device inactive (`is_active`); the backend then stops tracking it.

`database-prometheusrule.yaml` watches the databases of every environment.
Only prod pings:

| Alert | Fires when |
|---|---|
| `DatabaseDown` | No Postgres instance in the namespace was ready for more than 5 of the last 10 minutes: a crash loop, a missing pod or a dead node (`critical` in prod, `warning` elsewhere) |
| `DatabaseDiskFilling` | The volume is over 75% full for 15 minutes (`warning`, every environment), or over 90% for 5 minutes (`critical`, prod only) |
| `DatabaseDiskUnreported` | Postgres is up but its volume has had no disk readings for 15 minutes (always `warning`) |

When a full disk stops Postgres, the volume's readings stop too. The disk
alerts hold for 15 minutes after that, so `DatabaseDown` posts before they
resolve. The chart's own `KubePersistentVolumeFillingUp` has no such hold: its
green post at that moment does not mean the disk is fine.

`api-errors-prometheusrule.yaml` posts `ApiErrorRateHigh` when more than 5% of
the backend's responses are 5xx, with at least 10 of them in 10 minutes. On GKE
only prod's backend is scraped. Errors on the reader and output-device routes
that talk to the device do not count, because an offline device causes them. A
backend that is down answers nothing, so it does not fire this alert.

The receivers are `slack_configs` aimed at Discord's Slack-compatible
endpoint (the webhook URL with `/slack` appended), not `discord_configs`.
The prometheus-operator in this chart rejects a `discord_configs` receiver
that reads its URL from a file, and when it rejects a config it keeps serving
the previous one without any error you would notice.

### Setup

The webhook URL never goes in the values. It lives in the
`alertmanager-discord` Secret, mounted into the pod via
`alertmanager.alertmanagerSpec.secrets` and read through `api_url_file`.

1. In Discord, open `#alerts` → Edit Channel → Integrations → Webhooks →
   New Webhook, and copy its URL.
2. Put the plain URL in `.env.local` as `ALERTMANAGER_DISCORD_WEBHOOK_URL`.
   `just alertmanager-secrets` adds the `/slack` suffix itself.
3. `just ops-check` to confirm kubectl points at the right cluster, then
   `just alertmanager-secrets` and `just monitoring-bootstrap gke`.
   Bootstrap refuses to run while the Secret is missing, because the
   Alertmanager pod cannot start without it.

### Rotating the webhook

Delete the webhook in Discord, create a new one, update `.env.local`, and run
`just alertmanager-secrets`. Alertmanager reads the file on every
notification, so no restart or bootstrap is needed; allow about a minute for
the kubelet to refresh the mounted Secret.

### Fire-testing

Send a synthetic alert through the live routing (port-forward first):

```sh
kubectl port-forward svc/kube-prometheus-stack-alertmanager -n monitoring 9093:9093
amtool alert add --alertmanager.url=http://localhost:9093 \
  alertname=ManualTest severity=warning namespace=monitoring \
  --annotation=summary="Alertmanager test, please ignore"
```

Use `severity=critical` instead to check the `@here` ping.

### Node memory

Open **Node Exporter / Nodes** in Grafana for the node as a whole, and
**Kubernetes / Compute Resources / Node (Pods)** to see which pods use it.

`kubectl top nodes` reads much higher than Grafana, and that is expected.
`kubectl top` reports working set, which includes file cache the kernel is
actively using (mostly the preview database's), as a share of allocatable
memory. Grafana and `NodeMemoryHighUtilization` use `MemAvailable`, which
counts that cache as free because the kernel can take it back. The kubelet
evicts pods based on working set, though, so an eviction can happen while
the 90% node alert is still quiet; that is what `KubeNodePressure` and
`KubeNodeEviction` are for.

## Dashboards

JSONs in `dashboards/` are bundled into a sidecar-discoverable ConfigMap
during bootstrap. To add a dashboard, drop the JSON into `dashboards/` and
re-run `just monitoring-bootstrap`.

## ServiceMonitors

App charts own their own ServiceMonitors (e.g. `helm/trakrf-backend/`, `helm/trakrf-mosquitto/`).
The Prometheus operator is configured with `*SelectorNilUsesHelmValues:
false`, so any ServiceMonitor in any namespace is discovered without
release-specific labels.
