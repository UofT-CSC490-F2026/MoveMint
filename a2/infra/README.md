# MoveMint infrastructure: storage

This first Part 4 increment creates two S3 buckets per environment:
raw (original clinical files, videos and annotations) and cleaned (validated
Parquet tables). Dev and prod call the same local storage module with separate
state. Creating the buckets does not upload data or execute pipelines.

## What is configured

- All four S3 Block Public Access settings.
- Bucket-owner-enforced ownership, disabling ACLs.
- Explicit default SSE-S3 encryption (AES256); no customer-managed KMS key.
- Versioning, preserving previous object versions.
- A bucket policy denying HTTP for non-service principals. AWS service principals
  are excluded from this transport deny as AWS recommends; they receive no access
  grant from this policy.
- Project, environment, data-layer and management tags.
- `force_destroy = false`: Terraform refuses to empty populated buckets.

There are no public or cross-account grants. Existing IAM permissions still
determine which authenticated users/roles can access data. A signed-in identity
does not automatically have S3 permissions. Pipeline task roles will later get
only the bucket/prefix permissions each stage needs; this module does not create
users or attach broad account permissions.

Bucket names start with movemint-dev-raw-, movemint-dev-cleaned-, etc.
Terraform adds a unique suffix; always use outputs rather than guessing names.

## Deploy development from PowerShell

Run these commands in your own authenticated terminal from the repository root.
Check that the first command shows the intended AWS account:

```powershell
aws sts get-caller-identity
terraform -chdir=a2/infra/envs/dev init
terraform -chdir=a2/infra/envs/dev fmt -check
terraform -chdir=a2/infra/envs/dev validate
terraform -chdir=a2/infra/envs/dev plan -out=storage.tfplan
terraform -chdir=a2/infra/envs/dev apply storage.tfplan
terraform -chdir=a2/infra/envs/dev output
```

For an existing named AWS profile, select it with
`$env:AWS_PROFILE = "your-working-profile"` before running these commands.
If you used `aws login` with the default profile, no named profile is needed.
Never put credentials into Terraform files. A provider credential error after
a successful CLI login may indicate provider/SDK credential compatibility; resolve
that authentication issue before applying.

The default region is ca-central-1. To choose another region, include
`-var="aws_region=YOUR-REGION"` when planning. Do not change region after deployment
without reviewing the effect on existing resources.

Review the plan before applying. It should add 12 resources (six settings/resources
for each bucket), with no changes or deletions to existing resources.
Only dev is deployed by these commands. For production, repeat using
`-chdir=a2/infra/envs/prod` after setting up shared state and recovery backups.

## Verify in AWS

After applying, get the names and check settings:

```powershell
$buckets = terraform -chdir=a2/infra/envs/dev output -json bucket_names | ConvertFrom-Json
aws s3api get-public-access-block --bucket $buckets.raw
aws s3api get-bucket-ownership-controls --bucket $buckets.raw
aws s3api get-bucket-encryption --bucket $buckets.raw
aws s3api get-bucket-versioning --bucket $buckets.raw
aws s3api get-bucket-policy --bucket $buckets.raw
aws s3api get-public-access-block --bucket $buckets.cleaned
aws s3api get-bucket-ownership-controls --bucket $buckets.cleaned
aws s3api get-bucket-encryption --bucket $buckets.cleaned
aws s3api get-bucket-versioning --bucket $buckets.cleaned
aws s3api get-bucket-policy --bucket $buckets.cleaned
```

Expect every public-access block flag to be true, ownership BucketOwnerEnforced,
encryption AES256, versioning Enabled, and the transport deny in each policy.

## Pipeline locations

Use the raw output URI as a base for a deliberately uploaded dataset, for example
`s3://RAW-BUCKET/ui-prmd/Segmented`. Use a fresh run prefix in the cleaned bucket
as `PIPELINE_OUTPUT_URI`, for example `s3://CLEANED-BUCKET/runs/run-001`.
The clinical writer appends `ui_prmd` and refuses overwrites.
See [pipeline instructions](../pipelines/README.md) for details.
Video extraction currently expects local inputs; bucket creation alone does not
make that runner cloud-ready.

## State, cost and recovery

State is currently local under each environment directory. Git ignores state,
saved plans and downloaded provider directories. Commit .tf files and each
environment's .terraform.lock.hcl. Keep state securely: deleting it loses
Terraform's resource mapping. This checkout lives in OneDrive, so Git exclusions
do not prevent OneDrive from syncing local state.

Before teammates manage the same environment or production is deployed, migrate
state to a protected S3 backend with locking outside the destroyable environment.

S3 bills for stored data, requests and applicable transfer. Previous object
versions also consume storage. No automatic object expiry is configured.
See [S3 pricing](https://aws.amazon.com/s3/pricing/).
For the later observability increment, enable server access logging to a separate
encrypted log bucket, CloudTrail S3 data events, and CloudWatch request metrics;
review their additional charges before enabling them.

Versioning is not a backup that survives bucket deletion. Part 5 still needs an
independent backup/restore design outside prod before any deletion rehearsal.
For empty practice buckets only, review a destroy plan with
`terraform -chdir=a2/infra/envs/dev plan -destroy`.
Populated versioned buckets require deliberate handling of every version and
delete marker; this module never automatically erases their contents.

## References

- [S3 security best practices](https://docs.aws.amazon.com/AmazonS3/latest/userguide/security-best-practices.html)
- [Transport policy conditions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/amazon-s3-policy-keys.html)

