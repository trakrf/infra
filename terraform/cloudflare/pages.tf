# Cloudflare Pages project for trakrf.id website
resource "cloudflare_pages_project" "www" {
  account_id        = var.account_id
  name              = "www"
  production_branch = "main"

  build_config {
    build_command   = "pnpm build"
    destination_dir = "dist"
    root_dir        = ""
  }

  source {
    type = "github"
    config {
      owner                         = "trakrf"
      repo_name                     = "www"
      production_branch             = "main"
      pr_comments_enabled           = true
      deployments_enabled           = true
      production_deployment_enabled = true
      preview_deployment_setting    = "all"
    }
  }

  deployment_configs {
    preview {
      environment_variables = {}
    }
    production {
      environment_variables = {}
    }
  }
}

# Custom domain for the Pages project (production) — the apex. www is not a
# Pages domain; it 301s here (cloudflare_ruleset.www_redirect).
resource "cloudflare_pages_domain" "apex_custom" {
  account_id   = var.account_id
  project_name = cloudflare_pages_project.www.name
  domain       = var.domain_name
}

moved {
  from = cloudflare_pages_domain.www_custom
  to   = cloudflare_pages_domain.apex_custom
}

# Custom domain for preview subdomain
resource "cloudflare_pages_domain" "preview_custom" {
  account_id   = var.account_id
  project_name = cloudflare_pages_project.www.name
  domain       = "preview.${var.domain_name}"
}

# Output the Pages URL
output "pages_url" {
  value       = cloudflare_pages_project.www.subdomain
  description = "Cloudflare Pages URL for the www project"
}

# Cloudflare Pages project for docs.trakrf.id (Docusaurus)
#
# Production builds from `release`, not `main`: merging to docs main stages a
# change without publishing it. The docs repo force-pushes a tagged commit
# (`v*`) to `release` to publish. `main` still gets ordinary preview builds.
resource "cloudflare_pages_project" "docs" {
  account_id        = var.account_id
  name              = "docs"
  production_branch = "release"

  build_config {
    build_command   = "pnpm build"
    destination_dir = "build"
    root_dir        = ""
  }

  source {
    type = "github"
    config {
      owner                         = "trakrf"
      repo_name                     = "docs"
      production_branch             = "release"
      pr_comments_enabled           = true
      deployments_enabled           = true
      production_deployment_enabled = true
      preview_deployment_setting    = "all"
    }
  }

  # DEPLOY_ENV pins the build mode (URLs, sitemap, which OpenAPI spec is
  # fetched). Without it docusaurus.config.ts guesses from CF_PAGES_BRANCH ==
  # "main", which is wrong both ways once production builds from `release`.
  deployment_configs {
    preview {
      environment_variables = {
        DEPLOY_ENV = "preview"
      }
    }
    production {
      environment_variables = {
        DEPLOY_ENV = "production"
      }
    }
  }
}

# Custom domain for docs Pages project
resource "cloudflare_pages_domain" "docs_custom" {
  account_id   = var.account_id
  project_name = cloudflare_pages_project.docs.name
  domain       = "docs.${var.domain_name}"
}

# Custom domain for docs preview subdomain (stable alias for `preview` branch)
resource "cloudflare_pages_domain" "docs_preview_custom" {
  account_id   = var.account_id
  project_name = cloudflare_pages_project.docs.name
  domain       = "docs.preview.${var.domain_name}"
}

# Output the docs Pages URL
output "docs_pages_url" {
  value       = cloudflare_pages_project.docs.subdomain
  description = "Cloudflare Pages URL for the docs project"
}
