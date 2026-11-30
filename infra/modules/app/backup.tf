# Daily snapshots of the /data volume (session files) into the foundation's vault.
resource "aws_iam_role" "backup" {
  name = "${local.name}-api-data-backup"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "backup.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "backup" {
  for_each = toset([
    "arn:aws:iam::aws:policy/service-role/AWSBackupServiceRolePolicyForBackup",
    "arn:aws:iam::aws:policy/service-role/AWSBackupServiceRolePolicyForRestores",
  ])
  role       = aws_iam_role.backup.name
  policy_arn = each.value
}

resource "aws_backup_plan" "data" {
  name = "${local.name}-api-data"
  rule {
    rule_name         = "daily"
    target_vault_name = var.backup_vault_name
    schedule          = "cron(0 6 * * ? *)"
    lifecycle {
      delete_after = var.backup_retention_days
    }
  }
}

resource "aws_backup_selection" "data" {
  name         = "${local.name}-api-data"
  plan_id      = aws_backup_plan.data.id
  iam_role_arn = aws_iam_role.backup.arn
  resources    = [aws_ebs_volume.data.arn]
}
