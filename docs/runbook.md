# Ledgewise — Operations & Incident Response Runbook

This runbook defines operational procedures for the Ledgewise backend running on Amazon Web Services (AWS) in region `eu-north-1`.

---

## 1. System Architecture & Endpoints

| Component | Identifier / Endpoint | Details |
|---|---|---|
| **Staging API** | `https://le-e95b3d141ad84a90b20230631dd466b1.ecs.eu-north-1.on.aws` | ECS Express Mode (`0.25 vCPU, 1024 MiB`), autodeployed on push to `main` |
| **Production API** | `https://le-7d5436aa2972414badf377cf740eeab7.ecs.eu-north-1.on.aws` | ECS Express Mode (`0.25 vCPU, 1024 MiB`), deployed on `v*` tag with human approval |
| **Database** | `ledgewise-postgres.cpk0cuaewgp9.eu-north-1.rds.amazonaws.com:5432` | Private RDS PostgreSQL 16 (`db.t4g.micro`), `gp3` encrypted, `pgvector` enabled |
| **Object Storage** | `ledgewise-uploads-786197525179` | Private S3 bucket, AES256 encrypted, 30-day lifecycle expiration |
| **ECR Registry** | `786197525179.dkr.ecr.eu-north-1.amazonaws.com/ledgewise` | Immutable tag container registry |
| **Monitoring & Alarms** | `ledgewise-production-errors-alarm` | CloudWatch alarm delivering to SNS topic `ledgewise-alerts` (`buildwiththomas.dev@gmail.com`) |

---

## 2. What to Do When an Alarm Fires

### Alarm: `ledgewise-production-errors-alarm`
- **Trigger:** Production container logs an `ERROR`, `http.request.error`, or unhandled `HTTP 500` within a 60-second window.
- **Immediate Action:**
  1. Inspect the CloudWatch logs:
     ```powershell
     aws logs filter-log-events `
       --log-group-name "/ecs/ledgewise-production" `
       --filter-pattern '?\"ERROR\" ?\"http.request.error\" ?\"500\"' `
       --region eu-north-1 `
       --max-items 10
     ```
  2. Identify the failing endpoint, request ID, and stack trace.
  3. If the error was caused by a bad release, execute a **Rollback** (Section 3).
  4. Once resolved, reset the alarm state:
     ```powershell
     aws cloudwatch set-alarm-state --alarm-name "ledgewise-production-errors-alarm" --state-value OK --state-reason "Incident resolved" --region eu-north-1
     ```

### Alarm: `ledgewise-ecs-task-stopped`
- **Trigger:** An ECS Fargate task in `ledgewise-cluster` stopped unexpectedly with a non-zero exit code.
- **Immediate Action:**
  ```powershell
  aws ecs list-tasks --cluster ledgewise-cluster --desired-status STOPPED --region eu-north-1
  aws ecs describe-tasks --cluster ledgewise-cluster --tasks <TASK_ARN> --region eu-north-1 --query "tasks[0].stoppedReason"
  ```

---

## 3. Deployment & Rollback Procedures

### Normal Deployments
- **Staging:** Push/merge to `main`. GitHub Actions runs lint, tests, builds the Docker image, runs VPC database migrations, updates Staging, and executes `/health` smoke tests automatically.
- **Production:** Create and push a git tag (`git tag v0.X.Y && git push origin v0.X.Y`). Go to **GitHub Actions → Deploy to AWS**, click **Review deployments**, check **production**, and click **Approve and deploy**.

### Practiced Rollback Procedure (Zero Downtime, No Rebuilding)
If a release introduces a regression:
1. Open GitHub: `https://github.com/Thomasayanfeoluwa/AuditFlow/actions/workflows/deploy.yml`
2. Click **Run workflow**:
   - **Target environment:** Select `production` (or `staging`).
   - **ECR image tag / commit SHA:** Enter the previous known-good commit SHA or image tag (e.g., `1fd8fe4` or `bootstrap`).
