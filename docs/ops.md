# Ops runbook — preview, stage + prod

Everything you need to inspect and operate the live TrakRF environments,
starting from a machine that is not authenticated to anything. No Claude
Code required, no prior `kubectl` context required — every recipe here is
shown alongside the raw command it runs, so you can hand-type your way
through an incident if `just` is unavailable.

Scope: the **GKE** cluster, which is the live one. The AKS and EKS stacks
are stopped/deprovisioned and out of scope for this document.

## 1. Authenticate

No account yet, or need a grant? See [access.md](access.md) for onboarding,
roles, and what to rotate when someone leaves.

Zero to ready in one command:

```sh
just gcp-auth
```

It skips the login step if your credentials are already valid and ADC is
present; `FORCE=1 just gcp-auth` re-authenticates unconditionally. It
finishes by printing the kubectl context it selected.

If `just` is not available, the same three steps by hand:

```sh
gcloud auth login --no-launch-browser --update-adc
gcloud container clusters get-credentials gke-trakrf-demo-usc1 --zone us-central1-a --project trakrf-494211
kubectl config use-context gke_trakrf-494211_us-central1-a_gke-trakrf-demo-usc1
```

`--no-launch-browser` is the browserless flow: gcloud prints a long URL and
waits. Open that URL on any device that has a browser, sign in, and paste
the verification code back at the prompt. Confirmed working 2026-07-27.

`--update-adc` refreshes Application Default Credentials in the same step,
so there is no need for a separate `gcloud auth application-default login`.
ADC is what `gcloud storage` and the backup/restore recipes use.

### Fallback: browser flow

If the code exchange is ever rejected, run the login from a session that
has a browser — the xfce desktop on this host, reached via Jump Desktop:

```sh
gcloud auth login --update-adc
```

That completes the handoff locally instead of via a pasted code. Because
Claude Code and the desktop session are the same box and the same user,
credentials written from either side are immediately live for both — log in
on the desktop, then come back to the terminal and continue.

### Cluster coordinates

| Field | Value |
| --- | --- |
| Project | `trakrf-494211` |
| Zone | `us-central1-a` |
| Cluster | `gke-trakrf-demo-usc1` |
| kubectl context | `gke_trakrf-494211_us-central1-a_gke-trakrf-demo-usc1` |

These are hardcoded literals at the top of the root `justfile`, on purpose.
`gke-creds` used to derive them from terraform outputs, which puts the R2
state backend between an operator and production during an incident. Now
nothing on the incident path needs `tofu`, R2 credentials, or `.env.local`.

If the cluster is ever rebuilt, re-derive them and update those three
variables in the justfile. Note that `tofu output` reads the R2 state
backend, so it needs an initialized working directory and `.env.local`
credentials — a bare `tofu output` fails with *"Backend initialization
required"*:

```sh
just _backend-conf terraform/gcp                       # writes gitignored backend.conf
tofu -chdir=terraform/gcp init -backend-config=backend.conf
tofu -chdir=terraform/gcp output                       # project_id, zone, cluster_name
```

This is exactly the dependency the hardcoded literals exist to keep off
the incident path. Re-derive when the cluster changes, not when you are
trying to reach it.

Already authenticated but pointed at the wrong cluster? `just gke-creds`
re-points kubectl without touching credentials.

## 2. Preflight

```sh
just ops-check
```

Detect-only — it never authenticates and never mutates. Healthy output:

```
✅ gcloud authenticated as mike@devopstoai.com
✅ ADC present
✅ kubectl context gke_trakrf-494211_us-central1-a_gke-trakrf-demo-usc1
✅ namespace trakrf-preview reachable
✅ namespace trakrf-stage reachable
✅ namespace trakrf-prod reachable
```

Every ❌ line prints its own fix on the same line. The namespace checks
retry three times before failing, because of the transient connect error
documented under Troubleshooting. Exit code is 0 only if all of
them pass, apart from stage: until stage is deployed its line is a ⚠️ and doesn't
count as a failure.

## 3. Triage: something is broken

Work down this list. Each step names the recipe and what a bad answer looks
like. `<env>` is `preview`, `stage` or `prod`.

1. **`just pods <env>`** — is anything not `Running` or `Completed`?
   `CrashLoopBackOff`, `ImagePullBackOff`, `Pending`, or a restart count
   climbing between two runs is your lead.
