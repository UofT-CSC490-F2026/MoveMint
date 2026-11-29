output "subnet_ids" {
  description = "Subnets for Fargate tasks."
  value       = aws_subnet.task[*].id
}

output "security_group_id" {
  description = "Security group allowing tasks outbound HTTPS only."
  value       = aws_security_group.task.id
}

output "cluster_arn" {
  description = "ECS cluster the workflow tasks run in."
  value       = aws_ecs_cluster.pipeline.arn
}

output "vpc_id" {
  description = "VPC containing the task subnets."
  value       = aws_vpc.pipeline.id
}
