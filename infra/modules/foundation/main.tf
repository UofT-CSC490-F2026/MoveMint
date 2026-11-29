# This stack is independent of the environments that the recovery demo destroys.
resource "aws_s3_bucket" "persistent" {
  for_each      = toset(["state", "recovery"])
  bucket_prefix = "movemint-${each.key}-"
  force_destroy = false

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_public_access_block" "persistent" {
  for_each                = aws_s3_bucket.persistent
  bucket                  = each.value.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "persistent" {
  for_each = aws_s3_bucket.persistent
  bucket   = each.value.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "persistent" {
  for_each = aws_s3_bucket.persistent
  bucket   = each.value.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_versioning" "persistent" {
  for_each = aws_s3_bucket.persistent
  bucket   = each.value.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_policy" "persistent" {
  for_each = aws_s3_bucket.persistent
  bucket   = each.value.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [each.value.arn, "${each.value.arn}/*"]
      Condition = {
        Bool = {
          "aws:SecureTransport"       = "false"
          "aws:PrincipalIsAWSService" = "false"
        }
      }
    }]
  })

  depends_on = [aws_s3_bucket_public_access_block.persistent]
}

# Retain release images independently of dev/prod so environments are reproducible.
resource "aws_ecr_repository" "pipeline" {
  name                 = "movemint-pipelines"
  image_tag_mutability = "IMMUTABLE"
  force_delete         = false

  image_scanning_configuration {
    scan_on_push = true
  }

  lifecycle {
    prevent_destroy = true
  }
}

# Dev and prod share this account, so one account-wide budget covers both. It
# lives here so the production recovery exercise never deletes it.
resource "aws_budgets_budget" "monthly" {
  count        = length(var.budget_emails) > 0 ? 1 : 0
  name         = "movemint-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = var.budget_emails
  }

  # Warns before the month ends if current spending is on track to exceed the limit.
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = var.budget_emails
  }
}

# Each environment's AWS Backup plan (modules/backup) writes its S3 recovery
# points here. Living in the foundation, they survive the environment's
# destruction; Terraform refuses to delete the vault while it holds any.
resource "aws_backup_vault" "data" {
  name          = "movemint-backups"
  force_destroy = false

  lifecycle {
    prevent_destroy = true
  }
}

# AWS Backup protects S3 only after the account opts in per region. This setting
# is one per account and region, so the foundation owns it rather than dev or prod.
# Only S3 is set here; other services' preferences are left to the account, and
# AWS adding new resource types must not cause perpetual diffs.
resource "aws_backup_region_settings" "s3" {
  resource_type_opt_in_preference = { "S3" = true }

  lifecycle {
    ignore_changes = [resource_type_opt_in_preference, resource_type_management_preference]
  }
}
