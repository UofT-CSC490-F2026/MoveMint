# Runs against a mocked AWS provider: no credentials or real resources needed.
mock_provider "aws" {}

variables {
  environment = "dev"
}

run "buckets_are_private_encrypted_and_versioned" {
  command = apply

  assert {
    condition     = toset(keys(aws_s3_bucket.data)) == toset(["raw", "cleaned"])
    error_message = "Expected exactly the raw and cleaned buckets."
  }
  assert {
    condition     = alltrue([for bucket in aws_s3_bucket.data : !bucket.force_destroy])
    error_message = "Populated data buckets must not be destroyable by Terraform."
  }
  assert {
    condition = alltrue([for block in aws_s3_bucket_public_access_block.data :
      block.block_public_acls && block.block_public_policy && block.ignore_public_acls && block.restrict_public_buckets
    ])
    error_message = "All four public access block settings must be enabled."
  }
  assert {
    condition = alltrue([for controls in aws_s3_bucket_ownership_controls.data :
      alltrue([for rule in controls.rule : rule.object_ownership == "BucketOwnerEnforced"])
    ])
    error_message = "ACLs must be disabled with bucket-owner-enforced ownership."
  }
  assert {
    condition = alltrue([for config in aws_s3_bucket_server_side_encryption_configuration.data :
      alltrue([for rule in config.rule : alltrue([for default in rule.apply_server_side_encryption_by_default : default.sse_algorithm == "AES256"])])
    ])
    error_message = "Default encryption must be SSE-S3."
  }
  assert {
    condition = alltrue([for versioning in aws_s3_bucket_versioning.data :
      alltrue([for config in versioning.versioning_configuration : config.status == "Enabled"])
    ])
    error_message = "Versioning must be enabled on both buckets."
  }
}

run "bucket_policies_require_https_and_first_writer_success_records" {
  command = apply

  assert {
    condition = alltrue([for policy in aws_s3_bucket_policy.https_only :
      jsondecode(policy.policy).Statement[0].Condition.Bool["aws:SecureTransport"] == "false"
    ])
    error_message = "Both buckets must deny insecure transport."
  }
  assert {
    condition     = length(jsondecode(aws_s3_bucket_policy.https_only["raw"].policy).Statement) == 1
    error_message = "Only the cleaned bucket guards success records."
  }
  assert {
    condition     = jsondecode(aws_s3_bucket_policy.https_only["cleaned"].policy).Statement[1].Condition.StringNotEquals["s3:if-none-match"] == "*"
    error_message = "Success records must require If-None-Match: *."
  }
}

run "lifecycle_keeps_raw_versions_and_expires_old_cleaned_versions" {
  command = apply

  assert {
    condition = alltrue([for config in aws_s3_bucket_lifecycle_configuration.data :
      config.rule[0].abort_incomplete_multipart_upload[0].days_after_initiation == 7
    ])
    error_message = "Both buckets must abort incomplete multipart uploads after 7 days."
  }
  assert {
    condition     = length(aws_s3_bucket_lifecycle_configuration.data["raw"].rule) == 1
    error_message = "Raw versions are pinned by manifests and must never expire."
  }
  assert {
    condition     = aws_s3_bucket_lifecycle_configuration.data["cleaned"].rule[1].noncurrent_version_expiration[0].noncurrent_days == 90
    error_message = "Superseded cleaned versions must stay recoverable for 90 days."
  }
}

run "rejects_unknown_environment" {
  command = plan
  variables {
    environment = "staging"
  }
  expect_failures = [var.environment]
}

run "rejects_short_recovery_window" {
  command = plan
  variables {
    cleaned_noncurrent_version_days = 7
  }
  expect_failures = [var.cleaned_noncurrent_version_days]
}

run "pinned_names_replace_the_generated_suffix" {
  command = plan
  variables {
    bucket_names = { raw = "movemint-dev-raw-pinned", cleaned = "movemint-dev-cleaned-pinned" }
  }

  assert {
    condition     = aws_s3_bucket.data["raw"].bucket == "movemint-dev-raw-pinned" && aws_s3_bucket.data["cleaned"].bucket == "movemint-dev-cleaned-pinned"
    error_message = "Pinned names must be used exactly, so a recreated environment keeps its S3 URIs."
  }
}

run "rejects_incomplete_pinned_names" {
  command = plan
  variables {
    bucket_names = { raw = "movemint-dev-raw-pinned" }
  }
  expect_failures = [var.bucket_names]
}
