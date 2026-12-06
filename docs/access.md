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
  nobody will remember to revoke. Until the grants are in Terraform (§3.2),
  record every manual grant in the roster (§2).
- **Shared secrets are known, listed, and have a rotation recipe.** §5 is
  the complete list. If you add a shared secret, add a row.

## 2. Roles

Preview and prod are namespaces in **one** GKE cluster (see
[ops.md §1](ops.md#cluster-coordinates)). Any project-level GKE role such as
`roles/container.developer` spans every namespace, prod included. So the
preview/prod boundary is Kubernetes RBAC, not a GCP role.

| Role | GCP project IAM | Kubernetes | Notes |
| --- | --- | --- | --- |
| **Admin** | `roles/owner` | cluster-admin (implied by owner) | Sets up access for everyone else. Keep at least two, so losing one account doesn't lock everyone out. |
| **Developer** | **TODO: decide** | **TODO: decide** | For core developers who aren't admins. |
| **Preview operator** | `roles/container.clusterViewer` only | `RoleBinding` to the built-in `admin` ClusterRole in `trakrf-preview` only | For partner field staff who provision gateways against preview. Nothing in `trakrf-prod`, `trakrf-system`, `argocd`, `monitoring`, or cluster-scoped resources. |

Why the preview operator role has no project-level Logging or Monitoring
role: those show prod logs, which contain customer data.

What `admin` in `trakrf-preview` includes: pods, `exec`, logs, Secrets, and
the preview CNPG database (superuser via `exec`, as
`just ops psql-super preview` does). Tell preview operators two things:

- Some `just` ops recipes will fail for them, namely the ones that read
  `argocd` or other namespaces. `just ops-check` will report `trakrf-prod`
  unreachable; that is expected.
- **ArgoCD reverts hand edits** to the resources it manages. Changes go
  through git.

### Roster

**TODO:** keep the current list of who holds which role in the Terraform
grants (§3.2) once they exist. Until then, keep it in the Infrastructure
vault in 1Password, not in this public repo.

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
also given a paid Workspace seat. **TODO:** confirm Cloud Identity Free is
enabled on the customer and record the exact Admin console path.

Per person:

1. Create the user in the Admin console. **TODO: decide the username
   domain.** Users can't be created on an alias domain, and `trakrf.id` is
   currently an alias. The simple split: the login lives on the
   organization's primary domain (login only, no mail), and mail lives on a
   `<name>@trakrf.id` forward (§3.4). If `trakrf.id` is ever converted to a
   secondary domain so logins can move there, first check that existing
   `@trakrf.id` addresses and forwards still deliver. An unlicensed user has
   no mailbox, so mail to an address that is also a login may bounce.
2. Set the user's recovery and notification email to their real mailbox.
3. Make sure **no** Workspace licence was assigned.
4. Send them the username and a one-time password out of band.

### 3.2 GCP grant

**Target:** grants are `google_project_iam_member` resources (or a group
binding) in `terraform/gcp`, so granting and revoking are both PRs. Today
`terraform/gcp` binds only service accounts (cert-manager, CNPG backups);
human grants were made by hand. **TODO:** add the human grants to
Terraform, starting by importing the current policy:

```sh
gcloud projects get-iam-policy trakrf-494211
```

**Interim, by hand,** until the Terraform exists. Record it in the roster.

```sh
# Admin
gcloud projects add-iam-policy-binding trakrf-494211 \
  --member=user:<login> --role=roles/owner

# Preview operator: enough for get-credentials, nothing else
gcloud projects add-iam-policy-binding trakrf-494211 \
  --member=user:<login> --role=roles/container.clusterViewer
```

### 3.3 Kubernetes grant (preview operators only)

Admins need nothing here. Preview operators get `admin` in `trakrf-preview`:

```sh
kubectl create rolebinding <name>-preview-admin \
  --clusterrole=admin --user=<login> -n trakrf-preview
```

**TODO:** move this `RoleBinding` into git, so ArgoCD owns it and revoking
is a PR.

**Before the first preview operator gets this,** split off the preview
secrets that are currently the same value as prod's (§5.5). Otherwise
`admin` in preview can read prod credentials.

### 3.4 Mail address

The Workspace has a Gmail routing *recipient address map* that forwards
`<name>@trakrf.id` to a person's real mailbox. Add a line for the new
person. It gives them a TrakRF address for app logins and correspondence at
no seat cost.

### 3.5 First login

The new person runs, from an infra or platform checkout:

```sh
just gcp-auth     # their own Google account; see ops.md §1
just ops-check
```

`just gcp-auth` logs in as **your own** account. Nothing shared is involved.
An admin sees both namespaces reachable; a preview operator sees
`trakrf-prod` refused.

### 3.6 Other tools

| Tool | Account model | Grant | Notes |
| --- | --- | --- | --- |
| GCP / GKE | Per person (§3.1) | §3.2, §3.3 | |
| GitHub org (`trakrf`) | Per person | Org member, team by role | **TODO:** record which team gets which repos. |
| Linear | Per person | Workspace member | |
| 1Password | Per person | Vault access by role | Admins get the **Infrastructure** vault. |
| Team chat (Discord) | Per person | Server invite | |
| Cloudflare | **TODO:** per-member or shared login? | | API tokens used by `tofu` are shared (§5.2). |
| Resend | **TODO:** per-member or shared login? | | The API key is shared (§5.2). |
| Sentry | **TODO:** per-member or shared login? | | |
| ArgoCD UI | **Shared:** `admin` login | `just argocd-password` | Anyone who can read `argocd` Secrets can read it. |
| Grafana | **Shared:** `admin` login | `just grafana-password` | Anyone who can read `monitoring` Secrets can read it. |

## 4. Where the shared secrets live

- **`.env.local` in the main infra checkout, on one admin's machine.** It is
  gitignored and is not in a vault. The `*-secrets` recipes and the `tofu`
  recipes read it. Keys (names only): Cloudflare API and bootstrap tokens,
  account and zone ids, R2 state bucket; per-env CNPG role passwords;
  `MOSQUITTO_USER` / `MOSQUITTO_PASSWORD` (the shared broker login); the
  Alertmanager webhook URL; `RESEND_API_KEY`; `WIFI_PASS`;
  `NOTIFY_BLE_PASSWORD` and `MOKO_BLE_PASSWORD` (BLE tag passwords); Azure
  OIDC ids; legacy `MQTT_*` and `PG_URL_*`.
- **In-cluster only,** set by hand with `kubectl` and carved out of ArgoCD
  sync: `JWT_SECRET` and `RESEND_API_KEY` in the `trakrf-backend` Secret.
- **1Password, Infrastructure vault:** `trakrf-prod app.obfuscation_key` and
  `trakrf-prod JWT_SECRET` (see [prod-cutover.md](prod-cutover.md)).

Moving `.env.local` into a vault and syncing Secrets from it is deferred.
Until then, **a backup of `.env.local` in the Infrastructure vault is the
only recovery path** if that machine is lost. **TODO:** confirm a current
copy is there.

## 5. When someone leaves

Do §5.1 for everyone. Do §5.2 for anyone who had **admin**, or who could
read the Secret or `.env.local` key in question. A preview operator could
read everything in `trakrf-preview`, so check the "preview" column.

### 5.1 Per person: revoke the account

Revoking is enough; nothing needs rotating.

| Tool | Action |
| --- | --- |
| Google identity | **Suspend** the Cloud Identity user. This cuts GCP and everything that signs in with Google in one step. |
| GCP IAM | Remove their bindings (a PR once §3.2 is in Terraform). |
| Kubernetes | Delete their `RoleBinding` in `trakrf-preview`. |
| GitHub | Remove from the `trakrf` org. |
| Linear | Remove from the workspace. |
| 1Password | Remove the member. Then rotate what they could see (§5.2). |
| Team chat | Remove from the server. |
| Mail | Delete their line in the recipient address map. |
| Cloudflare, Resend, Sentry | Remove the member, if per-member (§3.6). |

### 5.2 Shared and rotatable: rotate, then redeploy

| Secret | Readable from preview? | How to rotate | Impact |
| --- | --- | --- | --- |
| Cloudflare API tokens (`tofu`, bootstrap) | No | Roll in the Cloudflare dashboard, update `.env.local` and the vault copy. | None at runtime; only `tofu` uses them. |
| R2 state credentials | No | `just bootstrap` outputs; update `.env.local`. **TODO:** verify. | None at runtime. |
| cert-manager DNS-01 token | No | Minted by `terraform/bootstrap`. **TODO:** document how it reaches the cluster. | Certificate renewals fail until the new token is in place. |
| CNPG role passwords | Preview's only | New value in `.env.local`, then `just db-secrets`. CNPG reconciles the role; Reloader restarts the backend. | A backend rollout per env. Prod runs one replica, so expect a brief 502 window. |
| `RESEND_API_KEY` | **Yes, today** (§5.5) | Issue a new key in Resend, set it in the `trakrf-backend` Secret by `kubectl`, revoke the old key. **TODO:** add a recipe. | Backend rollout. Mail fails while the key is wrong; the PreSync email guard catches an empty key. |
| Cloudflare origin certificate | **Yes, today** (§5.5) | Re-mint in `terraform/cloudflare` with `tofu apply -replace=tls_private_key.origin_ca` (from the main checkout), then `just origin-cert-secret`. **TODO:** verify. | None expected; Traefik picks up the new Secret. |
| Alertmanager webhook | No | New webhook URL in `.env.local`, then `just alertmanager-secrets`. | None; Alertmanager re-reads the file. |
| `JWT_SECRET` | Preview's only | New random value in the `trakrf-backend` Secret by `kubectl`; update the vault copy. | Every user is signed out. |
| ArgoCD `admin` password | No | **TODO:** document. | |
| Grafana `admin` password | No | **TODO:** document. | |
| `MOSQUITTO_FRONTEND_PASSWORD` | — | The broker's `frontend-readonly` user no longer exists. **TODO:** confirm, then delete the key from `.env.local`. | None. |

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

Compared by hash; no values recorded. Fix the first two **before** anyone
gets preview-only access.

| Secret in `trakrf-preview` | Same as prod? | Action |
| --- | --- | --- |
| `trakrf-backend` `RESEND_API_KEY` | Yes | **TODO:** issue a separate Resend key for preview. |
| `trakrf-id-origin-tls` | Yes: the origin certificate's private key, mirrored into both namespaces by `just origin-cert-secret` | **TODO:** issue a separate origin cert for preview's hostnames. |
| `trakrf-mosquitto-auth` | Yes: the shared broker login | Accepted knowingly. Preview operators need it to provision gateways. Goes away with per-device broker credentials. |
| `trakrf-backend` `SENTRY_DSN` | Yes | Low risk; a DSN is semi-public. Optionally give preview its own Sentry project. |
| `trakrf-mqtt-credentials` `MQTT_URL` | Yes | **TODO:** check whether it embeds the shared broker login; if so, same as the row above. |
| CNPG role credentials | Usernames match, passwords differ | Fine. |
