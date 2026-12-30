# stage.trakrf.id — release dry runs, for the team and RFID Ready.
#
# One label, so Universal SSL and the origin cert's *.trakrf.id already cover it.
# Cloudflare Access is the gate: anyone with an address on this domain or
# rfidready.net signs in with a one-time PIN sent to it. Everyone on the team has
# one here (docs/access.md §3.4), so removing a person's mail forward also closes
# stage to them once their session ends.
#
# PREREQUISITES, once per account: Zero Trust enabled in the Cloudflare dashboard,
# and the Access permissions in terraform/bootstrap applied to the token.
resource "cloudflare_zero_trust_access_identity_provider" "email_pin" {
  account_id = var.account_id
  name       = "Email one-time PIN"
  type       = "onetimepin"
}

resource "cloudflare_zero_trust_access_application" "stage" {
  account_id                = var.account_id
  name                      = "TrakRF stage"
  domain                    = "stage.${var.domain_name}"
  type                      = "self_hosted"
  session_duration          = "24h"
  allowed_idps              = [cloudflare_zero_trust_access_identity_provider.email_pin.id]
  auto_redirect_to_identity = true
}

resource "cloudflare_zero_trust_access_policy" "stage_team" {
  account_id     = var.account_id
  application_id = cloudflare_zero_trust_access_application.stage.id
  name           = "Team"
  precedence     = 1
  decision       = "allow"

  include {
    # RFID Ready counts as internal, also when stage holds a prod copy. They
    # decide who has a mailbox on rfidready.net.
    email_domain = [var.domain_name, "rfidready.net"]
  }
}

# Must stay proxied: a grey record would skip Access. The origin accepts only
# Cloudflare's addresses (cloudflare-allow in argocd/root), the same as prod.
#
# LIMIT: every Cloudflare customer shares those addresses, and the origin does not
# check the Access token. So someone with another Cloudflare account can reach the
# whole app without passing Access, and sign up for an account of their own: signup
# is open because APP_ENV is prod. Accepted only while stage has no real data.
# Before it holds a copy of prod's data, the origin must verify
# Cf-Access-Jwt-Assertion, or require Authenticated Origin Pulls with our own
# certificate. See docs/ops.md, "Don't load prod's data into stage yet".
resource "cloudflare_record" "stage" {
  zone_id = cloudflare_zone.domain.id
  name    = "stage"
  content = var.gke_traefik_lb_ip
  type    = "A"
  proxied = true
  comment = "Stage app via CF edge, behind Cloudflare Access"

  # Never public before the gate exists.
  depends_on = [cloudflare_zero_trust_access_policy.stage_team]
}
