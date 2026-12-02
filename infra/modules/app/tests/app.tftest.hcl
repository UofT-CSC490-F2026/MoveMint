# Runs against mocked providers: no credentials or real resources needed.
mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-2a", "us-east-2b", "us-east-2c"] }
  }
  mock_data "aws_region" {
    defaults = { region = "us-east-2" }
  }
  mock_data "aws_subnet" {
    defaults = { availability_zone = "us-east-2a" }
  }
  mock_data "aws_ssm_parameter" {
    defaults = { value = "ami-0123456789abcdef0" }
  }
  mock_resource "aws_db_instance" {
    defaults = {
      master_user_secret = [{ secret_arn = "arn:aws:secretsmanager:us-east-2:123456789012:secret:rds-db", kms_key_id = "", secret_status = "active" }]
      address            = "movemint-prod-app.example.us-east-2.rds.amazonaws.com"
    }
  }
  mock_resource "aws_cloudfront_distribution" {
    defaults = { domain_name = "d111111abcdef8.cloudfront.net", arn = "arn:aws:cloudfront::123456789012:distribution/E1" }
  }
  mock_resource "aws_cloudfront_function" {
    defaults = { arn = "arn:aws:cloudfront::123456789012:function/movemint-prod-spa" }
  }
  mock_resource "aws_eip" {
    defaults = { public_dns = "ec2-3-14-0-1.us-east-2.compute.amazonaws.com" }
  }
  mock_resource "aws_ebs_volume" {
    defaults = { id = "vol-0123456789abcdef0", arn = "arn:aws:ec2:us-east-2:123456789012:volume/vol-0123456789abcdef0" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/movemint" }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:us-east-2:123456789012:log-group:/movemint-prod/api" }
  }
  mock_resource "aws_sesv2_email_identity" {
    defaults = { arn = "arn:aws:ses:us-east-2:123456789012:identity/sender@example.com" }
  }
  mock_resource "aws_lambda_function" {
    defaults = { arn = "arn:aws:lambda:us-east-2:123456789012:function:movemint-prod-cognito-sender" }
  }
  mock_resource "aws_cognito_user_pool" {
    defaults = { arn = "arn:aws:cognito-idp:us-east-2:123456789012:userpool/us-east-2_abc" }
  }
  mock_resource "aws_kms_key" {
    defaults = { arn = "arn:aws:kms:us-east-2:123456789012:key/00000000-0000-0000-0000-000000000000" }
  }
  mock_resource "aws_instance" {
    defaults = { arn = "arn:aws:ec2:us-east-2:123456789012:instance/i-0123456789abcdef0", private_dns = "ip-10-41-0-10.us-east-2.compute.internal" }
  }
  mock_resource "aws_cloudfront_vpc_origin" {
    defaults = { id = "vo_0123456789abcdef" }
  }
  mock_data "aws_security_group" {
    defaults = { id = "sg-0cf0000000000000a" }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_resource "aws_s3_bucket" {
    defaults = { arn = "arn:aws:s3:::movemint-prod-site-1", bucket = "movemint-prod-site-1" }
  }
}

mock_provider "random" {}

override_data {
  target = data.archive_file.cognito_sender
  values = { output_path = "cognito_sender.zip", output_base64sha256 = "AAAA" }
}

override_data {
  target = data.archive_file.cognito_allowlist
  values = { output_path = "cognito_allowlist.zip", output_base64sha256 = "AAAA" }
}

variables {
  environment          = "prod"
  vpc_id               = "vpc-0123456789abcdef0"
  cidr_block           = "10.41.0.0/16"
  public_subnet_id     = "subnet-0123456789abcdef0"
  image                = "123456789012.dkr.ecr.us-east-2.amazonaws.com/movemint-pipelines@sha256:0000000000000000000000000000000000000000000000000000000000000000"
  image_repository_arn = "arn:aws:ecr:us-east-2:123456789012:repository/movemint-pipelines"
  ses_emails           = ["sender@example.com", "tester@example.com"]
  backup_vault_name    = "movemint-backups"
}

run "email_changes_keep_the_current_sign_in_until_verified" {
  command = apply

  assert {
    condition     = toset(aws_cognito_user_pool.app.user_attribute_update_settings[0].attributes_require_verification_before_update) == toset(["email"])
    error_message = "Email changes must require verification before replacing the current sign-in email."
  }
}