2. **If a pod is not `Running`, don't go straight to `just logs`.**
   `kubectl logs -f` (what `just logs` runs) streams the *current*
   container — for `CrashLoopBackOff` that container is empty because the
   crash already happened, and for `Pending` / `ImagePullBackOff` there is
   no container yet to stream from. Reach for these instead:

   ```sh
   kubectl -n trakrf-<env> describe pod <pod>
   kubectl -n trakrf-<env> logs <pod> --previous
   kubectl -n trakrf-<env> get events --sort-by=.lastTimestamp | tail -20
   ```

   - `describe pod` — for `Pending` / `ImagePullBackOff`; the cause is in
     the `Events` section at the bottom, not the top of the output.
   - `logs --previous` — for `CrashLoopBackOff`; the crash you care about
     is in the container that already died, not the one that just
     restarted.
   - `get events` — for cluster-level causes (eviction, node pressure,
     OOM-killed) that never show up in the pod's own logs at all.
3. **`just logs <env>`** — errors in the last 10 minutes? This follows, so
   Ctrl-C when you have seen enough. `just logs <env> '1h'` widens the
   window.
4. **`just db-status <env>`** — the CNPG cluster should read
   `Cluster in healthy state` with its instance pods `Running`. Anything
   else (`Failover in progress`, `Setting up primary`, 0 ready) means the
   database is the problem, not the app.
5. **`just argo-status`** — is the env's app `Synced` / `Healthy`? A
   `Degraded` or long-`OutOfSync` app means the desired state never landed.
   The `argocd` application itself showing `OutOfSync` is cosmetic and
   expected — it is self-managed after a helm bootstrap and never
   reconciles. `Healthy` is what matters there.
6. **`just mqtt-logs <env>`** — only if the symptom is ingestion-related
   (missing scans, silent readers).

## 4. Environments

| Env | Namespace | CNPG cluster | ArgoCD apps |
| --- | --- | --- | --- |
| `preview` | `trakrf-preview` | `trakrf-db-preview` | `trakrf-backend-preview`, `trakrf-db-preview`, `trakrf-mosquitto-preview` |
| `stage` | `trakrf-stage` | `trakrf-db-stage` | `trakrf-backend-stage`, `trakrf-db-stage`, `trakrf-mosquitto-stage` |
| `prod` | `trakrf-prod` | `trakrf-db-prod` | `trakrf-backend-prod`, `trakrf-db-prod`, `trakrf-mosquitto-prod` |

The `ENV` argument is required on every per-env recipe and is validated
against exactly these three names — a typo fails loudly instead of resolving
to a namespace that does not exist.

**Stage** is for release dry runs. It runs prod's settings on the spot node,
which Google can reclaim at any time, so a short outage there is normal. Its
database is disposable. `https://stage.trakrf.id` is behind Cloudflare Access:
sign in with your `@trakrf.id` or `@rfidready.net` address and the PIN mailed to
it. It has no email or SMS keys, but it does call any webhooks its database
lists. Don't run load tests on it.

**Before you load prod's data into stage,** check that nobody can get around the
Access sign-in. Stage must refuse a connection without our own client certificate
(`terraform/cloudflare/stage-origin-pull.tf`):

```sh
curl -sk --resolve "stage.trakrf.id:443:$(kubectl -n traefik get svc traefik -o jsonpath='{.status.loadBalancer.ingress[0].ip}')" https://stage.trakrf.id/; echo "exit $?"
```

A `certificate required` or handshake error (exit 56 or 35) is right. If you get any
page, even `Forbidden`, don't load the data.

Also check that the break-glass address is current. These two must match; if they
don't, run `scripts/apply-root-app.sh gke`, which applies every environment:

```sh
dig +short opsumo-austin.asuscomm.com A | tail -1
kubectl -n trakrf-stage get middleware breakglass-allow -o jsonpath='{.spec.ipAllowList.sourceRange[0]}{"\n"}'
```

Then clean the copy before the backend starts on it.

RFID Ready counts as internal, so `@rfidready.net` addresses keep their access when
stage holds a prod copy. That copy keeps real names, and the original emails and
phone numbers can still be read from it. RFID Ready decides who has a mailbox on
the domain, so ask them to close it when someone leaves.

**First deploy: two Secrets are made by hand,** besides the ones from
`just db-secrets`. Prod's values must not be used for either.

