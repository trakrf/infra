# Human access, by Google Workspace group, project-level only. The groups (and
# gke-security-groups@, which must contain both for GKE Google Groups for RBAC;
# see gke.tf) are created in the Workspace admin console, not here: they are
# directory objects, and the provider would need Cloud Identity API scopes.
#
# No IAM-admin roles on either group: IAM changes go through a PR to this file.
# gcp-dev's in-cluster access is Kubernetes RBAC (view + DB port-forward in the
# env namespaces), in helm/trakrf-db/templates/dev-access.yaml.
locals {
  group_roles = {
    "gcp-infra@devopstoai.com" = [
      "roles/container.admin",
      "roles/compute.viewer",
      "roles/compute.networkViewer",
      "roles/dns.admin",
      "roles/storage.objectViewer",
      "roles/logging.viewer",
      "roles/monitoring.viewer",
      "roles/iam.serviceAccountViewer",
    ]
    # Read-only everywhere. clusterViewer is just enough for get-credentials.
    # No storage roles: the CNPG backup bucket holds full prod data.
    "gcp-dev@devopstoai.com" = [
      "roles/container.clusterViewer",
      "roles/logging.viewer",
      "roles/monitoring.viewer",
      "roles/errorreporting.viewer",
    ]
  }
}

resource "google_project_iam_member" "group" {
  for_each = merge([
    for group, roles in local.group_roles : {
      for role in roles : "${group} ${role}" => { group = group, role = role }
    }
  ]...)

  project = var.project_id
  role    = each.value.role
  member  = "group:${each.value.group}"
}
