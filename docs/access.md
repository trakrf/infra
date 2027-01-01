# Team access — onboarding, grants, and what to rotate when someone leaves

Who can reach what, how a new person gets access, and what to revoke or
rotate when someone leaves. [ops.md](ops.md) covers what to do once you are
in; this document covers getting in.

Lines marked **TODO** are steps nobody has verified yet. Confirm each one
the first time you do it, then replace the TODO with what actually worked.

## 1. Principles

- **One account per person wherever the tool allows it.** Revoking access is
  then one action on one account, and audit logs name a person.
- **No paid seat per person just to get an identity.** Google identities for
  GCP are free Cloud Identity users (§3.1). Mail goes through forwarding
  addresses, not mailboxes.
- **Grants live in git.** A grant you can't see in a reviewed file is a grant
  nobody will remember to revoke. Project roles are bound to Workspace groups
  in Terraform (§3.2); a person's access is their group membership. Record
  every grant that is still made by hand in the roster (§2).
- **Shared secrets are known, listed, and have a rotation recipe.** §5 is
  the complete list. If you add a shared secret, add a row.

## 2. Roles

Preview, stage and prod are namespaces in **one** GKE cluster (see
[ops.md §1](ops.md#cluster-coordinates)). Any project-level GKE role such as
`roles/container.developer` spans every namespace, prod included. So the
boundary between them is Kubernetes RBAC, not a GCP role.

| Role | GCP project IAM | Kubernetes | Notes |
| --- | --- | --- | --- |
| **Admin** | `roles/owner`, per user | cluster-admin (implied by owner) | Sets up access for everyone else. One standing admin only. **Planned, not built yet:** break-glass access when the admin is unavailable, as a time-limited grant that a second person approves and that expires on its own. |
| **Infra** (group `gcp-infra@`) | `container.admin`, `compute.viewer`, `compute.networkViewer`, `dns.admin`, `storage.objectViewer`, `logging.viewer`, `monitoring.viewer`, `iam.serviceAccountViewer` | Full, through `container.admin` | Operates the cluster. No IAM-admin role: IAM changes go through a PR. |
| **Developer** (group `gcp-dev@`) | `container.clusterViewer`, `logging.viewer`, `monitoring.viewer`, `errorreporting.viewer` | Built-in `view` in `trakrf-prod`, `trakrf-stage` and `trakrf-preview`, plus `pods/portforward` on the CNPG instance pods only | Read-only. Gets the shared `trakrf-readonly` DB login and the subscribe-only `trakrf-readonly` broker user. `view` excludes Secrets and `exec`. |

**Why developers get only `view` in preview.** Until the preview Secrets
that equal prod's are split (§5.5), anything that can read Secrets or
`exec` into pods in `trakrf-preview` can read prod credentials, so write
access in preview counts as write access in prod. There is no preview-only
write role. The same goes for stage, which holds the origin certificate and the
shared broker login too.

**The stage app is for the team and RFID Ready only.** `https://stage.trakrf.id`
is behind Cloudflare Access: anyone with an `@trakrf.id` address (§3.4) or an
`@rfidready.net` one signs in with a PIN mailed to it. No grant to make; §5.1 covers taking it away.

**Developers have read access to prod, on purpose.** `view` in
`trakrf-prod`, project-wide logs and the prod read-only DB login are
intended for now. Prod may be segmented later if a customer needs tighter
access.

**Gateway provisioning needs no GCP access.** Partner field staff who only
provision gateways are not in either group. They get the shared broker login
(`MQTT_USER` / `MQTT_PASS`, see
[gl-s10-provisioning.md](gl-s10-provisioning.md)) from its 1Password item,
and are recorded in the roster as holding it. When one of them leaves, see
§5.1 and §5.3.

Tell new developers two things:

- Some `just` ops recipes will fail for them, namely the ones that read
  Secrets, `exec` into pods, or touch `argocd` and other namespaces.
  `just ops-check` should show `trakrf-prod`, `trakrf-stage` and
  `trakrf-preview` reachable. If it reports prod or preview unreachable, their
  group access isn't working and needs fixing. Stage shows a ⚠️ until it is
  deployed; after that, treat it the same way.
- **ArgoCD reverts hand edits** to the resources it manages. Changes go
  through git.

### Roster

Group membership (§3.2) is the record for infra and developer access.
Keep the list of admins (per-user grants) and of who holds the shared broker
login in the Infrastructure vault in 1Password, not in this public repo.

## 3. Onboarding

### 3.1 Google identity (free, no mailbox)

The GCP project lives in an organization whose domain-restricted sharing
policy (`iam.allowedPolicyMemberDomains`) allows only that organization's
own Google customer. Granting a personal Gmail account **fails**, and
loosening the policy for Gmail would admit any Google account. So each
person gets a **Cloud Identity Free** user in that same customer: no Gmail,
no seat cost, and already allowed by the policy.

**Prerequisite, once:** switch off automatic Workspace licensing in the
Google Admin console (*Switch off Auto-Assign*). Otherwise every new user is
also given a paid Workspace seat. Confirmed when the current team was
added: the users are Cloud Identity Free and billing still shows one paid
seat. Check the billing page again after adding anyone.

Per person:

1. Create the user in the Admin console, **on the organization's primary
   domain.** Users can't be created on an alias domain, and `trakrf.id` is
   an alias. So the login lives on the primary domain (login only, no
   mail), and mail lives on a `<name>@trakrf.id` forward (§3.4). If
   `trakrf.id` is ever converted to a
   secondary domain so logins can move there, first check that existing
   `@trakrf.id` addresses and forwards still deliver. An unlicensed user has
   no mailbox, so mail to an address that is also a login may bounce.
2. Set the user's recovery and notification email to their real mailbox.
3. Make sure **no** Workspace licence was assigned.
4. Send them the username and a one-time password out of band.

### 3.2 GCP grant

**Infra and developers: add the person to a group.** The project roles in
§2 are bound to the `gcp-infra@` and `gcp-dev@` Workspace groups in
Terraform (the IAM file in `terraform/gcp`). Granting access is adding the
person to the right group in the Google Admin console; no IAM change is
needed. Changing what a group can do is a PR to that file.

Both groups must be members of `gke-security-groups@`, which the cluster
names as its security group (GKE Google Groups for RBAC). Without that,
the in-cluster bindings for the group don't apply. The groups themselves
are created in the Admin console, not in Terraform.

**Admins: per user, by hand.** Record it in the roster.

```sh
gcloud projects add-iam-policy-binding trakrf-494211 \
  --member=user:<login> --role=roles/owner
```

To see every grant, including any made by hand outside Terraform:

```sh
gcloud projects get-iam-policy trakrf-494211
```

### 3.3 Kubernetes grant

Admins and infra need nothing here. The developer bindings (`view` and the
CNPG port-forward) are in git, in the `dev-access` template of the
`helm/trakrf-db` chart, so ArgoCD applies them in each env namespace;
nobody runs `kubectl` for them. Don't add hand-made `RoleBinding`s for
individuals; a grant that isn't in git won't be revoked.

### 3.4 Mail address

The Workspace has a Gmail routing *recipient address map* that forwards
`<name>@trakrf.id` to a person's real mailbox. Add a line for the new
person. It gives them a TrakRF address for app logins and correspondence at
no seat cost. It also lets them into stage (§2).

### 3.5 First login

The new person runs, from an infra or platform checkout:

```sh
just gcp-auth     # their own Google account; see ops.md §1
just ops-check
```

`just gcp-auth` logs in as **your own** account. Nothing shared is involved.
Everyone, developers included, should see `trakrf-prod`, `trakrf-stage` and
`trakrf-preview` reachable. "Unreachable" means their access needs fixing, except
for stage before it is deployed.

### 3.6 Other tools

| Tool | Account model | Grant | Notes |
| --- | --- | --- | --- |
| GCP / GKE | Per person (§3.1) | §3.2, §3.3 | |
| GitHub org (`trakrf`) | Per person | Org member, team by role | **TODO:** record which team gets which repos. |
| Linear | Per person | Workspace member | |
| 1Password | Per person | Vault access by role | Admins get the **Infrastructure** vault. |
| Team chat (Discord) | Per person | Server invite | |
| Cloudflare | Per person | Account member with a scoped role, not Super Administrator; 2FA required | Personal tokens must be **user-owned** API tokens (My Profile → API Tokens), not account-owned ones, so they go with the member. Not yet tested whether a scoped member can run `just cloudflare` (that root also manages rulesets, zone settings, certificates, Pages and tunnels), so **applies still use the shared `tofu` token (§5.2)**. |
| Resend | **TODO:** per-member or shared login? | | The API key is shared (§5.2). |
| Sentry | **Shared:** one login (free plan), org `trakrf-id` | 1Password | Held by Mike and Ed. Change the password when either leaves. Projects: `trakrf-backend`, `trakrf-frontend`; prod and preview share each, told apart by the environment tag. |
| ArgoCD UI | **Shared:** `admin` login | `just argocd-password` | Anyone who can read `argocd` Secrets can read it. |
| Grafana | **Shared:** `admin` login | `just grafana-password` | Anyone who can read `monitoring` Secrets can read it. |

## 4. Where the shared secrets live

- **`.env.local` in the main infra checkout, on one admin's machine.** It is
  gitignored and is not in a vault. The `*-secrets` recipes and the `tofu`
  recipes read it. Keys (names only): Cloudflare API and bootstrap tokens,
  account and zone ids, R2 state bucket; per-env CNPG role passwords,
  including the read-only login's (`TRAKRF_READONLY_DB_PASSWORD_PREVIEW`,
  `TRAKRF_READONLY_DB_PASSWORD_STAGE`, `TRAKRF_READONLY_DB_PASSWORD_PROD`);
  `MOSQUITTO_USER` / `MOSQUITTO_PASSWORD` (the shared broker login);
  `MOSQUITTO_READONLY_PASSWORD` (the subscribe-only broker user);
  `MOSQUITTO_EXPORTER_PASSWORD` (the broker metrics exporter's login);
  `MOSQUITTO_BACKEND_PASSWORD_PREVIEW` and `MOSQUITTO_BACKEND_PASSWORD_PROD`
  (the backend's own broker logins); the
  Alertmanager webhook URL; `RESEND_API_KEY`; `WIFI_PASS`;
  `NOTIFY_BLE_PASSWORD` and `MOKO_BLE_PASSWORD` (BLE tag passwords); Azure
  OIDC ids; legacy `MQTT_*` and `PG_URL_*`.
- **In-cluster only,** set by hand with `kubectl` and carved out of ArgoCD
  sync: `JWT_SECRET`, `RESEND_API_KEY` and `SENTRY_DSN` in the `trakrf-backend`
  Secret. The backend DSN is under the `trakrf-backend` project's Client Keys
  in Sentry. Set it, then restart:
  `kubectl -n trakrf-<env> patch secret trakrf-backend --type merge -p '{"stringData":{"SENTRY_DSN":"<dsn>"}}'`
  and `kubectl -n trakrf-<env> rollout restart deploy/trakrf-backend`. The
  backend logs `Sentry initialized` at startup, or warns that it is disabled.
  The frontend DSN is public and lives in `argocd/root/values.yaml`.
- **1Password, Infrastructure vault:** `trakrf-prod app.obfuscation_key` and
  `trakrf-prod JWT_SECRET` (see [prod-cutover.md](prod-cutover.md)).
- **Shared with every developer through 1Password:** the read-only DB
  passwords and the read-only broker password.
- **Shared with infra members through 1Password:** a curated subset of
  `.env.local` (Cloudflare API token, CNPG role passwords, broker passwords,
  `RESEND_API_KEY`, the Alertmanager webhook, and non-secret ids), saved as
  their own `.env.local`. It leaves out home-network credentials, the
  Cloudflare bootstrap token, the BLE tag passwords and the R2 state keys.
  Infra can read every cluster Secret anyway, so when an infra member
  leaves, do all of §5.2 and decide the shared broker login per §5.3.
- **The 1Password item is the source of truth, not anyone's local copy.**
  `just db-secrets` and `just mosquitto-secrets` write whatever the local
  `.env.local` holds, so running one from a stale copy brings back old
  passwords. Every rotation updates the 1Password item first, and everyone
  refreshes their `.env.local` from it before running a `*-secrets`
  recipe.

Moving `.env.local` into a vault and syncing Secrets from it is deferred.
Until then, **a backup of `.env.local` in the Infrastructure vault is the
only recovery path** if that machine is lost. **TODO:** confirm a current
copy is there.

## 5. When someone leaves

Do §5.1 for everyone. Do §5.2 for anyone who had **admin** or **infra**,
or who could read the Secret or `.env.local` key in question. Every
developer holds the read-only DB and broker passwords, so rotate those when
a developer leaves.

### 5.1 Per person: revoke the account

Revoking is enough; nothing needs rotating.

| Tool | Action |
| --- | --- |
| Google identity | **Suspend** the Cloud Identity user. This cuts GCP and everything that signs in with Google in one step. |
| GCP IAM | Infra or developer: remove them from `gcp-infra@` or `gcp-dev@`. Admin: remove their per-user binding. |
| Kubernetes | Nothing; access comes from group membership. |
| GitHub | Remove from the `trakrf` org. |
| Linear | Remove from the workspace. |
| 1Password | Remove the member. Then rotate what they could see (§5.2). |
| Team chat | Remove from the server. |
| Mail | Delete their line in the recipient address map. That also stops new sign-ins to stage (for an `@rfidready.net` address, ask RFID Ready to close the mailbox; don't put the address in `stage.tf`, because this repo is public, or in the dashboard policy, because the next apply undoes it); an open session lasts up to 24 hours, or revoke it under Access in the Cloudflare Zero Trust dashboard. |
| Shared broker login | If they held it (roster), remove them from its 1Password item and decide on rotation per §5.3. |
| Cloudflare | Remove the member. Then check the account's API token list (Manage Account → Account API Tokens) for any account-owned token they created, and roll or delete it. |
| Resend | Remove the member, if per-member (§3.6). |
| Sentry | Shared login: change its password if they held it (§3.6). |

### 5.2 Shared and rotatable: rotate, then redeploy

| Secret | Readable from preview? | How to rotate | Impact |
| --- | --- | --- | --- |
| Cloudflare API tokens (`tofu`, bootstrap) | No | Roll in the Cloudflare dashboard, update `.env.local` and the vault copy. | None at runtime; only `tofu` uses them. |
| R2 state credentials | No | `just bootstrap` outputs; update `.env.local`. **TODO:** verify. | None at runtime. |
| cert-manager DNS-01 on GKE | No | Nothing to rotate: cert-manager uses Workload Identity on a GCP service account limited to the two Cloud DNS zones. | None. |
| Cloudflare cert-manager token (`trakrf.app` DNS write) | No | Still defined in `terraform/bootstrap` and live, though GKE doesn't use it. Re-mint it from the main checkout with `CLOUDFLARE_API_TOKEN=$CLOUDFLARE_BOOTSTRAP_API_TOKEN tofu -chdir=terraform/bootstrap apply -replace=cloudflare_api_token.cert_manager`. Drop this row once it's removed from `terraform/bootstrap` and revoked. | None on GKE. |
| CNPG role passwords | Preview's only | New value in `.env.local`, then `just db-secrets`. CNPG reconciles the role; Reloader restarts the backend. | A backend rollout per env. Prod runs one replica, so expect a brief 502 window. |
| `RESEND_API_KEY` | **Yes, today** (§5.5) | Issue a new key in Resend, set it in the `trakrf-backend` Secret by `kubectl`, revoke the old key. **TODO:** add a recipe. | Backend rollout. Mail fails while the key is wrong; the PreSync email guard catches an empty key. |
| Read-only DB passwords (`TRAKRF_READONLY_DB_PASSWORD_*`) | Preview's only | New values in `.env.local` and 1Password, then `just db-secrets`. | None on the backend; open read-only sessions must reconnect. |
| Read-only broker password (`MOSQUITTO_READONLY_PASSWORD`) | Yes | New value in `.env.local` and 1Password, then `just mosquitto-secrets`. Leave `MOSQUITTO_PASSWORD` unchanged, or every device drops off (§5.3). | Reloader restarts the broker and the backend; devices reconnect. |
| Backend broker passwords (`MOSQUITTO_BACKEND_PASSWORD_*`) | Preview's only | New value in `.env.local`, then `just mosquitto-secrets`. Leave `MOSQUITTO_PASSWORD` unchanged, as above. | Reloader restarts both brokers and, where the backend uses its own login, the backend; devices reconnect. |
| Cloudflare origin certificate | **Yes, today** (§5.5) | Re-mint in `terraform/cloudflare` with `tofu apply -replace=tls_private_key.origin_ca` (from the main checkout), then `just origin-cert-secret`. **TODO:** verify. | None expected; Traefik picks up the new Secret. |
| Stage's origin-pull CA and client certificate | No | From the main checkout, replace both keys, because they sit in the same `tofu` state: `tofu apply -replace=tls_private_key.stage_pull_ca -replace=tls_private_key.stage_pull_client` in `terraform/cloudflare`. Then `scripts/apply-root-app.sh gke`, so Traefik trusts the new CA. **TODO:** verify. | Stage is down between the two applies. The second one also applies any other pending root app change. |
| Alertmanager webhook | No | New webhook URL in `.env.local`, then `just alertmanager-secrets`. | None; Alertmanager re-reads the file. |
| `JWT_SECRET` | Preview's only | New random value in the `trakrf-backend` Secret by `kubectl`; update the vault copy. | Every user is signed out. |
| ArgoCD `admin` password | No | **TODO:** document. | |
| Grafana `admin` password | No | **TODO:** document. | |
| `MOSQUITTO_FRONTEND_PASSWORD` | — | Dead: the broker's `frontend-readonly` user no longer exists (see the broker ACL configmap) and no recipe reads the key. Delete it from `.env.local`. | None. |

### 5.3 Shared and expensive to rotate: protect, decide case by case

| Secret | Why it's expensive |
| --- | --- |
| Shared broker login (`MOSQUITTO_USER` / `MOSQUITTO_PASSWORD`) | Every reader and gateway in the field uses it. `just mosquitto-secrets` rotates it in seconds, and **every device drops off the broker** until each is re-provisioned. The fix is per-device broker credentials, not rotation. |
| BLE tag passwords (`NOTIFY_BLE_PASSWORD`, `MOKO_BLE_PASSWORD`) | Written into every issued tag (see [moko-beacon-provisioning.md](moko-beacon-provisioning.md)). Rotating means touching every tag. |
| Wi-Fi (`WIFI_PASS`) | Configured into every provisioned gateway (see [gl-s10-provisioning.md](gl-s10-provisioning.md)). |

### 5.4 Never rotate

| Secret | Why |
| --- | --- |
| `app.obfuscation_key` | Changing it makes every user-facing id undecodable. Protect it; never rotate it. Kept in 1Password. |

### 5.5 Preview secrets that are also prod's

Compared by hash; no values recorded. These are why developers get only
`view` in preview (§2). Fix the first two **before** anyone gets write access
in preview.

| Secret in `trakrf-preview` | Same as prod? | Action |
| --- | --- | --- |
| `trakrf-backend` `RESEND_API_KEY` | Yes | Planned: a separate Resend key for preview. |
| `trakrf-id-origin-tls` | Yes: the origin certificate's private key, mirrored into both namespaces by `just origin-cert-secret` | Planned: a separate origin cert for preview's hostnames. |
| `trakrf-mosquitto-auth` | Yes: the shared broker login | Accepted knowingly. People who provision gateways get the same login from 1Password, not from this Secret (§2). Goes away with per-device broker credentials. |
| `trakrf-backend` `SENTRY_DSN` | Yes | Low risk; a DSN is semi-public. Optionally give preview its own Sentry project. |
| CNPG role credentials | Usernames match, passwords differ | Fine. |

`trakrf-stage` also has `trakrf-id-origin-tls` and `trakrf-mosquitto-auth`, the
same as prod's. It has no `RESEND_API_KEY` or `SENTRY_DSN`, and its own
`JWT_SECRET`.