1. **Before** `scripts/apply-root-app.sh gke`, and after `just db-secrets`, which
   creates the namespace: the database's ID key. It is read once, when the database
   is created. Without the Secret the database never starts; with the wrong contents
   the first migration fails.

   ```sh
   kubectl -n trakrf-stage create secret generic trakrf-db-init \
     --from-literal=init.sql="ALTER DATABASE trakrf SET app.obfuscation_key = '$(openssl rand -hex 32)';"
   ```

2. **After** it, once ArgoCD has created the `trakrf-backend` Secret: the login
   signing key. The backend refuses to start until this is set.

   ```sh
   kubectl -n trakrf-stage patch secret trakrf-backend --type merge \
     -p "{\"stringData\":{\"JWT_SECRET\":\"$(openssl rand -hex 32)\"}}"
   kubectl -n trakrf-stage rollout restart deploy/trakrf-backend
   ```

It runs whatever the `:stage` image tag points at. To move the tag, with a login
that can push to the registry:

```sh
docker buildx imagetools create --tag ghcr.io/trakrf/backend:stage ghcr.io/trakrf/backend:v1.6.0
```

**Guard rule.** Unguarded recipes (`pods`, `logs`, `rollout`, `db-status`,
`psql`, `psql-ro`, `mqtt-logs`, `mqtt-sub`, `argo-status`) run against every
environment with no confirmation prompt. That is not the same as
read-only — `psql` in particular opens a session that owns the schema and
can write; see the note in §5. Mutating recipes (`backend-restart`,
`set-log-level`, `psql-super`)
prompt before touching prod: they print what they are about to do and
require you to type `prod`. `argo-sync` prompts for every app **except**
`*-preview` and `*-stage` ones — that includes `*-prod` apps, but also the cluster-scoped
apps (`traefik`, `traefik-config`, `cert-manager`, `cert-manager-config`,
`argocd`, `argocd-image-updater`, `reflector`, `reloader`), because those
carry production traffic for every environment even though their names
don't end in `-prod`. All of these **fail closed** without a tty, so
nothing scripted or piped can fall through the prompt. Set `YES=1` to skip
the prompt deliberately:

```sh
YES=1 just backend-restart prod
```

**Quote your arguments.** `TOPIC` and `SINCE` values are interpolated
straight into the recipe body. A topic containing a single quote, or a
duration pasted with unexpected characters, can behave surprisingly. Wrap
arguments in single quotes — the examples below do this consistently, and
you need it anyway for MQTT topics, where `#` and `$SYS` are shell
metacharacters.

## 5. Database

### psql

Interactive with no `QUERY`, a one-shot `psql -c` with one:

```sh
just psql preview
just psql prod "SELECT version, dirty FROM trakrf.schema_migrations;"
```

Raw equivalent:

```sh
kubectl -n trakrf-prod exec -it "$(kubectl -n trakrf-prod get pod -l cnpg.io/instanceRole=primary -o jsonpath='{.items[0].metadata.name}')" -c postgres -- env PGOPTIONS='-c role=trakrf-migrate' psql -U postgres -d trakrf
```

The primary is resolved by the `cnpg.io/instanceRole=primary` label rather
than a fixed pod name, so it follows a failover automatically — you always
land on whichever instance is currently primary. The database name is
`trakrf` in every namespace (the namespace is what separates the
environments, not the database name).

**The session runs as `trakrf-migrate`, not as a superuser.** Connection auth
is still in-pod peer auth as `postgres` over the unix socket — that is the
only credential available without threading a password in — but `PGOPTIONS`
applies the equivalent of `SET ROLE "trakrf-migrate"` at connect time, so
anything you CREATE is owned by the same role migrations run as.

This matters because a `postgres`-owned object in the `trakrf` schema is
permanently un-replaceable by a later migration: `CREATE OR REPLACE`, `DROP`
and `ALTER … OWNER TO` all require ownership. The migration aborts partway,
golang-migrate leaves the ledger dirty, and because the migrate Job is an
ArgoCD PreSync hook the Deployment is never updated — the old pod keeps
serving while ArgoCD reports Healthy and CI stays green. That is exactly how
preview wedged in TRA-1104.

It is a guardrail, not a security boundary: `session_user` is still the
`postgres` superuser, so `SET ROLE postgres` escapes it deliberately. Plain
`RESET ROLE` does **not** — the role arrives in the connection's startup
packet, so it becomes the session default that `RESET` returns to. What
changed is the default, so drift is no longer created by accident.

