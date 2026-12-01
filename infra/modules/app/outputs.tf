output "url" {
  description = "The app's address (CloudFront)."
  value       = local.app_url
}

output "distribution_id" {
  description = "CloudFront distribution, for invalidations after a frontend upload."
  value       = aws_cloudfront_distribution.app.id
}

output "site_bucket" {
  description = "Bucket the frontend build is synced to."
  value       = aws_s3_bucket.site.bucket
}

output "instance_id" {
  description = "API host, for SSM sessions and deploys."
  value       = aws_instance.api.id
}

output "log_group" {
  description = "The API container's logs."
  value       = aws_cloudwatch_log_group.api.name
}

output "cognito" {
  description = "Values the frontend build needs (VITE_COGNITO_REGION, VITE_COGNITO_CLIENT_ID, VITE_OFFER_FREE_ACCOUNTS)."
  value = {
    region              = data.aws_region.current.region
    user_pool_id        = aws_cognito_user_pool.app.id
    client_id           = aws_cognito_user_pool_client.web.id
    open_sign_up        = var.open_sign_up
    offer_free_accounts = var.open_sign_up || var.offer_free_accounts
  }
}

output "database_endpoint" {
  description = "RDS address (private)."
  value       = aws_db_instance.app.address
}
