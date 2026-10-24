locals {
  layers = toset(["raw", "cleaned"])
}

resource "aws_s3_bucket" "data" {
  for_each = local.layers

  # Initial deployments use a unique suffix. Each environment then pins the
  # resulting names, so a recreated environment keeps the same S3 URIs.
  bucket        = var.bucket_names == null ? null : var.bucket_names[each.key]
  bucket_prefix = var.bucket_names == null ? "movemint-${var.environment}-${each.key}-" : null
  force_destroy = false

  # Project, Environment and ManagedBy come from the provider's default_tags.
  tags = {
    DataLayer = each.key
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


# Versioning keeps every overwritten or deleted object, and interrupted Arrow
# writes leave invisible multipart parts; both are billed until removed.
resource "aws_s3_bucket_lifecycle_configuration" "data" {
  for_each = aws_s3_bucket.data

  bucket = each.value.id

  rule {
    id     = "abort-incomplete-multipart-uploads"
    status = "Enabled"
    filter {}
    abort_incomplete_multipart_upload {
      days_after_initiation = var.incomplete_upload_days
    }
  }

  # Raw source versions are pinned by run manifests, so only cleaned outputs
  # expire superseded versions. Current versions are never expired.
  dynamic "rule" {
    for_each = each.key == "cleaned" ? [1] : []
    content {
      id     = "expire-noncurrent-versions"
      status = "Enabled"
      filter {}
      noncurrent_version_expiration {
        noncurrent_days = var.cleaned_noncurrent_version_days
      }
      expiration {
        expired_object_delete_marker = true
      }
    }
  }

  depends_on = [aws_s3_bucket_versioning.data]
}
