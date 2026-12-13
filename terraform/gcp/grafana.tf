# GCP service account Grafana federates into via GKE Workload Identity, so the
# Google Cloud Logging data source can read pod logs (e.g. the MQTT broker's
# connect lines) without a key file. Read-only: roles/logging.viewer, which
# excludes Data Access audit logs (those need privateLogViewer).
resource "google_service_account" "grafana" {
  account_id   = "grafana-${var.environment}"
  display_name = "Grafana Cloud Logging reader (${local.name_prefix})"
  description  = "Used by Grafana via Workload Identity for the Google Cloud Logging data source"
}

resource "google_project_iam_member" "grafana_logging_viewer" {
  project = var.project_id
  role    = "roles/logging.viewer"
  member  = "serviceAccount:${google_service_account.grafana.email}"
}

# Subject must match the kube-prometheus-stack Grafana SA; the matching
# iam.gke.io/gcp-service-account annotation is in helm/monitoring/values-gke.yaml.
resource "google_service_account_iam_member" "grafana_wi" {
  service_account_id = google_service_account.grafana.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "serviceAccount:${var.project_id}.svc.id.goog[monitoring/kube-prometheus-stack-grafana]"
}
