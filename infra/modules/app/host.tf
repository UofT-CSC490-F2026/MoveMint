# One small instance runs the API container (infra/containers/api). It keeps the live-coaching context in
# memory and the session files on its own /data volume, exactly as the API runs locally.
data "aws_subnet" "public" {
  id = var.public_subnet_id
}

data "aws_ssm_parameter" "al2023_arm64" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

locals {
  param_prefix = "/${local.name}/api"
  log_group    = "/${local.name}/api"
}

resource "aws_cloudwatch_log_group" "api" {
  name              = local.log_group
  retention_in_days = var.log_retention_days
}

# CloudFront sends this header to the API; requests without it get 403 (backend ORIGIN_SECRET).
resource "random_password" "origin_secret" {
  length  = 40
  special = false
}

locals {
  app_url = "https://${aws_cloudfront_distribution.app.domain_name}"
  # Every setting the container reads, as SSM parameters. IMAGE and the DB_* keys are for the host script.
  settings = {
    IMAGE                 = var.image
    DB_SECRET_ARN         = aws_db_instance.app.master_user_secret[0].secret_arn
    DB_HOST               = aws_db_instance.app.address
    DB_NAME               = aws_db_instance.app.db_name
    AUTH_MODE             = "cognito"
    COGNITO_REGION        = data.aws_region.current.region
    COGNITO_USER_POOL_ID  = aws_cognito_user_pool.app.id
    COGNITO_APP_CLIENT_ID = aws_cognito_user_pool_client.web.id
    NOTIFY_MODE           = "aws"
    NOTIFY_FROM_EMAIL     = local.sender_email
    NOTIFY_SMS            = "off"  # email only: the host may not use SNS, and the free plan has no SMS
    EMAIL_STRIP_PLUS      = "true" # demo: name+tag@x is delivered to verified name@x
    APP_URL               = local.app_url
    SPEECH_MODE           = "aws" # Polly's neural Joanna (backend/app/speech.py)
    SPEECH_CACHE_URI      = "/data/speech"
    FRONTEND_CONFIG       = "none"
    FRONTEND_LANDING_URI  = "/data/frontend/landing"
    FRONTEND_SILVER_URI   = "/data/frontend/silver"
    FRONTEND_GOLD_URI     = "/data/frontend/gold"
  }
}

resource "aws_ssm_parameter" "setting" {
  for_each = local.settings
  name     = "${local.param_prefix}/${each.key}"
  type     = "String"
  value    = each.value
}

resource "aws_ssm_parameter" "origin_secret" {
  name  = "${local.param_prefix}/ORIGIN_SECRET"
  type  = "SecureString"
  value = random_password.origin_secret.result
}

resource "aws_iam_role" "api" {
  name               = "${local.name}-api-host"
  assume_role_policy = local.assume_role["ec2"]
}

# Session Manager instead of SSH: no key pair, no port 22.
resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.api.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "api" {
  name = "api-host"
  role = aws_iam_role.api.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid = "EcrLogin", Effect = "Allow", Action = "ecr:GetAuthorizationToken", Resource = "*" },
      {
        Sid      = "EcrPull"
        Effect   = "Allow"
        Action   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
        Resource = var.image_repository_arn
      },
      {
        Sid      = "Settings"
        Effect   = "Allow"
        Action   = "ssm:GetParametersByPath"
        Resource = "arn:aws:ssm:${data.aws_region.current.region}:*:parameter${local.param_prefix}"
      },
      {
        Sid      = "DatabasePassword"
        Effect   = "Allow"
        Action   = "secretsmanager:GetSecretValue"
        Resource = aws_db_instance.app.master_user_secret[0].secret_arn
      },
      {
        Sid      = "Logs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
        Resource = "${aws_cloudwatch_log_group.api.arn}:*"
      },
      {
        Sid      = "Email"
        Effect   = "Allow"
        Action   = ["ses:SendEmail", "ses:SendRawEmail"]
        Resource = [for identity in aws_sesv2_email_identity.app : identity.arn]
      },
      # The coaching voice. Clips are cached on /data, so only new lines reach Polly.
      { Sid = "Voice", Effect = "Allow", Action = "polly:SynthesizeSpeech", Resource = "*" },
    ]
  })
}

resource "aws_iam_instance_profile" "api" {
  name = "${local.name}-api-host"
  role = aws_iam_role.api.name
}

resource "aws_ebs_volume" "data" {
  availability_zone = data.aws_subnet.public.availability_zone
  size              = 20
  type              = "gp3"
  encrypted         = true
  tags = {
    Name   = "${local.name}-api-data"
    Backup = "${local.name}-api-data"
  }
}

resource "aws_instance" "api" {
  ami                         = data.aws_ssm_parameter.al2023_arm64.value
  instance_type               = var.instance_type
  subnet_id                   = var.public_subnet_id
  vpc_security_group_ids      = [aws_security_group.api.id]
  iam_instance_profile        = aws_iam_instance_profile.api.name
  associate_public_ip_address = true
  disable_api_termination     = !var.teardown

  # IMDSv2 only; hop limit 2 so the container can use the instance role for SES.
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }

  root_block_device {
    volume_size = 20
    volume_type = "gp3"
    encrypted   = true
  }

  user_data = templatefile("${path.module}/../../containers/api/host/user_data.sh.tftpl", {
    region        = data.aws_region.current.region
    param_prefix  = local.param_prefix
    log_group     = local.log_group
    volume_serial = replace(aws_ebs_volume.data.id, "-", "")
    api_script    = base64encode(file("${path.module}/../../containers/api/host/movemint-api.sh"))
  })

  # A newer AMI or edited first-boot script must not replace the running host; deploys go through SSM.
  lifecycle {
    ignore_changes = [ami, user_data]
  }

  tags = {
    Name = "${local.name}-api"
  }
}

resource "aws_volume_attachment" "data" {
  device_name = "/dev/sdf"
  volume_id   = aws_ebs_volume.data.id
  instance_id = aws_instance.api.id
}

# The host's public address, for outbound calls only (ECR, SSM, SES, ...): CloudFront comes in through the
# VPC origin.
resource "aws_eip" "api" {
  domain   = "vpc"
  instance = aws_instance.api.id
}
