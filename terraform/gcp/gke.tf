# GKE cluster — single on-demand primary node runs everything (DB + app + platform).
# Standard (not Autopilot) because CNPG/kube-prom/Traefik need privileged pods and
# non-GKE DaemonSets that Autopilot blocks. Zonal for $0 control plane.
resource "google_container_cluster" "main" {
  name     = "gke-${local.name_prefix}"
  location = var.zone

  # We manage the node pool as a separate resource so we can change its shape
  # without recreating the cluster. This pair of fields is the canonical way.
  remove_default_node_pool = true
  initial_node_count       = 1

  # Provider v6 defaults this to true; we destroy + rebuild during demo iteration.
  deletion_protection = false

  # Auto-allocate pod and service secondary ranges from the default VPC.
  ip_allocation_policy {}

  # Workload Identity — required for cert-manager Cloud DNS solver in TRA-461.
  workload_identity_config {
    workload_pool = "${var.project_id}.svc.id.goog"
  }

  # Google Groups for RBAC: RoleBindings can name a Workspace group only if it
  # is a member of this group (name is fixed by GKE). See iam.tf.
  authenticator_groups_config {
    security_group = "gke-security-groups@devopstoai.com"
  }

  release_channel {
    channel = "REGULAR"
  }

  # TRA-1475: GKE only starts automatic upgrades (control plane and nodes) inside
  # this window. Until TRA-544 adds a second DB instance on another node, a node
  # upgrade still takes the single-instance CNPG primaries down for a few minutes,
  # so the window is pre-dawn US Central (2-6 AM CST / 3-7 AM CDT) and Manila
  # afternoon (4-8 PM), when someone can watch the drain. Times are UTC.
  # GKE needs >= 48h of availability in any 32 days; this gives ~72h.
  maintenance_policy {
    recurring_window {
      start_time = "2026-12-16T08:00:00Z"
      end_time   = "2026-12-16T12:00:00Z"
      recurrence = "FREQ=WEEKLY;BYDAY=TU,WE,TH,FR"
    }
  }

  resource_labels = local.common_labels
}

# Primary node pool — on-demand ARM, single zone. Single pool; DB + app + platform
# co-located (same topology as the AKS demo primary). CNPG node pinning and spot
# burst are deferred (TRA-364-class work for a later phase).
resource "google_container_node_pool" "primary" {
  name     = "primary"
  cluster  = google_container_cluster.main.name
  location = var.zone

  node_count = 1

  node_config {
    machine_type = var.node_machine_type
    image_type   = "COS_CONTAINERD"
    disk_size_gb = 50

    # Required companion to cluster-level workload_identity_config — without this
    # the GKE metadata server won't run on the node and SAs can't federate tokens.
    workload_metadata_config {
      mode = "GKE_METADATA"
    }

    labels = local.common_labels
  }
}
