# Runs against a mocked AWS provider: no credentials or real resources needed.
mock_provider "aws" {
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/mock" }
  }
}

variables {
  environment    = "dev"
  vault_name     = "movemint-backups"
  bucket_arns    = ["arn:aws:s3:::movemint-dev-raw-x", "arn:aws:s3:::movemint-dev-cleaned-x"]
  retention_days = 14
}

run "both_buckets_are_backed_up_daily_into_the_foundation_vault" {
  command = apply

  assert {
    condition     = toset(aws_backup_selection.data.resources) == toset(var.bucket_arns)
    error_message = "The selection must cover exactly the raw and cleaned buckets."
  }
  assert {
    condition     = one(aws_backup_plan.data.rule).target_vault_name == "movemint-backups" && one(aws_backup_plan.data.rule).schedule == "cron(0 5 * * ? *)"
    error_message = "Back up daily into the foundation vault."
  }
  assert {
    condition     = one(one(aws_backup_plan.data.rule).lifecycle).delete_after == 14
    error_message = "Recovery points must expire after the configured retention."
  }
}

run "only_aws_backup_can_use_the_role_for_s3" {
  command = apply

  assert {
    condition     = jsondecode(aws_iam_role.backup.assume_role_policy).Statement[0].Principal.Service == "backup.amazonaws.com"
    error_message = "Only AWS Backup may assume the backup role."
  }
  assert {
    condition = toset([for attachment in aws_iam_role_policy_attachment.backup : attachment.policy_arn]) == toset([
      "arn:aws:iam::aws:policy/AWSBackupServiceRolePolicyForS3Backup",
      "arn:aws:iam::aws:policy/AWSBackupServiceRolePolicyForS3Restore",
    ])
    error_message = "The role gets only AWS's S3 backup and restore policies."
  }
}

run "rejects_non_bucket_resources" {
  command = plan
  variables {
    bucket_arns = ["arn:aws:dynamodb:us-east-2:123456789012:table/other"]
  }
  expect_failures = [var.bucket_arns]
}