3. Click **Run workflow**.
4. The workflow verifies the image exists in ECR, runs any schema adjustments, updates the ECS Express Mode service to that exact tag in ~90 seconds, and executes the `/health` smoke test.

---

## 4. Database Backup & Restore Procedure

### Daily Automated Backups
- RDS creates automated daily backups with 1-day retention (AWS Free Plan maximum).
- Point-in-time recovery is available for any second within the retention window.

### Manual Snapshot Before Breaking Changes
```powershell
aws rds create-db-snapshot `
  --db-instance-identifier "ledgewise-postgres" `
  --db-snapshot-identifier "ledgewise-pre-upgrade-$(Get-Date -Format 'yyyyMMdd-HHmm')" `
  --region eu-north-1
```

### Full Database Restore Drill
1. List available snapshots:
   ```powershell
   aws rds describe-db-snapshots --db-instance-identifier "ledgewise-postgres" --region eu-north-1 --query "DBSnapshots[].DBSnapshotIdentifier"
   ```
2. Restore to a new target instance:
   ```powershell
   aws rds restore-db-instance-from-db-snapshot `
     --db-instance-identifier "ledgewise-postgres-restored" `
     --db-snapshot-identifier "<SNAPSHOT_NAME>" `
     --db-instance-class db.t4g.micro `
     --db-subnet-group-name "ledgewise-db-subnets" `
     --vpc-security-group-ids "<RDS_SECURITY_GROUP_ID>" `
     --no-publicly-accessible `
     --region eu-north-1
   ```
3. Update the `DATABASE_URL` parameter in SSM Parameter Store (`/ledgewise/production/DATABASE_URL`) to point to the restored instance endpoint, then restart the ECS service.

---

## 5. Cost Control & Pausing Infrastructure

- **Active Costs:** ECS Express Mode, ALB, and RDS run 24/7 on AWS and consume ~$1.60–$1.90/day against AWS credits.
- **Pause Web Tier (Save ~$38/month, keep all database data intact):**
  In `infra/terraform.tfvars`, set `deploy_ecs_services = false` and run `terraform apply`. This destroys the ALB and ECS tasks while leaving RDS, S3, and SSM untouched.
- **Resume Web Tier:**
  In `infra/terraform.tfvars`, set `deploy_ecs_services = true` and run `terraform apply`.
- **Zero-Cost Teardown:**
  Run `terraform destroy` in `infra/` to tear down all AWS infrastructure and drop burn to $0.00. Re-running `terraform apply` restores everything in ~6 minutes.

---

## 6. MLOps: Weekly Drift Checks & Learning Loop (Phase 15)

### Weekly Scheduled Exam (`.github/workflows/weekly-eval.yml`)
- Runs every **Sunday at 06:00 UTC** (and on manual `workflow_dispatch`) against live models using `eval/baseline_r1_r2.json` (`max_silent_errors: 0`).
- Posts pass/fail, silent error count, safety catch rate, routing accuracy, and fallback triggers to Slack (`SLACK_WEBHOOK_URL`).

### When a Drift Alert Fires
1. **Fallback spike (`fallback_reasons` non-empty):** Check Groq / Gemini quotas and status pages; confirm `R14` is safely routing disagreements to human review rather than auto-approving.
2. **Accuracy drop or `silent_errors > 0`:** Download the workflow's `weekly-eval-results-*.json` artifact, inspect which documents changed behavior, and check if an upstream provider updated a model snapshot. Do not ship prompt or model changes until `--gate` passes again.

### Monthly Learning Loop
1. Export the most-corrected documents from `decisions` (`action = 'modify'` or edited on `'approve'`).
2. Redact all sensitive/personal details (keep synthetic/redacted text only).
3. Add a new entry to `eval/docs/`, `eval/labels/`, and `eval/cases.json` (like `learning_01.pdf`).
4. Improve prompts under `app/prompts/v1/` (or bump to `v2`) and verify both `ci.yml` (`--mode rules --gate`) and `weekly-eval.yml` (`--mode r1_r2 --gate`) pass.
