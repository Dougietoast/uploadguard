# UploadGuard — Automated File Validation for Amazon S3

**IT 3200 Cloud Computing — Final Project** · Douglas Casasayas · Fall 2026

UploadGuard checks every file uploaded to an S3 bucket **automatically, within seconds**. It fingerprints the file (SHA-256), confirms the file really is what its extension claims, blocks dangerous types, catches duplicates, and files the result into `clean/`, `quarantine/` or `duplicates/` with a JSON report for each file.

Everything is built with **Terraform**, deployed by **GitHub Actions** using **keyless OIDC login**, and runs with **least-privilege IAM roles**.

---

## 1. The problem

Organizations accept uploaded files constantly: invoices, résumés, data exports, form attachments. Uploads are a classic attack path ([OWASP: Unrestricted File Upload](https://owasp.org/www-community/vulnerabilities/Unrestricted_File_Upload)), and they cause everyday problems too:

| Problem | Example | How UploadGuard handles it |
|---|---|---|
| Disguised programs | `invoice.pdf` that is really a Windows `.exe` | Reads the file's real header bytes ("magic bytes") instead of trusting the name → **quarantine** |
| Dangerous file types | `.exe`, `.ps1`, `.bat`, `.js` | Extension block-list plus an allow-list → **quarantine** |
| Corrupt or junk data | Broken JSON, binary data in a `.txt`, empty files | Format checks → **quarantine** |
| Oversized uploads | A 2 GB file in a form meant for PDFs | Size limit, checked *before* downloading → **quarantine** |
| Duplicate storage | The same report uploaded five times | SHA-256 lookup in DynamoDB → **duplicates** |
| No audit trail | "Who uploaded that, and was it checked?" | JSON report per file + structured CloudWatch logs |

> **Real-world note:** AWS sells a managed malware scanner for S3 (GuardDuty Malware Protection for S3). UploadGuard is the **policy layer** malware scanners don't cover: allowed types, spoofing, integrity, duplicates and reporting. In production you'd run both.

---

## 2. Cloud provider and services

**Provider: Amazon Web Services (AWS)**, region `us-west-2`.

| Service | What it does in this project |
|---|---|
| **Amazon S3** | `incoming` bucket receives uploads; `processed` bucket stores sorted results and reports; a third bucket stores Terraform state |
| **AWS Lambda** (Python 3.13) | Runs the validator automatically when a file arrives (serverless: no servers to manage, $0 when idle) |
| **Amazon DynamoDB** | Stores each clean file's SHA-256 fingerprint for duplicate detection |
| **Amazon CloudWatch Logs** | Structured JSON log line for every file processed, plus errors |
| **AWS IAM** | Least-privilege role for Lambda; OIDC identity provider + scoped deploy role for GitHub Actions |
| **Terraform** | Provisions 100% of the infrastructure (2 stacks + 1 reusable module) |
| **GitHub Actions** | CI/CD: lint → test → security scans → deploy → end-to-end test |

---

## 3. Architecture

```mermaid
flowchart LR
    U([User / app]) -- "upload file" --> IN

    subgraph APP ["AWS · UploadGuard app (all built by Terraform)"]
      IN[("S3: incoming")] -- "ObjectCreated<br/>event" --> L["Lambda<br/>uploadguard-validator<br/>(Python 3.13)"]
      L -- "SHA-256 lookup<br/>(conditional write)" --> DB[("DynamoDB<br/>file-hashes")]
      L -- "copy file +<br/>JSON report" --> OUT[("S3: processed<br/>clean/ · quarantine/<br/>duplicates/ · reports/")]
      L -. "structured logs" .-> CW["CloudWatch Logs"]
    end

    subgraph CICD ["CI/CD"]
      GH["GitHub Actions"] -- "OIDC token<br/>(no stored keys)" --> STS["AWS STS"]
      STS -- "temporary credentials<br/>(deploy role)" --> TF["terraform apply"]
      TF <--> ST[("S3: Terraform state<br/>versioned + locked")]
    end

    TF -. "creates / updates" .-> APP
```

**How a file flows through the system**

1. A file is uploaded to the **incoming** bucket.
2. S3 emits an `ObjectCreated` event, which invokes the **Lambda function**.
3. The function checks the size from the event. If it's over the limit, the file is quarantined **without downloading it**. Otherwise it downloads the file and runs the checks in [`src/validator.py`](src/validator.py).
4. If the file passed, the function tries to save its SHA-256 in **DynamoDB** with a *conditional write* ("only if this hash isn't already there"). If the hash already exists, the file is a **duplicate**.
5. The file is copied (server-side) to `clean/`, `quarantine/` or `duplicates/` in the **processed** bucket. A JSON report is written to `reports/`, and only then is the original deleted, so a failure never loses a file.
6. Every decision is logged as one JSON line in **CloudWatch Logs**.

**Design decisions**

- **Two buckets instead of one.** Writing results back to the bucket that triggers the function can cause an infinite loop. Separate buckets remove that risk and allow tighter permissions (read/delete on one, write-only on the other).
- **Validation logic has no AWS code** (`validator.py`), so it can be unit-tested in milliseconds. The AWS wiring lives in `lambda_function.py`.
- **Conditional write for duplicates.** One atomic DynamoDB call means two simultaneous uploads of the same file can't both be marked "first". The handler also treats "same name + same content" as a retry rather than a duplicate, so Lambda's automatic retries are safe.

---

## 4. Repository layout

```
uploadguard/
├── src/                      # Lambda code (this folder is zipped and deployed)
│   ├── validator.py          #   pure validation logic - no AWS
│   └── lambda_function.py    #   S3 event handler: download, check, file, report
├── tests/                    # pytest: unit tests + mocked-AWS integration tests
├── scripts/
│   ├── smoke_test.py         # end-to-end test against the real deployment
│   └── aws-env.sh            # gives Terraform your `aws login` session
├── terraform/
│   ├── modules/secure-bucket # reusable module: private, encrypted, HTTPS-only bucket
│   ├── bootstrap/            # run once: state bucket, GitHub OIDC, deploy role
│   └── infra/                # the app: buckets, Lambda, DynamoDB, IAM, logs, trigger
├── .github/workflows/pipeline.yml
├── .checkov.yaml             # security-scan settings (with reasons for each exception)
├── samples/                  # demo files with expected results
└── docs/screenshots/
```

---

## 5. Prerequisites and installation

Developed in WSL2 Ubuntu. You need:

| Tool | Check | Purpose |
|---|---|---|
| AWS account + AWS CLI v2 | `aws --version` | Deploy target; `aws login` for your own session |
| Terraform ≥ 1.10 | `terraform version` | Infrastructure as Code (1.10+ needed for S3-native state locking) |
| Python 3.12+ with venv | `python3 --version` | Run tests locally |
| Git + GitHub CLI | `gh auth status` | Repo, pipeline variables |

```bash
# Python virtual environment for tests
sudo apt install -y python3-venv
```
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

---

## 6. Configure and deploy (overview)

Deployment happens in two stages:

1. **Bootstrap (once, from your machine).** Creates what the pipeline needs before it can run itself: the state bucket, the GitHub OIDC trust, and the deploy role.
2. **Everything else (automatic).** Push to `main`. GitHub Actions logs in to AWS through OIDC and runs `terraform apply` on `terraform/infra`.

Configuration lives in Terraform variables (all have defaults):

| Variable | Default | Where |
|---|---|---|
| `aws_region` | `us-west-2` | both stacks |
| `project_name` | `uploadguard` | both stacks (must match) |
| `max_file_size_mb` | `10` | infra |
| `log_retention_days` | `14` | infra |
| `github_owner` / `github_repo` / `github_branch` | `Dougietoast` / `uploadguard` / `main` | bootstrap |

The pipeline reads three **GitHub repository variables**: `AWS_REGION`, `AWS_ROLE_ARN` and `TF_STATE_BUCKET`. None of them is a secret, and there are **no stored AWS keys anywhere**.

---

## 7. Terraform deployment

### Step 1 — Bootstrap (one time)

```bash
source scripts/aws-env.sh          # hands your `aws login` session to Terraform
cd terraform/bootstrap
terraform init
terraform plan
terraform apply
terraform output github_setup_commands   # prints the 3 `gh variable set` commands
```

### Step 2 — Give GitHub its settings

Run the three commands printed above from the repo folder, for example:

```bash
gh variable set AWS_REGION      --body "us-west-2"
gh variable set AWS_ROLE_ARN    --body "arn:aws:iam::<account-id>:role/uploadguard-github-deploy"
gh variable set TF_STATE_BUCKET --body "uploadguard-tfstate-<account-id>"
```

### Step 3 — Deploy

```bash
git push origin main     # the pipeline runs terraform plan + apply
```

### (Optional) Run the infra stack locally

Local runs and the pipeline share the same remote state, so they always agree:

```bash
cd terraform/infra
terraform init -backend-config="bucket=$(terraform -chdir=../bootstrap output -raw state_bucket)" \
               -backend-config="region=us-west-2"
terraform plan
terraform output
```

**What Terraform builds:** bootstrap creates 9 resources; infra creates 18 (2 buckets with their security settings from the `secure-bucket` module, DynamoDB, Lambda, IAM role + policy, log group, invoke permission and S3 trigger).

**State management:** infra state is stored in a **versioned, encrypted, private S3 bucket** with **S3-native locking** (`use_lockfile = true`), so two deploys can't corrupt it.

---

## 8. Identity management and permissions

There are three identities. **None of them uses long-term access keys.**

| Identity | Type | Used by | Can do |
|---|---|---|---|
| `uploadguard-app-validator` | IAM role (Lambda execution role) | The Lambda function | Exactly what the code needs (below) |
| `uploadguard-github-deploy` | IAM role, trusted through **OIDC** | GitHub Actions | Manage *only* resources named `uploadguard-*` |
| Your own login | `aws login` (temporary session) | You, for bootstrap only | Admin on your account (one-time setup) |

### Lambda role — least privilege

From [`terraform/infra/iam.tf`](terraform/infra/iam.tf):

| Permission | Resource | Why |
|---|---|---|
| `s3:GetObject`, `s3:DeleteObject` | `incoming` bucket objects only | read the upload, remove it after filing |
| `s3:PutObject` | `processed` bucket objects only | write results and reports |
| `dynamodb:GetItem`, `dynamodb:PutItem` | the one hash table | duplicate lookups |
| `logs:CreateLogStream`, `logs:PutLogEvents` | its own log group | logging |

It **cannot** list buckets, read the processed bucket, delete results, scan the table, or create log groups. The usual `AWSLambdaBasicExecutionRole` managed policy isn't used, because it allows creating log groups anywhere.

### GitHub deploy role — scoped, keyless

**Trust policy** (who can use it): only tokens from GitHub's OIDC provider, issued for AWS STS (`aud`), from **this repository's `main` branch** (`sub`). Forks, other repos and other branches are rejected.

**Permissions policy** (what it can do): a custom policy in [`terraform/bootstrap/main.tf`](terraform/bootstrap/main.tf). Every statement is limited by resource name:

- Terraform state: objects under `uploadguard/` in the state bucket only
- S3: the two app buckets by exact name
- Lambda / DynamoDB / CloudWatch Logs: resources named `uploadguard-*` in this account and region
- IAM: only roles named `uploadguard-app-*`. The deploy role (`uploadguard-github-deploy`) does **not** match that pattern, so it **can't edit its own permissions**.
- `iam:PassRole` only to `lambda.amazonaws.com`

> **Known limitation (honest):** the deploy role can write the policy of `uploadguard-app-*` roles. A production setup would add an IAM *permissions boundary* to cap what those roles could ever be given.

---

## 9. Testing

| Level | What | Where it runs |
|---|---|---|
| **Unit tests** (22) | Every validation rule: valid types, spoofing, blocked/unknown extensions, empty, oversize, broken JSON, non-UTF-8, hash correctness | Local + pipeline |
| **Integration tests** (7) | The real handler against mocked S3 + DynamoDB (moto): file moved, original deleted, report written, hash stored, duplicate detection, retry safety, URL-encoded keys | Local + pipeline |
| **Static checks** | ruff lint, `terraform fmt` / `validate`, checkov, gitleaks | Pipeline |
| **End-to-end smoke test** | Uploads 3 files to the **real** deployment and confirms each lands in `clean/`, `quarantine/` and `duplicates/` | Pipeline, after every deploy |

```bash
source .venv/bin/activate
pytest                                     # 29 tests, ~3 seconds, no AWS needed
ruff check src tests scripts

# End-to-end against the deployed system (needs your AWS session)
source scripts/aws-env.sh
python scripts/smoke_test.py --incoming <incoming-bucket> --processed <processed-bucket>
```

Manual demo with the files in [`samples/`](samples/) (expected results in its README):

```bash
aws s3 cp samples/ s3://<incoming-bucket>/demo/ --recursive --exclude README.md
aws s3 ls s3://<processed-bucket>/ --recursive
```

---

## 10. CI/CD pipeline

File: [`.github/workflows/pipeline.yml`](.github/workflows/pipeline.yml)

```mermaid
flowchart LR
    P["push / PR / manual"] --> T["test<br/>ruff + pytest"]
    P --> C["terraform-check<br/>fmt + validate"]
    P --> S["security<br/>gitleaks + checkov"]
    T & C & S --> D{"main branch<br/>and not a PR?"}
    D -- yes --> DEP["deploy<br/>OIDC login → plan → apply → smoke test"]
    D -- no --> X["stop (checks only)"]
```

| Job | Runs on | Does |
|---|---|---|
| `test` | every push / PR | Lint with ruff, run all 29 pytest tests |
| `terraform-check` | every push / PR | `terraform fmt -check`, `validate` both stacks |
| `security` | every push / PR | gitleaks scans **full git history** for secrets; checkov scans Terraform for misconfigurations |
| `deploy` | push to `main` or manual run, **only if all three pass** | OIDC login → `terraform plan -out` → `apply` that exact plan → end-to-end smoke test |

**Trigger controls**

- Pull requests run checks but **never deploy** (and can't get AWS credentials, because of the trust policy).
- Documentation-only commits (`*.md`, `docs/`) don't trigger a deploy.
- A `concurrency` group stops two deploys from overlapping; Terraform's state lock is a second safety net.
- Default workflow permission is read-only; only `deploy` gets `id-token: write`.
- A **failing test blocks the deploy.** See the screenshot showing a deliberately broken commit being stopped.

---

## 11. Security practices

| Area | Practice |
|---|---|
| Credentials | **No stored AWS keys anywhere.** GitHub uses OIDC → temporary STS credentials (~1 hour). Lambda uses its role. Locally, `aws login` sessions. |
| Secret scanning | gitleaks scans all commits in the pipeline; `.gitignore` excludes state files, `.tfvars`, `.env`, keys |
| Least privilege | Custom, resource-scoped policies for both roles (Section 8) |
| Storage | All buckets: **public access fully blocked**, **AES-256 encryption at rest**, **HTTPS-only bucket policy** (encryption in transit), lifecycle cleanup |
| Data protection | Versioning on processed + state buckets; DynamoDB point-in-time recovery |
| Infra scanning | checkov: 140 checks pass. Every exception is listed with its reason in [`.checkov.yaml`](.checkov.yaml) |
| Safe failure | The original file is deleted only after its copy and report succeed; errors are logged and Lambda retries |
| Limits | Max file size (no download for oversize files), 30 s timeout, 14-day log retention |

---

## 12. Screenshots

> Screenshots are in [`docs/screenshots/`](docs/screenshots/).

### Tests pass locally
![Unit tests](docs/screenshots/01-unit-tests.png)

### Terraform bootstrap
![Bootstrap apply](docs/screenshots/02-bootstrap-apply.png)

### Deploy role: trust policy (OIDC, main branch only)
![Deploy role trust](docs/screenshots/03-deploy-role-trust.png)

### Deploy role: scoped permissions
![Deploy role permissions](docs/screenshots/04-deploy-role-permissions.png)

### Pipeline: all jobs green
![Pipeline success](docs/screenshots/05-pipeline-success.png)

### Pipeline: end-to-end smoke test after deploy
![Smoke test](docs/screenshots/06-pipeline-smoke-test.png)

### Deployed resources (Lambda with its S3 trigger)
![AWS resources](docs/screenshots/07-aws-resources.png)

### Lambda role: least-privilege policy
![Lambda role](docs/screenshots/08-lambda-role-policy.png)

### Lambda invoke policy: only the incoming bucket, in this account, can trigger it
![Lambda invoke policy](docs/screenshots/08b-lambda-invoke-policy.png)

### Results sorted in the processed bucket
![Processed bucket](docs/screenshots/09-processed-bucket.png)

### Quarantine report for the disguised "invoice.pdf"
![Quarantine report](docs/screenshots/10-quarantine-report.png)

### CloudWatch logs
![CloudWatch logs](docs/screenshots/11-cloudwatch-logs.png)

### DynamoDB fingerprint table
![DynamoDB hashes](docs/screenshots/12-dynamodb-hashes.png)

### Pipeline blocks a broken commit
![Pipeline blocked](docs/screenshots/13-pipeline-blocked.png)

---

## 13. Cost and cleanup

At class-project volume, every service stays within the AWS free tier or costs pennies: Lambda, DynamoDB on-demand, S3 for a few KB of files, and CloudWatch with 14-day retention. There are no always-on servers.

To tear down (from your machine):

```bash
source scripts/aws-env.sh
cd terraform/infra && terraform destroy        # app resources
cd ../bootstrap   && terraform destroy         # state bucket, OIDC trust, deploy role
```

Destroy **infra first**: its state lives in the bootstrap bucket.

## 14. Future improvements

- Bootstrap was run as the account root user; a production setup would use an **IAM Identity Center admin user with MFA**
- Pair with **GuardDuty Malware Protection for S3** for actual malware signatures
- **Permissions boundary** on app roles created by the pipeline
- Run Lambda in a **VPC with S3/DynamoDB gateway endpoints** (private network path)
- **SNS email alert** when a file is quarantined
- Pin GitHub Actions to commit SHAs (supply-chain hardening)
