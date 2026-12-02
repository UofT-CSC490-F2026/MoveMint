# A read-only role for the "Release check" GitHub workflow's terraform plan (.github/workflows/release-check.yml).
# GitHub signs in with OIDC, no stored keys, and only from jobs in the prod-plan environment, whose runs a
# reviewer approves (repository Settings > Environments). It can read the account and the state (which holds
# secrets, such as the origin header's), so keep that approval on. It cannot change anything; applying stays
# on a person's machine. var.ci_plan_repository = null removes it.

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.ci_plan_repository == null ? 0 : 1
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "ci_plan" {
  count = var.ci_plan_repository == null ? 0 : 1
  name  = "movemint-prod-ci-plan"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github[0].arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:${var.ci_plan_repository}:environment:prod-plan"
        }
      }
    }]
  })
  max_session_duration = 3600
}

resource "aws_iam_role_policy_attachment" "ci_plan_read_only" {
  count      = var.ci_plan_repository == null ? 0 : 1
  role       = aws_iam_role.ci_plan[0].name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

# Refreshing encrypted settings and the encrypted state needs decryption, but only through S3 and SSM.
resource "aws_iam_role_policy" "ci_plan_decrypt" {
  count = var.ci_plan_repository == null ? 0 : 1
  name  = "decrypt-state-and-settings"
  role  = aws_iam_role.ci_plan[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "kms:Decrypt"
      Resource = "*"
      Condition = {
        StringEquals = { "kms:ViaService" = ["s3.${var.aws_region}.amazonaws.com", "ssm.${var.aws_region}.amazonaws.com"] }
      }
    }]
  })
}
