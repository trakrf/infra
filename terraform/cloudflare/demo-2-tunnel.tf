# app.demo-2.trakrf.id — second demo box (trakrf-demo-2) via its own Cloudflare Tunnel.
# Mirrors demo-1-tunnel.tf (ThinkPad), but a tunnel token belongs to one box, so this is a
# separate tunnel rather than a second hostname on another box's.

resource "random_id" "demo_2_tunnel_secret" {
  byte_length = 35
}

resource "cloudflare_zero_trust_tunnel_cloudflared" "demo_2" {
  account_id = var.account_id
  name       = "trakrf-demo-2"
  secret     = random_id.demo_2_tunnel_secret.b64_std
  config_src = "cloudflare"
}

# No Traefik on the box: cloudflared and backend share the `trakrf` podman
# network, so the tunnel goes straight to the backend's plain-HTTP port.
resource "cloudflare_zero_trust_tunnel_cloudflared_config" "demo_2" {
  account_id = var.account_id
  tunnel_id  = cloudflare_zero_trust_tunnel_cloudflared.demo_2.id

  config {
    ingress_rule {
      hostname = "app.demo-2.${var.domain_name}"
      service  = "http://backend:8080"
    }
    ingress_rule {
      service = "http_status:404" # required catch-all
    }
  }
}

resource "cloudflare_record" "app_demo_2" {
  zone_id = cloudflare_zone.domain.id
  name    = "app.demo-2"
  content = cloudflare_zero_trust_tunnel_cloudflared.demo_2.cname
  type    = "CNAME"
  proxied = true
  comment = "demo-2 box via CF Tunnel"
}

# Two labels deep, so Universal SSL's *.trakrf.id doesn't cover it (see acm-demo.tf).
# Its own pack: adding the host to demo_app_advanced would replace that box's pack.
resource "cloudflare_certificate_pack" "demo_2_app_advanced" {
  zone_id                = cloudflare_zone.domain.id
  type                   = "advanced"
  hosts                  = ["app.demo-2.trakrf.id"]
  validation_method      = "txt"
  validity_days          = 90
  certificate_authority  = "google"
  cloudflare_branding    = false
  wait_for_active_status = true

  lifecycle {
    create_before_destroy = true
  }
}