When the output is going to be piped or read by a script, note that the
`→ namespace/pod` banner is written to **stderr**, so stdout carries only
psql's output. A one-shot query runs with `ON_ERROR_STOP=1`, so a failing
statement exits non-zero.

`QUERY` may span multiple lines and contain quotes, `$` and backticks — it is
passed through as a single argument. That is what makes a real audit runnable
without a hand-rolled `kubectl exec`, for example the ownership sweep from
platform's `findOwnershipDrift` (`backend/internal/cmd/migrate/ownership.go`):

```sh
just psql preview "$(cat drift.sql)"
```

Run that one as `psql`, **not** `psql-super`: it filters on
`pg_has_role(CURRENT_USER, ...)`, and a superuser is implicitly a member of
every role, so it would report a false clean.

> **`just psql prod` is not read-only.** `trakrf-migrate` owns the schema:
> it can still insert, update, and drop. It runs unguarded, with no
> `confirm_prod` prompt, because it opens a shell rather than performing one
> describable operation `confirm_prod` could gate. The lack of a prompt
> reflects that, not that the recipe is safe. Treat every statement you type
> inside it as if it were already committed against production.

### psql-super — superuser, deliberate opt-in

```sh
just psql-super preview
YES=1 just psql-super prod 'ALTER FUNCTION f() OWNER TO "trakrf-migrate"'
```

Identical to `psql` but with no `SET ROLE` — a raw `postgres` superuser
session. Reach for it only for what genuinely needs superuser: repairing
ownership drift, and role or extension management. Anything you CREATE here
is owned by `postgres` and becomes the next wedge.

Unlike `psql`, this one **prompts before prod** (`confirm_prod`) and fails
closed without a tty, so nothing scripted falls through it — set `YES=1` to
proceed deliberately. It also prints a warning banner on stderr in both
environments.

### psql-ro — read-only, for gcp-dev

```sh
just psql-ro preview
just psql-ro prod "SELECT count(*) FROM trakrf.organizations;"
```

Logs in as `trakrf-readonly` with `TRAKRF_READONLY_DB_PASSWORD_<ENV>`. It
needs no `exec`: it port-forwards to the CNPG primary on a free local port,
connects with your local `psql`, and closes the forward on exit. The role
can only `SELECT`, and its sessions default to read-only, so writes fail.

The role bypasses row-level security, so per-org tables (assets,
locations, tags, scans and the rest) show every org's rows. Filter on
`org_id` yourself when you want one org.

Credential columns are hidden by name: any column containing `password`,
`secret`, `token` or `hash` (today that's `users.password_hash`,
`api_keys.secret_hash`, `webhooks.secret` and the reset, invite and
refresh tokens, plus the harmless `token_type` and
`must_change_password`). On a table with such a column, `SELECT *` fails
with `permission denied`. Name the columns you want instead:

```sql
SELECT id, email, last_login_at FROM trakrf.users;
```

### Cluster health

```sh
just db-status prod
```

Raw equivalent:

```sh
kubectl -n trakrf-prod get cluster trakrf-db-prod
kubectl -n trakrf-prod get pods -l cnpg.io/cluster=trakrf-db-prod -o wide
```

Sample healthy output:

```
NAME             AGE   INSTANCES   READY   STATUS                     PRIMARY
trakrf-db-prod   61d   1           1       Cluster in healthy state   trakrf-db-prod-1
```

Backups, PITR, and restore procedures are in [backups.md](backups.md).

## 6. Backend

### Pods

```sh
just pods prod
```

Raw equivalent:

```sh
kubectl -n trakrf-prod get pods -o wide
```

This shows the whole namespace — backend, the CNPG instance, the mosquitto
broker, and completed `pg-dump` CronJob pods.

### Logs

```sh
just logs prod
just logs prod '1h'
```

Raw equivalent:

```sh
kubectl -n trakrf-prod logs -l app.kubernetes.io/name=trakrf-backend --since='10m' --tail=200 -f
```

`SINCE` defaults to `10m`. The `-f` means it follows — Ctrl-C to stop.

### Rollout status

```sh
just rollout prod
```

Raw equivalent:

```sh
kubectl -n trakrf-prod rollout status deploy/trakrf-backend --timeout=30s
kubectl -n trakrf-prod get deploy trakrf-backend -o custom-columns=NAME:.metadata.name,READY:.status.readyReplicas,IMAGE:'.spec.template.spec.containers[0].image'
```