run "database_is_private_encrypted_and_protected" {
  command = apply

  assert {
    condition     = !aws_db_instance.app.publicly_accessible && aws_db_instance.app.storage_encrypted
    error_message = "The database must be private and encrypted."
  }
  assert {
    condition     = aws_db_instance.app.deletion_protection && !aws_db_instance.app.skip_final_snapshot
    error_message = "Deletion protection stays on until teardown."
  }
  assert {
    condition     = aws_db_instance.app.final_snapshot_identifier == "movemint-prod-app-final"
    error_message = "Without a teardown name the final snapshot is <name>-app-final."
  }
  assert {
    condition     = one([for p in aws_db_parameter_group.app.parameter : p.value if p.name == "rds.force_ssl"]) == "1"
    error_message = "Connections to the database must use TLS."
  }
  assert {
    condition     = [for subnet in aws_subnet.database : subnet.cidr_block] == ["10.41.128.0/20", "10.41.144.0/20"]
    error_message = "Database subnets must not overlap the task subnets."
  }
}

run "only_cloudfront_reaches_the_api" {
  command = apply

  assert {
    condition     = aws_vpc_security_group_ingress_rule.api_from_vpc_origin.referenced_security_group_id == "sg-0cf0000000000000a" && aws_vpc_security_group_ingress_rule.api_from_vpc_origin.from_port == 8000
    error_message = "The API port must admit CloudFront's VPC-origin group."
  }
  assert {
    condition     = alltrue([for o in aws_cloudfront_distribution.app.origin : length(o.vpc_origin_config) == 1 && length(o.custom_origin_config) == 0 if o.origin_id == "api"])
    error_message = "CloudFront must reach the API through the VPC origin, not the public address."
  }
  assert {
    condition     = aws_cloudfront_vpc_origin.api.vpc_origin_endpoint_config[0].arn == aws_instance.api.arn && aws_cloudfront_vpc_origin.api.vpc_origin_endpoint_config[0].http_port == 8000
    error_message = "The VPC origin must point at the API host's port."
  }
  assert {
    condition     = aws_vpc_security_group_ingress_rule.database_from_api.referenced_security_group_id == aws_security_group.api.id
    error_message = "Only the API host may reach the database."
  }
  assert {
    condition     = anytrue([for o in aws_cloudfront_distribution.app.origin : anytrue([for h in o.custom_header : h.name == "X-Origin-Secret" && h.value == random_password.origin_secret.result]) if o.origin_id == "api"])
    error_message = "CloudFront must send the origin secret the API checks."
  }
  assert {
    condition     = aws_ssm_parameter.origin_secret.type == "SecureString"
    error_message = "The origin secret must be stored encrypted."
  }
}

run "host_is_hardened_and_configured" {
  command = apply

  assert {
    condition     = aws_instance.api.metadata_options[0].http_tokens == "required"
    error_message = "The host must require IMDSv2."
  }
  assert {
    condition     = aws_ebs_volume.data.encrypted && aws_instance.api.root_block_device[0].encrypted
    error_message = "Both volumes must be encrypted."
  }
  assert {
    condition     = aws_ssm_parameter.setting["APP_URL"].value == "https://d111111abcdef8.cloudfront.net"
    error_message = "Invite links must point at the CloudFront address."
  }
  assert {
    condition     = aws_ssm_parameter.setting["FRONTEND_GOLD_URI"].value == "/data/frontend/gold"
    error_message = "Session files must live on the /data volume."
  }
  assert {
    condition     = strcontains(aws_instance.api.user_data, "vol0123456789abcdef0")
    error_message = "First boot must mount the attached data volume."
  }
}

run "only_the_ses_list_can_sign_up" {
  command = apply

  assert {
    condition     = aws_cognito_user_pool.app.lambda_config[0].pre_sign_up == aws_lambda_function.cognito_allowlist.arn
    error_message = "Sign-up must go through the allowlist Lambda."
  }
  assert {
    condition     = aws_lambda_function.cognito_allowlist.environment[0].variables.ALLOWED == "sender@example.com,tester@example.com"
    error_message = "The allowlist must be the SES list."
  }
  assert {
    condition     = !output.cognito.offer_free_accounts && aws_lambda_function.cognito_allowlist.environment[0].variables.OPEN == "false"
    error_message = "By default, sign-up is invite-only and free accounts aren't offered."
  }
}

