# MoveMint

Train and evaluate sit-to-stand correctness classifiers with
[form-analysis-model](form-analysis-model/README.md). The guide also explains the
additional labels needed for specific natural-language correction feedback.

The web app: [frontend](frontend/README.md) (React), [backend](backend/README.md) (FastAPI, PostgreSQL)
and [infra](infra/README.md). The prod demo serves both from one CloudFront URL, with the API on one EC2
host, RDS, Cognito email sign-in and SES email; release, redeploy and teardown are in
[infra/DEPLOYMENT.md](infra/DEPLOYMENT.md#5-the-demo-web-app-prod-only). All app data (people,
plans, results, camera sessions) is synthetic: [docs/synthetic-app-data.md](docs/synthetic-app-data.md).