The `IMAGE` column is the fastest way to confirm which build is actually
serving traffic.

### Restart the backend

```sh
just backend-restart preview
YES=1 just backend-restart prod
```

Raw equivalent:

```sh
kubectl -n trakrf-prod rollout restart deploy/trakrf-backend
kubectl -n trakrf-prod rollout status deploy/trakrf-backend --timeout=120s
```

### Set the log level

```sh
just set-log-level preview debug
```

Raw equivalent:

```sh
kubectl -n trakrf-preview set env deploy/trakrf-backend LOG_LEVEL=debug
kubectl -n trakrf-preview rollout status deploy/trakrf-backend --timeout=120s
```

`LEVEL` must be one of `debug`, `info`, `warn`, `error`; anything else is
rejected before it touches the cluster. `LOG_LEVEL` is the exact variable
name the Go backend logger reads — do not invent a different one.

> **⚠️ EPHEMERAL.** ArgoCD reverts this on the next sync. Normally
> `LOG_LEVEL` reaches the pod through a ConfigMap that the `trakrf-backend`
> chart renders from `config.runtimeLogLevel` and consumes via `envFrom`.
> `set env` instead writes a literal env var into the ArgoCD-managed
> Deployment spec, so the override survives only until
> `trakrf-backend-<env>` next reconciles. Use it for a debugging window,
> not for a decision.
>
> The durable path is the per-env `inlineValues` in `argocd/root/templates/`
> followed by `./scripts/apply-root-app.sh gke`. Note that
> `apply-root-app.sh` is cluster-wide — one run re-renders every per-env
> child app, so whatever is in git for the *other* environment gets applied
> too.

### Exit codes on the three rollout recipes

`rollout`, `backend-restart`, and `set-log-level` all end their
`kubectl rollout status` call with `|| true`, so the recipe continues to its
trailing summary (or the EPHEMERAL warning) even when the rollout stalls.
**Consequence: `just` exits 0 even if the rollout never completed.** For
these three, read the streamed output — `deployment "trakrf-backend"
successfully rolled out` is the thing to look for. Do not trust the exit
code. Confirm with `just pods <env>` if the output was ambiguous.

### Verify the schema-drift check is actually live

```sh
just verify-drift-check preview
```

Breaks `/health` on purpose, confirms it reacts, and puts it back.

**Why this needs a recipe rather than a glance at the payload.** A drift check
that *cannot run* returns the same `200` as a healthy one. That is not
hypothetical: the app role lost `SELECT` on `trakrf.schema_migrations`, the
backend could not read the ledger, and `/health` answered `ok` for a month
while the check did nothing at all. Reading a green payload cannot tell the
two apart — only staging drift can.

Re-run it after a fresh cluster build, after a `helm/trakrf-db` change that
touches grants, and after a CNPG rebuild or restore. Each of those can revoke
that read again and put the check straight back to sleep.

It lowers the ledger version by one, then asserts:

| endpoint | expected while behind | why it matters |
|---|---|---|
| `/health` | **503**, `status: schema_behind` | the check is running |
| `/healthz` | **200** | liveness: the pod must not be restarted |
| `/readyz` | **200** | readiness: nor pulled from the load balancer |

**The last two are the real assertion.** A behind schema is repaired *by* a
migration, and an evicted pod cannot serve while that migration runs — so a
regression there converts a schema lag into an outage. Nothing else in the
repo exercises it.

Automated sync on `trakrf-backend-<env>` is suspended for the duration and
restored afterwards. That is not caution for its own sake: if the migrate Job
ran while the ledger reads `v-1`, golang-migrate would re-apply migration `v`.
Postgres wraps migrations in a transaction so it rolls back rather than
damaging the schema, but it sets `dirty = true` and fails the deploy.

The ledger version and the sync policy are both restored on every exit path,
including `ctrl-c`, and the restore verifies itself and retries. If it still
cannot finish it prints the two commands to run by hand — **do not ignore
that message**, an environment left with automated sync switched off is worse
than the check never having run. Confirm with:

```sh
kubectl -n argocd get application trakrf-backend-preview \
  -o jsonpath='{.spec.syncPolicy.automated}'
just psql preview "SELECT version, dirty FROM trakrf.schema_migrations"
```

