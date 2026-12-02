# The React build in a private bucket, and the API, behind one CloudFront address.
resource "aws_s3_bucket" "site" {
  bucket_prefix = "${local.name}-site-"
  force_destroy = var.teardown
}

resource "aws_s3_bucket_public_access_block" "site" {
  bucket                  = aws_s3_bucket.site.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "site" {
  bucket = aws_s3_bucket.site.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "site" {
  bucket = aws_s3_bucket.site.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_cloudfront_origin_access_control" "site" {
  name                              = "${local.name}-site"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_s3_bucket_policy" "site" {
  bucket = aws_s3_bucket.site.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "CloudFrontReads"
        Effect    = "Allow"
        Principal = { Service = "cloudfront.amazonaws.com" }
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.site.arn}/*"
        Condition = { StringEquals = { "AWS:SourceArn" = aws_cloudfront_distribution.app.arn } }
      },
      {
        Sid       = "HttpsOnly"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.site.arn, "${aws_s3_bucket.site.arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
  })
}

# App routes without a file extension (/welcome, /session/sit_to_stand) load the single-page app.
resource "aws_cloudfront_function" "spa" {
  name    = "${local.name}-spa"
  runtime = "cloudfront-js-2.0"
  publish = true
  code    = <<-JS
    function handler(event) {
      var request = event.request;
      if (!request.uri.startsWith("/api/") && request.uri.indexOf(".", request.uri.lastIndexOf("/")) === -1) {
        request.uri = "/index.html";
      }
      return request;
    }
  JS
}

locals {
  # AWS managed CloudFront policies.
  caching_optimized             = "658327ea-f89d-4fab-a63d-7e88639e58f6"
  caching_disabled              = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
  all_viewer_except_host_header = "b689b0a8-53d0-40ab-baf2-68738e2966ac"
}

# The app's security headers: what AWS's managed SecurityHeadersPolicy sent (HSTS, nosniff, frame options,
# XSS protection, referrer policy), plus a Content-Security-Policy and a Permissions-Policy. Sign-in tokens
# live in sessionStorage, so the CSP is the main defence against injected scripts. The app loads nothing
# from other sites (MediaPipe is served from /mediapipe/), so it can be strict:
#   - script-src: our own files, and WebAssembly ('wasm-unsafe-eval', which MediaPipe needs);
#   - connect-src: our API, and Cognito for sign-in;
#   - blob: for the spoken coaching clips and MediaPipe's worker.
# It starts as Content-Security-Policy-Report-Only: browsers report what it would block (in the console)
# without blocking anything. Once a release shows no reports, set security_headers_config's
# content_security_policy to local.content_security_policy and remove the Report-Only header.
# connect-src alone is enforced already, in its own Content-Security-Policy header (browsers apply each CSP
# header separately): it stops MediaPipe's usage logger posting to odml.pa.googleapis.com every minute.
# CloudFront refuses Content-Security-Policy as a custom header, so it goes in security_headers_config.
# The logger can't be turned off and gives up after one failed send, so blocking it breaks nothing.
locals {
  csp_connect_src = "connect-src 'self' https://cognito-idp.${data.aws_region.current.region}.amazonaws.com"
  content_security_policy = join("; ", [
    "default-src 'self'",
    "script-src 'self' 'wasm-unsafe-eval'",
    local.csp_connect_src,
    "img-src 'self' data: blob:",
    "media-src 'self' blob:",
    "worker-src 'self' blob:",
    "style-src 'self'",
    "font-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ])
}

resource "aws_cloudfront_response_headers_policy" "app" {
  name    = "${local.name}-security-headers"
  comment = "Managed security headers plus a CSP (report-only except connect-src) and a Permissions-Policy"

  security_headers_config {
    strict_transport_security {
      access_control_max_age_sec = 31536000
      override                   = true
    }
    content_type_options {
      override = true
    }
    frame_options {
      frame_option = "DENY" # matches the CSP's frame-ancestors 'none' (which is report-only for now)
      override     = true
    }
    xss_protection {
      protection = true
      mode_block = true
      override   = true
    }
    referrer_policy {
      referrer_policy = "strict-origin-when-cross-origin"
      override        = true
    }
    # Enforced now: the app may connect only to itself (the API) and Cognito.
    content_security_policy {
      content_security_policy = local.csp_connect_src
      override                = true
    }
  }

  custom_headers_config {
    items {
      header   = "Content-Security-Policy-Report-Only"
      value    = local.content_security_policy
      override = true
    }
    # The camera and microphone (the fall check-in's spoken answer) for this site only; nothing else.
    items {
      header   = "Permissions-Policy"
      value    = "camera=(self), microphone=(self), geolocation=(), payment=(), usb=()"
      override = true
    }
  }
}

# CloudFront's private way in to the API host (an ENI it manages in the host's subnet). Creating it takes
# several minutes. The host keeps its public IP for outbound calls only.
resource "aws_cloudfront_vpc_origin" "api" {
  vpc_origin_endpoint_config {
    name                   = "${local.name}-api"
    arn                    = aws_instance.api.arn
    http_port              = 8000
    https_port             = 443
    origin_protocol_policy = "http-only"
    origin_ssl_protocols {
      items    = ["TLSv1.2"]
      quantity = 1
    }
  }
}

# One address for the app: static files from S3 by default, /api/* to the host. PriceClass_100 serves from
# North American and European edges only (the cheapest class; the users are in Toronto). No custom domain,
# so the default *.cloudfront.net certificate.
resource "aws_cloudfront_distribution" "app" {
  enabled             = true
  comment             = "${local.name} web app"
  default_root_object = "index.html"
  price_class         = "PriceClass_100"
  http_version        = "http2and3"

  origin {
    origin_id                = "site"
    domain_name              = aws_s3_bucket.site.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.site.id
  }

  # The API through the VPC origin: CloudFront reaches the host's private IP inside AWS, never over the
  # internet. Plain HTTP on that private hop; the API still refuses requests without the origin secret.
  origin {
    origin_id   = "api"
    domain_name = aws_instance.api.private_dns
    vpc_origin_config {
      vpc_origin_id            = aws_cloudfront_vpc_origin.api.id
      origin_read_timeout      = 60
      origin_keepalive_timeout = 5
    }
    custom_header {
      name  = "X-Origin-Secret"
      value = random_password.origin_secret.result
    }
  }

  # The built frontend, read-only methods. Assets have content-hashed names and are cached at the edge;
  # index.html is uploaded no-cache, and deploy_frontend invalidates after each upload.
  default_cache_behavior {
    target_origin_id           = "site"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = local.caching_optimized
    response_headers_policy_id = aws_cloudfront_response_headers_policy.app.id
    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.spa.arn
    }
  }

  # The API: never cached (answers are per user), every method, and every viewer header and query string
  # passed on except Host (the host answers to its own name, not the CloudFront one).
  ordered_cache_behavior {
    path_pattern               = "/api/*"
    target_origin_id           = "api"
    viewer_protocol_policy     = "https-only"
    allowed_methods            = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = false
    cache_policy_id            = local.caching_disabled
    origin_request_policy_id   = local.all_viewer_except_host_header
    response_headers_policy_id = aws_cloudfront_response_headers_policy.app.id
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }

  # Switch /api to the VPC origin only once the host admits it.
  depends_on = [aws_vpc_security_group_ingress_rule.api_from_vpc_origin]
}
