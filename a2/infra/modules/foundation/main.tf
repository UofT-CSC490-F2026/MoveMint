terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.0" }
  }
}

# This stack is independent of the environments that the recovery demo destroys.
resource "aws_s3_bucket" "persistent" {
  for_each      = toset(["state", "recovery"])
  bucket_prefix = "movemint-${each.key}-"
  force_destroy = false
  tags          = { Project = "MoveMint", Scope = "foundation", ManagedBy = "Terraform" }
  lifecycle { prevent_destroy = true }
}

resource "aws_s3_bucket_public_access_block" "persistent" {
  for_each                = aws_s3_bucket.persistent
  bucket                  = each.value.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "persistent" {
  for_each = aws_s3_bucket.persistent
  bucket   = each.value.id
  rule { object_ownership = "BucketOwnerEnforced" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "persistent" {
  for_each = aws_s3_bucket.persistent
  bucket   = each.value.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

resource "aws_s3_bucket_versioning" "persistent" {
  for_each = aws_s3_bucket.persistent
  bucket   = each.value.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_policy" "persistent" {
  for_each = aws_s3_bucket.persistent
  bucket   = each.value.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport", Effect = "Deny", Principal = "*", Action = "s3:*"
      Resource  = [each.value.arn, "${each.value.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false", "aws:PrincipalIsAWSService" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.persistent]
}

# Retain release images independently of dev/prod so environments are reproducible.
resource "aws_ecr_repository" "pipeline" {
  name                 = "movemint-pipelines"
  image_tag_mutability = "IMMUTABLE"
  force_delete         = false
  image_scanning_configuration { scan_on_push = true }
  tags = { Project = "MoveMint", Scope = "foundation", ManagedBy = "Terraform" }
  lifecycle { prevent_destroy = true }
}

output "state_bucket" { value = aws_s3_bucket.persistent["state"].id }
output "recovery_bucket" { value = aws_s3_bucket.persistent["recovery"].id }
output "repository_url" { value = aws_ecr_repository.pipeline.repository_url }
output "repository_arn" { value = aws_ecr_repository.pipeline.arn }
