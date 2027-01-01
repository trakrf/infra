# Authenticated Origin Pulls for stage: Cloudflare shows Traefik a client
# certificate from a CA of our own, and Traefik refuses a connection to
# stage.trakrf.id without it. Cloudflare's addresses are shared by all its
# customers, so the address check alone let another account skip the Access
# sign-in (stage.tf). Never use Cloudflare's shared origin-pull certificate here:
# it proves "some Cloudflare customer", not us.
#
# ORDER: apply this before scripts/apply-root-app.sh gke. The other way round,
# stage is down (HTTP 520/525) until Cloudflare has the certificate. That script
# passes the CA below to Traefik.
#
# RSA, because Cloudflare's setup guide shows no other key type. The dates match
# the origin certificate's 15 years: when either one expires, stage goes down.

resource "tls_private_key" "stage_pull_ca" {
  algorithm = "RSA"
  rsa_bits  = 2048
}

resource "tls_self_signed_cert" "stage_pull_ca" {
  private_key_pem       = tls_private_key.stage_pull_ca.private_key_pem
  is_ca_certificate     = true
  validity_period_hours = 131400
  allowed_uses          = ["cert_signing"]

  subject {
    common_name  = "TrakRF stage origin pull CA"
    organization = "TrakRF"
  }
}

resource "tls_private_key" "stage_pull_client" {
  algorithm = "RSA"
  rsa_bits  = 2048
}

resource "tls_cert_request" "stage_pull_client" {
  private_key_pem = tls_private_key.stage_pull_client.private_key_pem

  subject {
    common_name  = "Cloudflare origin pull for stage.${var.domain_name}"
    organization = "TrakRF"
  }
}

resource "tls_locally_signed_cert" "stage_pull_client" {
  cert_request_pem      = tls_cert_request.stage_pull_client.cert_request_pem
  ca_private_key_pem    = tls_private_key.stage_pull_ca.private_key_pem
  ca_cert_pem           = tls_self_signed_cert.stage_pull_ca.cert_pem
  validity_period_hours = 131400
  allowed_uses          = ["digital_signature", "client_auth"]
}

resource "cloudflare_authenticated_origin_pulls_certificate" "stage" {
  zone_id     = cloudflare_zone.domain.id
  type        = "per-hostname"
  certificate = tls_locally_signed_cert.stage_pull_client.cert_pem
  private_key = tls_private_key.stage_pull_client.private_key_pem

  # A new certificate has to be in use before the old one can go.
  lifecycle {
    create_before_destroy = true
  }
}

resource "cloudflare_authenticated_origin_pulls" "stage" {
  zone_id                                = cloudflare_zone.domain.id
  hostname                               = cloudflare_record.stage.hostname
  authenticated_origin_pulls_certificate = cloudflare_authenticated_origin_pulls_certificate.stage.id
  enabled                                = true
}