Prod is gated behind the usual typed confirmation. The preflight refuses to
touch anything unless `/health` is already `200` and the ledger reads a
number, so a run against an already-broken environment stops before mutating
it.

## 7. ArgoCD

### Status of every application

```sh
just argo-status
```

Raw equivalent:

```sh
kubectl get applications -n argocd -o custom-columns=NAME:.metadata.name,SYNC:.status.sync.status,HEALTH:.status.health.status,REVISION:'.status.sync.revision'
```

The `REVISION` column shows the git SHA (or chart version) each app last
synced — useful for answering "did my merge actually land?".

### Request a sync

```sh
just argo-sync trakrf-backend-preview
just argo-sync trakrf-backend-prod      # prompts
```

Raw equivalent:

```sh
kubectl -n argocd patch application trakrf-backend-preview --type merge -p '{"operation":{"initiatedBy":{"username":"just-argo-sync"},"sync":{"revision":"HEAD"}}}'
```

The `argocd` CLI is not installed on this box. Patching the Application's
`operation` field is exactly what the CLI does under the hood. The recipe
verifies the Application exists before patching, and prompts for every app
except `*-preview` and `*-stage` ones — that includes `*-prod` apps and the
cluster-scoped apps (`traefik`, `cert-manager`, `argocd`, ...), which serve
production traffic for every environment despite not being named `*-prod`.
Watch the result with `just argo-status`.

Note: edits under `argocd/root/templates/*` do **not** auto-sync — a sync
request will not pick them up. Those require `./scripts/apply-root-app.sh gke`.

## 8. Broker

### Broker logs

```sh
just mqtt-logs prod
```

Raw equivalent:

```sh
kubectl -n trakrf-prod logs -l app.kubernetes.io/name=trakrf-mosquitto -c mosquitto --tail=100 -f
```

The `-c mosquitto` is required — the broker pod also runs an exporter
sidecar. Follows; Ctrl-C to stop.

### Subscribe to a topic

```sh
just mqtt-sub preview
just mqtt-sub prod 'trakrf.id/+/tag_scan'
```

`TOPIC` defaults to `#`. This connects to the public TLS listener,
`mqtt.<env>.gke.trakrf.id:8883`, as the subscribe-only `trakrf-readonly`
user, so it needs no cluster access and works for `gcp-dev`. The password
comes from `MOSQUITTO_READONLY_PASSWORD`. `mosquitto_sub` runs in a
throwaway `eclipse-mosquitto` container, so docker is the only
prerequisite. `-v` prints `topic payload` so you see the routing as well as
the traffic.

Raw equivalent:

```sh
docker run --rm -it eclipse-mosquitto:2.0.21 mosquitto_sub -h mqtt.prod.gke.trakrf.id -p 8883 --capath /etc/ssl/certs -u trakrf-readonly -P '<password>' -t '#' -v
```

Always single-quote the topic: `#` starts a comment and `$SYS` expands as a
variable in an unquoted shell word.

> **Password visibility.** `mosquitto_sub` accepts the password only as
> `-P`. The recipe passes it into the container as an environment variable,
> which keeps it out of the host's `ps aux`, but it is still on the
> container's command line while the recipe runs. That is fine on a
> single-user machine. Know about it before you run this on a shared one.

### Org logins

Stage's broker takes one login per organization from the database, limited to
that organization's topics (`mqttOrgLogins` in `argocd/root/values.yaml`). The
`org-logins` sidecar copies them into the broker's files every 15 seconds and
reloads the broker when something changed. A reload disconnects only the devices
whose login was deleted or got a new password.

- **Database down:** the broker keeps using the last copy. If its pod is replaced
  meanwhile, only the service logins work until the database is back.
- **A login doesn't work:** check that the sidecar reads the database and refuses
  no rules: `kubectl -n trakrf-stage logs deployment/trakrf-mosquitto -c org-logins`

To turn this on for another environment, first run `just mqtt-db-login <env>`.
Without its Secret the broker pod can't start.

## 9. Existing recipes worth knowing

Not duplicated here — run `just --list` for the full set:

- `just argocd-ui` / `just argocd-password` — port-forward the ArgoCD UI to
  `:8080` and fetch the admin password.
- `just grafana-ui` / `just grafana-password` — Grafana on `:3000`.
- `just prometheus-ui` — Prometheus on `:9090`. Note that the
  `trakrf-preview` and `trakrf-stage` namespaces are deliberately excluded from
  scraping, so their series are empty by design; prod is scraped.
