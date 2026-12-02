# app.demo-1.trakrf.id — ThinkPad demo box (trakrf-demo-1) via its own Cloudflare Tunnel.
# Mirrors demo-tunnel.tf (HP box), but a tunnel token belongs to one box, so this is a
# separate tunnel rather than a second hostname on the HP's.

resource "random_id" "demo_1_tunnel_secret" {
  byte_length = 35
}

resource "cloudflare_zero_trust_tunnel_cloudflared" "demo_1" {
  account_id = var.account_id
  name       = "trakrf-demo-1"
  secret     = random_id.demo_1_tunnel_secret.b64_std
  config_src = "cloudflare"
}

# No Traefik on the ThinkPad: cloudflared and backend share the `trakrf` podman
# network, so the tunnel goes straight to the backend's plain-HTTP port.
resource "cloudflare_zero_trust_tunnel_cloudflared_config" "demo_1" {
  account_id = var.account_id
  tunnel_id  = cloudflare_zero_trust_tunnel_cloudflared.demo_1.id

  config {
    ingress_rule {
      hostname = "app.demo-1.${var.domain_name}"
      service  = "http://backend:8080"
    }
    ingress_rule {
      service = "http_status:404" # required catch-all
    }
  }
}

resource "cloudflare_record" "app_demo_1" {
  zone_id = cloudflare_zone.domain.id
  name    = "app.demo-1"
  content = cloudflare_zero_trust_tunnel_cloudflared.demo_1.cname
  type    = "CNAME"
  proxied = true
  comment = "ThinkPad demo box via CF Tunnel"
}

# Two labels deep, so Universal SSL's *.trakrf.id doesn't cover it (see acm-demo.tf).
# Its own pack: adding the host to demo_app_advanced would replace the HP's pack.
resource "cloudflare_certificate_pack" "demo_1_app_advanced" {
  zone_id                = cloudflare_zone.domain.id
  type                   = "advanced"
  hosts                  = ["app.demo-1.trakrf.id"]
  validation_method      = "txt"
  validity_days          = 90
  certificate_authority  = "google"
  cloudflare_branding    = false
  wait_for_active_status = true

  lifecycle {
    create_before_destroy = true
  }
}
