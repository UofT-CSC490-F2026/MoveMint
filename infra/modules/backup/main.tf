# Daily AWS Backup snapshots of the environment's buckets. Recovery points land in
# the foundation's vault, so destroying this environment (or its buckets) leaves
# them restorable. Restores run through AWS Backup; see DEPLOYMENT.md.
locals {
  name = "movemint-${var.environment}-data"
}

resource "aws_iam_role" "backup" {
  name = "${local.name}-backup"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "backup.amazonaws.com" }
    }]
  })
}

# AWS's managed policies for S3 backup and restore cover the bucket, object,
# versioning and EventBridge calls AWS Backup makes on the service's behalf.
resource "aws_iam_role_policy_attachment" "backup" {
  for_each = toset([
    "arn:aws:iam::aws:policy/AWSBackupServiceRolePolicyForS3Backup",
    "arn:aws:iam::aws:policy/AWSBackupServiceRolePolicyForS3Restore",
  ])
  role       = aws_iam_role.backup.name
  policy_arn = each.value
}

resource "aws_backup_plan" "data" {
  name = local.name

  rule {
    rule_name         = "daily"
    target_vault_name = var.vault_name
    schedule          = var.schedule

    lifecycle {
      delete_after = var.retention_days
    }

    recovery_point_tags = {
      Environment = var.environment
    }
  }
}

resource "aws_backup_selection" "data" {
  name         = local.name
  plan_id      = aws_backup_plan.data.id
  iam_role_arn = aws_iam_role.backup.arn
  resources    = var.bucket_arns
}
