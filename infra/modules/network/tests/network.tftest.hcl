# Runs against a mocked AWS provider: no credentials or real resources needed.
mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-2a", "us-east-2b", "us-east-2c"] }
  }
  mock_data "aws_region" {
    defaults = { region = "us-east-2" }
  }
}

variables {
  environment = "dev"
  cidr_block  = "10.40.0.0/16"
}

run "task_subnets_span_two_zones" {
  command = apply

  assert {
    condition     = [for subnet in aws_subnet.task : subnet.availability_zone] == ["us-east-2a", "us-east-2b"]
    error_message = "Task subnets must be in two different availability zones."
  }
  assert {
    condition     = [for subnet in aws_subnet.task : subnet.cidr_block] == ["10.40.0.0/20", "10.40.16.0/20"]
    error_message = "Task subnets must be carved from the environment CIDR."
  }
  assert {
    condition     = alltrue([for subnet in aws_subnet.task : !subnet.map_public_ip_on_launch])
    error_message = "Subnets must not assign public IPs by default."
  }
}

run "egress_is_https_only_with_private_s3_route" {
  command = apply

  assert {
    condition = (aws_vpc_security_group_egress_rule.https.ip_protocol == "tcp"
      && aws_vpc_security_group_egress_rule.https.from_port == 443
    && aws_vpc_security_group_egress_rule.https.to_port == 443)
    error_message = "Tasks may only open outbound HTTPS connections."
  }
  assert {
    condition     = aws_vpc_endpoint.s3.vpc_endpoint_type == "Gateway" && aws_vpc_endpoint.s3.service_name == "com.amazonaws.us-east-2.s3"
    error_message = "S3 traffic must use the gateway endpoint."
  }
}

run "cluster_keeps_its_name" {
  command = apply

  assert {
    condition     = aws_ecs_cluster.pipeline.name == "movemint-dev"
    error_message = "The cluster must keep its original name so the moved block carries it over unchanged."
  }
}
