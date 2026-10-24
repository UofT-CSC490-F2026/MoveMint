locals {
  layers = toset(["raw", "cleaned"])
}

resource "aws_s3_bucket" "data" {
  for_each = local.layers

  # Initial deployments use a unique suffix. Before a recovery rehearsal the
  # backup command pins the resulting names so recreation does not break S3 URIs.
  bucket        = var.bucket_names == null ? null : var.bucket_names[each.key]
  bucket_prefix = var.bucket_names == null ? "movemint-${var.environment}-${each.key}-" : null
  force_destroy = false

  tags = {
    Project     = "MoveMint"
    Environment = var.environment
    DataLayer   = each.key
    ManagedBy   = "Terraform"
  }
}

resource "aws_s3_bucket_public_access_block" "data" {
  for_each = aws_s3_bucket.data

  bucket                  = each.value.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "data" {
  for_each = aws_s3_bucket.data

  bucket = each.value.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "data" {
  for_each = aws_s3_bucket.data

  bucket = each.value.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_versioning" "data" {
  for_each = aws_s3_bucket.data

  bucket = each.value.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_policy" "https_only" {
  for_each = aws_s3_bucket.data

  bucket = each.value.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [each.value.arn, "${each.value.arn}/*"]
      Condition = {
        Bool = {
          "aws:SecureTransport"       = "false"
          "aws:PrincipalIsAWSService" = "false"
        }
      }
      }], each.key == "cleaned" ? [{
      Sid       = "RequireFirstWriterForSuccessfulRuns"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:PutObject"
      Resource  = "${each.value.arn}/runs/*/SUCCESS.json"
      Condition = { StringNotEquals = { "s3:if-none-match" = "*" } }
    }] : [])
  })

  depends_on = [aws_s3_bucket_public_access_block.data]
}

