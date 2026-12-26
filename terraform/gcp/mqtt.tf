# Static regional EXTERNAL IPs for per-env Mosquitto LoadBalancers (TRA-828).
# One per env (preview, prod, stage) so DNS A records and Helm loadBalancerIP can be
# wired before the LB Service exists. Mirrors the traefik LB pattern in
# traefik_lb.tf — regional, EXTERNAL, PREMIUM tier, prevent_destroy.
# A records in dns.tf depend on these IPs being stable across cluster rebuilds.
# Preview's and prod's descriptions still say "trakrf-ingester" on purpose: description forces
# replacement (a new IP), and prevent_destroy then fails every apply.

resource "google_compute_address" "mqtt_preview" {
  name         = "mqtt-preview-${local.name_prefix}"
  region       = var.region
  address_type = "EXTERNAL"
  network_tier = "PREMIUM"

  description = "Static LB IP for trakrf-ingester preview MQTT — pinned via Service.spec.loadBalancerIP (TRA-828)"

  labels = merge(local.common_labels, { ticket = "tra-828" })

  lifecycle {
    prevent_destroy = true
  }
}

resource "google_compute_address" "mqtt_prod" {
  name         = "mqtt-prod-${local.name_prefix}"
  region       = var.region
  address_type = "EXTERNAL"
  network_tier = "PREMIUM"

  description = "Static LB IP for trakrf-ingester prod MQTT — pinned via Service.spec.loadBalancerIP (TRA-828)"

  labels = merge(local.common_labels, { ticket = "tra-828" })

  lifecycle {
    prevent_destroy = true
  }
}

resource "google_compute_address" "mqtt_stage" {
  name         = "mqtt-stage-${local.name_prefix}"
  region       = var.region
  address_type = "EXTERNAL"
  network_tier = "PREMIUM"

  description = "Static LB IP for the stage MQTT broker — pinned via Service.spec.loadBalancerIP"

  labels = merge(local.common_labels, { ticket = "tra-1543" })

  lifecycle {
    prevent_destroy = true
  }
}
