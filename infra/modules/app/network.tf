# The demo web app: one API host behind CloudFront, RDS in private subnets, Cognito sign-in and SES
# email. Everything for the app lives in this module, so removing its call removes the app and leaves
# the data pipelines alone.
data "aws_availability_zones" "available" {
  state = "available"
}

data "aws_region" "current" {}

locals {
  name = "movemint-${var.environment}"
  # The SES sender: the bare address for the API, with a display name for Cognito and its Lambda.
  sender_email = var.ses_emails[0]
  sender       = "MoveMint <${local.sender_email}>"
  # Trust policy of each role an AWS service assumes, by service (ec2, lambda, backup).
  assume_role = { for service in ["ec2", "lambda", "backup"] : service => jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "${service}.amazonaws.com" }
    }]
  }) }
}

# RDS needs a subnet group spanning two zones even for a single-AZ instance. These subnets have no
# internet route; their /20s sit well away from the task subnets (0 and 1).
resource "aws_subnet" "database" {
  count             = 2
  vpc_id            = var.vpc_id
  cidr_block        = cidrsubnet(var.cidr_block, 4, 8 + count.index)
  availability_zone = data.aws_availability_zones.available.names[count.index]
  tags = {
    Name = "${local.name}-database-${count.index}"
  }
}

resource "aws_route_table" "database" {
  vpc_id = var.vpc_id
  tags = {
    Name = "${local.name}-database"
  }
}

resource "aws_route_table_association" "database" {
  count          = 2
  subnet_id      = aws_subnet.database[count.index].id
  route_table_id = aws_route_table.database.id
}

# Only CloudFront reaches the API, and only on its port.
data "aws_ec2_managed_prefix_list" "cloudfront" {
  name = "com.amazonaws.global.cloudfront.origin-facing"
}

resource "aws_security_group" "api" {
  name_prefix = "${local.name}-api-"
  description = "API host: port 8000 from CloudFront only; HTTPS out and Postgres to the database"
  vpc_id      = var.vpc_id
}

# The security group CloudFront makes for its VPC-origin ENIs in this VPC, once the VPC origin exists.
data "aws_security_group" "cloudfront_vpc_origins" {
  vpc_id = var.vpc_id
  filter {
    name   = "group-name"
    values = ["CloudFront-VPCOrigins-Service-SG"]
  }
  depends_on = [aws_cloudfront_vpc_origin.api]
}

resource "aws_vpc_security_group_ingress_rule" "api_from_vpc_origin" {
  security_group_id            = aws_security_group.api.id
  referenced_security_group_id = data.aws_security_group.cloudfront_vpc_origins.id
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
}

# The public path from CloudFront's edge addresses, kept so /api works while the distribution switches over.
resource "aws_vpc_security_group_ingress_rule" "api_from_cloudfront" {
  security_group_id = aws_security_group.api.id
  prefix_list_id    = data.aws_ec2_managed_prefix_list.cloudfront.id
  ip_protocol       = "tcp"
  from_port         = 8000
  to_port           = 8000
}

resource "aws_vpc_security_group_egress_rule" "api_https" {
  security_group_id = aws_security_group.api.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_egress_rule" "api_database" {
  security_group_id            = aws_security_group.api.id
  referenced_security_group_id = aws_security_group.database.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_security_group" "database" {
  name_prefix = "${local.name}-database-"
  description = "Postgres from the API host only"
  vpc_id      = var.vpc_id
}

resource "aws_vpc_security_group_ingress_rule" "database_from_api" {
  security_group_id            = aws_security_group.database.id
  referenced_security_group_id = aws_security_group.api.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}
