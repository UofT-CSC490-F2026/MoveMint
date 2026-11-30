# Passwordless sign-in with a 6-digit email code (frontend/src/auth/providers.js). Email one-time
# passwords need the Essentials plan and email sent through SES; while SES is in its sandbox, codes
# reach only verified addresses.
resource "aws_cognito_user_pool" "app" {
  name                     = "${local.name}-app"
  user_pool_tier           = "ESSENTIALS"
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  mfa_configuration        = "OFF"
  deletion_protection      = var.teardown ? "INACTIVE" : "ACTIVE"

  sign_in_policy {
    allowed_first_auth_factors = ["PASSWORD", "EMAIL_OTP"] # Cognito requires PASSWORD; users have none, so they get the email code
  }

  email_configuration {
    email_sending_account = "DEVELOPER"
    source_arn            = aws_sesv2_email_identity.app[var.ses_emails[0]].arn
    from_email_address    = "MoveMint <${var.ses_emails[0]}>"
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