- `just db-restore-test <env>` — restore proof from the latest logical dump.
  `<env>` is required. Against prod it creates and drops a scratch database
  on the live primary, so it prompts for confirmation. See [backups.md](backups.md).
- `just db-restore-pitr-test <env> [target-time]` — PITR proof via a scratch
  cluster recovered from the object store. Does not touch the live cluster.
- `just smoke-gke` — scripted post-deploy smoke checks.

## 10. Troubleshooting

### `dial tcp 146.148.95.135:443: connect: network is unreachable`

Intermittent — hit on roughly half of attempts on 2026-07-27, and it clears
on retry within seconds with no credential change. `146.148.95.135` is the
GKE control-plane endpoint.

**Retry two or three times before treating this as an auth problem.**
Mid-incident it reads like a credential failure and will send you down the
wrong path — re-authenticating does not fix it and wastes minutes. Root
cause is undiagnosed. `just ops-check` already retries three times per
namespace for this reason.

The converse also holds: when `ops-check` reports a namespace unreachable,
it points here, but **check its first two lines first**. Expired or missing
credentials produce the same unreachable-namespace result, and then the fix
is `just gcp-auth`, not a retry:

```
❌ gcloud not authenticated  → run: just gcp-auth
❌ ADC missing               → run: just gcp-auth
✅ kubectl context gke_trakrf-494211_us-central1-a_gke-trakrf-demo-usc1
❌ namespace trakrf-preview unreachable after 3 tries → see docs/ops.md (Troubleshooting)
⚠️  namespace trakrf-stage unreachable: expected until stage is deployed
❌ namespace trakrf-prod unreachable after 3 tries → see docs/ops.md (Troubleshooting)
```

Two ❌ auth lines above the unreachable namespaces means this is an auth
failure wearing a network error's clothes. Unreachable namespaces with the
first two lines green is the real transient.

### ``Recipe `psql` got 0 arguments but takes at least 1``

`ENV` is required by design on every per-env recipe — there is no default
that could silently mean prod. Name the environment explicitly:
`just psql preview`.

Similarly, `ERROR: ENV must be 'preview', 'stage' or 'prod', got '...'` means you
passed something that is not one of the three environments (a namespace name,
for instance — pass `prod`, not `trakrf-prod`).

### `error: You must be logged in to the server (Unauthorized)`

Credentials expired. Run `just gcp-auth`. If it reports it is already
authenticated but you still get 401s, force a fresh login:
`FORCE=1 just gcp-auth`.

### Wrong kubectl context

This box also carries AKS and EKS contexts from the other cloud stacks, and
`kubectl config use-context` is sticky across sessions. `just ops-check`
catches it; `just gke-creds` fixes it without re-authenticating.

```sh
kubectl config current-context
```

### `no CNPG primary found in trakrf-<env>`

kubectl reached the cluster, but no pod in the namespace carries
`cnpg.io/instanceRole=primary`. Either the cluster is mid-failover or you
are in the wrong context. Check with `just db-status <env>` first.

### `kubectl failed looking up the CNPG primary in trakrf-<env>`

kubectl could not reach the cluster at all, and its own error is printed
below this line. The usual cause is an expired gcloud login
(`Reauthentication failed ... Please run: gcloud auth login`): run
`just gcp-auth`. For anything else, start with `just ops-check`.

### `ERROR: no ArgoCD Application named '...'`

`argo-sync` validates the name before patching. Get the exact spelling from
`just argo-status` — apps are suffixed `-preview` / `-stage` / `-prod`.

### Recipes that need `.env.local`

Most ops recipes in this document need nothing but gcloud and kubectl.
`psql-ro` and `mqtt-sub` also read the read-only passwords, which devs get
through platform's `.env.local`. And `tofu`-backed recipes (`just gcp`, `just cloudflare`) and the
`*-secrets` recipes read `.env.local`, which lives only in the main
checkout. From a git worktree, run `just worktree-bootstrap` to symlink it,
or run those from the main checkout.

## See also

- [access.md](access.md) — team access: onboarding, roles, leaver runbook.
- [backups.md](backups.md) — logical dumps, WAL archiving, PITR, restores.
- [db-migration.md](db-migration.md) — schema migration procedure.
- [prod-cutover.md](prod-cutover.md) — the production cutover record.

---

Ticket: TRA-1037.
