output "zone_id" {
  value = cloudflare_zone.domain.id
}

output "nameservers" {
  value = cloudflare_zone.domain.name_servers
}

# Cloudflare Origin CA cert + private key for trakrf.id origin TLS.
# Consumed by `just origin-cert-secret` to materialize the
# trakrf-id-origin-tls Secret in the trakrf-system namespace.
output "origin_ca_cert_pem" {
  value     = cloudflare_origin_ca_certificate.trakrf_id.certificate
  sensitive = true
}

output "origin_ca_private_key_pem" {
  value     = tls_private_key.origin_ca.private_key_pem
  sensitive = true
}

# Cloudflare IPv4 / IPv6 CIDRs. Consumed by scripts/apply-root-app.sh
# to populate the cloudflare-allow IPAllowList sourceRange.
output "cloudflare_ipv4_cidrs" {
  value = data.cloudflare_ip_ranges.this.ipv4_cidr_blocks
}

output "cloudflare_ipv6_cidrs" {
  value = data.cloudflare_ip_ranges.this.ipv6_cidr_blocks
}

# CA that signs Cloudflare's client certificate for stage (stage-origin-pull.tf).
# Public. Consumed by scripts/apply-root-app.sh.
output "stage_origin_pull_ca_pem" {
  value = tls_self_signed_cert.stage_pull_ca.cert_pem
}

# Cloudflare Tunnel connector token for the edge demo box (TRA-957).
# Consumed by `just tunnel-token` → platform/deploy/edge/.env (TUNNEL_TOKEN).
output "demo_tunnel_token" {
  value     = cloudflare_zero_trust_tunnel_cloudflared.demo_edge.tunnel_token
  sensitive = true
}

# Cloudflare Tunnel connector token for the ThinkPad demo box (trakrf-demo-1).
# Consumed by `just tunnel-token-demo-1` → the box's TUNNEL_TOKEN.
output "demo_1_tunnel_token" {
  value     = cloudflare_zero_trust_tunnel_cloudflared.demo_1.tunnel_token
  sensitive = true
}

# Cloudflare Tunnel connector token for the second demo box (trakrf-demo-2).
# Consumed by `just tunnel-token-demo-2` → the box's TUNNEL_TOKEN.
output "demo_2_tunnel_token" {
  value     = cloudflare_zero_trust_tunnel_cloudflared.demo_2.tunnel_token
  sensitive = true
}
