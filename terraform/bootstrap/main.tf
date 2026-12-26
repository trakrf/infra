resource "cloudflare_r2_bucket" "terraform_state" {
  account_id = var.account_id
  name       = var.bucket_name
  location   = "WNAM" # North America location
}

# Create an R2 API token for the bucket
resource "cloudflare_api_token" "terraform_state" {
  name = "${var.bucket_name}-access-token"

  policy {
    permission_groups = [
      data.cloudflare_api_token_permission_groups.all.r2["Workers R2 Storage Bucket Item Read"],
      data.cloudflare_api_token_permission_groups.all.r2["Workers R2 Storage Bucket Item Write"]
    ]
    resources = {
      "com.cloudflare.edge.r2.bucket.${var.account_id}_default_${var.bucket_name}" = "*"
    }
  }
}

# Token for infrastructure management
resource "cloudflare_api_token" "terraform_infrastructure" {
  name = "terraform-infrastructure"

  policy {
    permission_groups = [
      data.cloudflare_api_token_permission_groups.all.zone[
        "Zone Read"
      ],
      data.cloudflare_api_token_permission_groups.all.zone[
        "Zone Write"
      ],
      data.cloudflare_api_token_permission_groups.all.zone[
        "DNS Read"
      ],
      data.cloudflare_api_token_permission_groups.all.zone[
        "DNS Write"
      ],
      data.cloudflare_api_token_permission_groups.all.account["Email Routing Addresses Read"],
      data.cloudflare_api_token_permission_groups.all.account["Email Routing Addresses Write"],
      data.cloudflare_api_token_permission_groups.all.zone["Email Routing Rules Read"],
      data.cloudflare_api_token_permission_groups.all.zone["Email Routing Rules Write"],
      data.cloudflare_api_token_permission_groups.all.zone[
        "SSL and Certificates Read"
      ],
      data.cloudflare_api_token_permission_groups.all.zone[
        "SSL and Certificates Write"
      ],
      data.cloudflare_api_token_permission_groups.all.zone["Zone Settings Read"],
      data.cloudflare_api_token_permission_groups.all.zone["Zone Settings Write"],
      # WAF managed rulesets (TRA-381 Free Managed Ruleset)
      data.cloudflare_api_token_permission_groups.all.zone["Zone WAF Read"],
      data.cloudflare_api_token_permission_groups.all.zone["Zone WAF Write"],
      # Cache rulesets (TRA-381 /api bypass + /assets edge TTL)
      data.cloudflare_api_token_permission_groups.all.zone["Cache Settings Read"],
      data.cloudflare_api_token_permission_groups.all.zone["Cache Settings Write"],
      # Dynamic redirect rulesets (alt-domains.tf alt_redirect)
      data.cloudflare_api_token_permission_groups.all.zone["Dynamic URL Redirects Read"],
      data.cloudflare_api_token_permission_groups.all.zone["Dynamic URL Redirects Write"],
      # Cloudflare Pages projects (pages.tf — www, docs)
      data.cloudflare_api_token_permission_groups.all.account["Pages Read"],
      data.cloudflare_api_token_permission_groups.all.account["Pages Write"],
      # Cloudflare Tunnel (cloudflare/demo-tunnel.tf — edge demo, TRA-957)
      data.cloudflare_api_token_permission_groups.all.account["Cloudflare Tunnel Read"],
      data.cloudflare_api_token_permission_groups.all.account["Cloudflare Tunnel Write"],
      # Cloudflare Access (cloudflare/stage.tf — team-only stage)
      data.cloudflare_api_token_permission_groups.all.account["Access: Apps and Policies Read"],
      data.cloudflare_api_token_permission_groups.all.account["Access: Apps and Policies Write"],
      data.cloudflare_api_token_permission_groups.all.account["Access: Organizations, Identity Providers, and Groups Read"],
      data.cloudflare_api_token_permission_groups.all.account["Access: Organizations, Identity Providers, and Groups Write"],
    ]
    resources = {
      "com.cloudflare.api.account.${var.account_id}" = "*"
    }
  }
}

# Get available permission groups
data "cloudflare_api_token_permission_groups" "all" {}
