# Passwordless sign-in with an emailed code (frontend/src/auth/providers.js). Email one-time
# passwords need the Essentials plan and email sent through SES; while SES is in its sandbox, codes
# reach only verified addresses. The cognito_sender Lambda sends the code emails, in the invite's layout.
resource "aws_cognito_user_pool" "app" {
  name                     = "${local.name}-app"
  user_pool_tier           = "ESSENTIALS"
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  mfa_configuration        = "OFF"
  deletion_protection      = var.teardown ? "INACTIVE" : "ACTIVE"

  # Keep the current sign-in email until the user confirms the code sent to the new one.
  user_attribute_update_settings {
    attributes_require_verification_before_update = ["email"]
  }

  sign_in_policy {
    allowed_first_auth_factors = ["PASSWORD", "EMAIL_OTP"] # Cognito requires PASSWORD; users have none, so they get the email code
  }

  lambda_config {
    pre_sign_up = aws_lambda_function.cognito_allowlist.arn
    kms_key_id  = aws_kms_key.cognito_sender.arn
    custom_email_sender {
      lambda_arn     = aws_lambda_function.cognito_sender.arn
      lambda_version = "V1_0"
    }
  }

  email_configuration {
    email_sending_account = "DEVELOPER"
    source_arn            = aws_sesv2_email_identity.app[local.sender_email].arn
    from_email_address    = local.sender
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  schema {
    name                = "email"
    attribute_data_type = "String"
    required            = true
    mutable             = true
    string_attribute_constraints {
      min_length = 3
      max_length = 254
    }
  }
}

# The browser's client: public (a single-page app can't keep a secret), so it may only start USER_AUTH
# (the emailed-code flow) and refresh. Unknown emails get the same answer as known ones, so the sign-in
# form can't be used to find out who has an account. Access and ID tokens last an hour; the refresh
# token keeps someone signed in for 30 days.
resource "aws_cognito_user_pool_client" "web" {
  name                          = "${local.name}-web"
  user_pool_id                  = aws_cognito_user_pool.app.id
  generate_secret               = false
  explicit_auth_flows           = ["ALLOW_USER_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]
  prevent_user_existence_errors = "ENABLED"
  access_token_validity         = 60
  id_token_validity             = 60
  refresh_token_validity        = 30
  token_validity_units {
    access_token  = "minutes"
    id_token      = "minutes"
    refresh_token = "days"
  }
}

# SES sandbox: each address must click AWS's verification email before it can send or receive.
resource "aws_sesv2_email_identity" "app" {
  for_each       = toset(var.ses_emails)
  email_identity = each.value
}

# Sends Cognito's code emails itself (cognito_sender/handler.py), so they match the invite email and
# name+tag@x reaches the verified name@x. Cognito encrypts each code with this key ($1/month flat).
data "aws_caller_identity" "current" {}

resource "aws_kms_key" "cognito_sender" {
  description             = "${local.name} Cognito email codes"
  deletion_window_in_days = 7
  # The account administers the key (IAM decides who); Cognito may only encrypt, and only for this
  # account's user pools (the confused-deputy guard). Only the sender Lambda's role may decrypt (below).
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "Account"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" }
        Action    = "kms:*"
        Resource  = "*"
      },
      {
        Sid       = "CognitoEncryptsCodes"
        Effect    = "Allow"
        Principal = { Service = "cognito-idp.amazonaws.com" }
        Action    = "kms:Encrypt"
        Resource  = "*"
        Condition = {
          StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
          ArnLike      = { "aws:SourceArn" = "arn:aws:cognito-idp:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:userpool/*" }
        }
      },
    ]
  })
}

# Built by `python -m infra.scripts.build_cognito_sender` (the Encryption SDK isn't in Lambda's runtime).
data "archive_file" "cognito_sender" {
  type             = "zip"
  source_dir       = "${path.module}/.build/cognito_sender"
  output_path      = "${path.module}/.build/cognito_sender.zip"
  output_file_mode = "0644" # not this machine's modes, so the hash matches CI's
}

resource "aws_iam_role" "cognito_sender" {
  name               = "${local.name}-cognito-sender"
  assume_role_policy = local.assume_role["lambda"]
}

resource "aws_iam_role_policy_attachment" "cognito_sender_logs" {
  role       = aws_iam_role.cognito_sender.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "cognito_sender" {
  name = "decrypt-and-send"
  role = aws_iam_role.cognito_sender.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "kms:Decrypt"
        Resource = aws_kms_key.cognito_sender.arn
      },
      {
        Effect   = "Allow"
        Action   = "ses:SendEmail"
        Resource = [for identity in aws_sesv2_email_identity.app : identity.arn]
      },
    ]
  })
}

resource "aws_cloudwatch_log_group" "cognito_sender" {
  name              = "/aws/lambda/${local.name}-cognito-sender"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "cognito_sender" {
  function_name    = "${local.name}-cognito-sender"
  role             = aws_iam_role.cognito_sender.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "handler.handler"
  filename         = data.archive_file.cognito_sender.output_path
  source_code_hash = data.archive_file.cognito_sender.output_base64sha256
  timeout          = 10
  memory_size      = 256
  environment {
    variables = {
      KEY_ARN    = aws_kms_key.cognito_sender.arn
      FROM_EMAIL = local.sender
      STRIP_PLUS = "true" # demo only
    }
  }
  depends_on = [aws_cloudwatch_log_group.cognito_sender, aws_iam_role_policy_attachment.cognito_sender_logs]
}

resource "aws_lambda_permission" "cognito_sender" {
  statement_id  = "AllowCognito"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.cognito_sender.function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.app.arn
}

# Pre sign-up: refuses any address outside the SES list (cognito_allowlist/handler.py), so strangers
# can't make logins or trigger code emails through the public client; with var.open_sign_up, lets anyone
# sign up (free accounts). No libraries: zipped as is.
data "archive_file" "cognito_allowlist" {
  type             = "zip"
  source_file      = "${path.module}/cognito_allowlist/handler.py"
  output_path      = "${path.module}/.build/cognito_allowlist.zip"
  output_file_mode = "0644"
}

resource "aws_iam_role" "cognito_allowlist" {
  name               = "${local.name}-cognito-allowlist"
  assume_role_policy = local.assume_role["lambda"]
}

resource "aws_iam_role_policy_attachment" "cognito_allowlist_logs" {
  role       = aws_iam_role.cognito_allowlist.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_cloudwatch_log_group" "cognito_allowlist" {
  name              = "/aws/lambda/${local.name}-cognito-allowlist"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "cognito_allowlist" {
  function_name    = "${local.name}-cognito-allowlist"
  role             = aws_iam_role.cognito_allowlist.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "handler.handler"
  filename         = data.archive_file.cognito_allowlist.output_path
  source_code_hash = data.archive_file.cognito_allowlist.output_base64sha256
  timeout          = 5
  memory_size      = 128
  environment {
    variables = { ALLOWED = join(",", var.ses_emails), OPEN = tostring(var.open_sign_up) }
  }
  depends_on = [aws_cloudwatch_log_group.cognito_allowlist, aws_iam_role_policy_attachment.cognito_allowlist_logs]
}

resource "aws_lambda_permission" "cognito_allowlist" {
  statement_id  = "AllowCognito"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.cognito_allowlist.function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.app.arn
}
