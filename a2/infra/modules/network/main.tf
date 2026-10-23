terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}

variable "environment" { type = string }
variable "cidr_block" { type = string }
data "aws_availability_zones" "available" { state = "available" }
data "aws_region" "current" {}

resource "aws_vpc" "pipeline" {
  cidr_block           = var.cidr_block
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "movemint-${var.environment}", Project = "MoveMint", Environment = var.environment }
}

resource "aws_internet_gateway" "pipeline" { vpc_id = aws_vpc.pipeline.id }

# Batch tasks receive temporary public IPs for HTTPS image/log access. No inbound
# security-group rules or always-running service, load balancer, or NAT gateway.
resource "aws_subnet" "task" {
  count                   = 2
  vpc_id                  = aws_vpc.pipeline.id
  cidr_block              = cidrsubnet(var.cidr_block, 4, count.index)
  availability_zone       = data.aws_availability_zones.available.names[count.index]
  map_public_ip_on_launch = false
  tags                    = { Name = "movemint-${var.environment}-task-${count.index}" }
}

resource "aws_route_table" "task" { vpc_id = aws_vpc.pipeline.id }
resource "aws_route" "internet" {
  route_table_id         = aws_route_table.task.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.pipeline.id
}
resource "aws_route_table_association" "task" {
  count          = 2
  subnet_id      = aws_subnet.task[count.index].id
  route_table_id = aws_route_table.task.id
}

resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.pipeline.id
  service_name      = "com.amazonaws.${data.aws_region.current.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [aws_route_table.task.id]
}

resource "aws_security_group" "task" {
  name_prefix = "movemint-${var.environment}-task-"
  description = "Batch pipeline tasks: no inbound traffic; outbound HTTPS only"
  vpc_id      = aws_vpc.pipeline.id
}
resource "aws_vpc_security_group_egress_rule" "https" {
  security_group_id = aws_security_group.task.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

output "subnet_ids" { value = aws_subnet.task[*].id }
output "security_group_id" { value = aws_security_group.task.id }
output "vpc_id" { value = aws_vpc.pipeline.id }