run "a_demo_offers_free_accounts_but_stays_invite_only" {
  command = apply
  variables {
    offer_free_accounts = true
  }

  assert {
    condition     = output.cognito.offer_free_accounts
    error_message = "offer_free_accounts must show free accounts."
  }
  assert {
    condition     = aws_lambda_function.cognito_allowlist.environment[0].variables.OPEN == "false"
    error_message = "Offering free accounts must not open Cognito sign-up: only the SES list gets a login."
  }
}

run "open_sign_up_offers_free_accounts_by_itself" {
  command = apply
  variables {
    open_sign_up = true
  }

  assert {
    condition     = output.cognito.offer_free_accounts
    error_message = "Opening sign-up must also show free accounts."
  }
}

run "teardown_turns_off_every_guard" {
  command = apply
  variables {
    teardown            = true
    final_snapshot_name = "movemint-prod-app-final-2026-12-31"
  }

  assert {
    condition     = !aws_db_instance.app.deletion_protection && !aws_db_instance.app.skip_final_snapshot
    error_message = "Teardown must allow deleting the database, still leaving a final snapshot."
  }
  assert {
    condition     = aws_db_instance.app.final_snapshot_identifier == "movemint-prod-app-final-2026-12-31"
    error_message = "The final snapshot must take the teardown's name, so an earlier one can't block the destroy."
  }
  assert {
    condition     = aws_cognito_user_pool.app.deletion_protection == "INACTIVE" && aws_s3_bucket.site.force_destroy
    error_message = "Teardown must allow deleting the user pool and the site bucket."
  }
  assert {
    condition     = !aws_instance.api.disable_api_termination
    error_message = "Teardown must allow terminating the host."
  }
}

run "restore_recreates_the_database_and_data_from_snapshots" {
  state_key = "restore" # a fresh app: snapshots are only read when the resources are created
  command   = apply
  variables {
    restore_db_snapshot   = "movemint-prod-app-final"
    restore_data_snapshot = "snap-0123456789abcdef0"
  }

  assert {
    condition     = aws_db_instance.app.snapshot_identifier == "movemint-prod-app-final"
    error_message = "The database must be created from the given snapshot."
  }
  assert {
    condition     = aws_ebs_volume.data.snapshot_id == "snap-0123456789abcdef0" && aws_ebs_volume.data.encrypted
    error_message = "/data must be created, encrypted, from the given recovery point."
  }
}

run "web_app_sends_a_strict_csp_and_limits_the_camera" {
  command = apply

  assert {
    condition = alltrue([for part in ["default-src 'self'", "script-src 'self' 'wasm-unsafe-eval'", "object-src 'none'", "frame-ancestors 'none'",
    "connect-src 'self' https://cognito-idp.us-east-2.amazonaws.com"] : strcontains(local.content_security_policy, part)])
    error_message = "The CSP must allow only this site's scripts (plus WebAssembly), the API and Cognito."
  }
  assert {
    condition     = !strcontains(local.content_security_policy, "unsafe-inline") && !strcontains(local.content_security_policy, "*")
    error_message = "No inline scripts or styles, and no wildcard sources."
  }
  assert {
    condition     = aws_cloudfront_response_headers_policy.app.security_headers_config[0].content_security_policy[0].content_security_policy == "connect-src 'self' https://cognito-idp.us-east-2.amazonaws.com"
    error_message = "connect-src must be enforced, so sessions can't send data (such as MediaPipe's usage logs) to other sites."
  }
  assert {
    condition = one([for item in aws_cloudfront_response_headers_policy.app.custom_headers_config[0].items : item.value
    if item.header == "Content-Security-Policy-Report-Only"]) == local.content_security_policy
    error_message = "The full CSP stays report-only for now."
  }
  assert {
    condition = one([for item in aws_cloudfront_response_headers_policy.app.custom_headers_config[0].items : item.value
    if item.header == "Permissions-Policy"]) == "camera=(self), microphone=(self), geolocation=(), payment=(), usb=()"
    error_message = "Only this site may use the camera and microphone."
  }
  assert {
    condition = alltrue([for behavior in concat([aws_cloudfront_distribution.app.default_cache_behavior[0]], aws_cloudfront_distribution.app.ordered_cache_behavior) :
    behavior.response_headers_policy_id == aws_cloudfront_response_headers_policy.app.id])
    error_message = "Every page and API answer gets the app's security headers."
  }
}
