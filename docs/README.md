# Docs

Design decisions and records that span more than one folder. How to run each part is in its own
README (start at the [root README](../README.md)).

| Doc | What it covers |
|---|---|
| [accounts-and-clinics.md](accounts-and-clinics.md) | Email-code sign-in, roles, clinics, care teams and who can see which patient |
| [free-accounts.md](free-accounts.md) | Sign-up without a clinician: self-check, starter plan, heuristic-only coaching |
| [synthetic-app-data.md](synthetic-app-data.md) | Every generated person, plan and camera session, and what each is used for |
| [cloud-pipeline-decisions.md](cloud-pipeline-decisions.md) | Why the cloud data pipeline is built the way it is |
| [cloud-training-results.md](cloud-training-results.md) | First cloud training runs: reproducibility and the gate rejecting a worse model |
| [backend-refactor-plan.md](backend-refactor-plan.md) | What moved in the backend refactor and what stayed fixed |
| [experiments/](experiments/) | Dated model experiments: synthetic faults, body-point faults, stance and arm inputs |
| [frontend/](frontend/) | How each part of the web app behaves (camera exercise, live feedback, sign-in, clinician screens, …) |

Infrastructure: [infra/README.md](../infra/README.md). Data and schemas:
[data_pipeline/README.md](../data_pipeline/README.md), [data_pipeline/diagrams/README.md](../data_pipeline/diagrams/README.md).
