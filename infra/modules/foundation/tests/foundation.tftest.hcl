# Runs against a mocked AWS provider: no credentials or real resources needed.
# Plans only: prevent_destroy would stop the test framework from tearing down an apply.
mock_provider "aws" {}

run "state_and_recovery_buckets_are_protected" {
  command = plan

  assert {
    condition     = toset(keys(aws_s3_bucket.persistent)) == toset(["state", "recovery"])
    error_message = "Expected exactly the state and recovery buckets."
  }
  assert {
    condition     = alltrue([for bucket in aws_s3_bucket.persistent : !bucket.force_destroy])
    error_message = "Foundation buckets must not be destroyable by Terraform."
  }
  assert {
    condition = alltrue([for block in aws_s3_bucket_public_access_block.persistent :
      block.block_public_acls && block.block_public_policy && block.ignore_public_acls && block.restrict_public_buckets
    ])
    error_message = "All four public access block settings must be enabled."
  }
  assert {
    condition = alltrue([for versioning in aws_s3_bucket_versioning.persistent :
      alltrue([for config in versioning.versioning_configuration : config.status == "Enabled"])
    ])
    error_message = "State and recovery buckets must be versioned."
  }
}

run "release_images_are_immutable_and_scanned" {
  command = plan

  assert {
    condition     = aws_ecr_repository.pipeline.image_tag_mutability == "IMMUTABLE"
    error_message = "Image tags must be immutable so pinned releases cannot change."
  }
  assert {
    condition     = !aws_ecr_repository.pipeline.force_delete
    error_message = "The repository must not be deletable while it holds images."
  }
  assert {
    condition     = aws_ecr_repository.pipeline.image_scanning_configuration[0].scan_on_push
    error_message = "Images must be scanned on push."
  }
}

run "no_budget_without_recipients" {
  command = plan

  assert {
    condition     = length(aws_budgets_budget.monthly) == 0
    error_message = "A budget needs at least one recipient."
  }
}

run "budget_warns_on_actual_and_forecast_spend" {
  command = plan
  variables {
    budget_emails      = ["team@example.com"]
    monthly_budget_usd = 30
  }

  assert {
    condition     = aws_budgets_budget.monthly[0].limit_amount == "30" && aws_budgets_budget.monthly[0].time_unit == "MONTHLY"
    error_message = "The account budget must use the configured monthly limit."
  }
  assert {
    condition = toset([for notice in aws_budgets_budget.monthly[0].notification : "${notice.notification_type}:${notice.threshold}"]) == toset([
      "ACTUAL:80", "FORECASTED:100",
    ])
    error_message = "Alert at 80% of actual spend and 100% of forecast spend."
  }
}

run "backups_outlive_environments" {
  command = plan

  assert {
    condition     = aws_backup_vault.data.name == "movemint-backups" && !aws_backup_vault.data.force_destroy
    error_message = "The backup vault must not be deletable while it holds recovery points."
  }
  assert {
    condition     = aws_backup_region_settings.s3.resource_type_opt_in_preference["S3"]
    error_message = "AWS Backup must be opted in for S3 in this region."
  }
}
