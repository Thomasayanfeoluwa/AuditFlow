# Pending workflows — DO NOT MOVE UNTIL THE PHASE ARRIVES

Placeholders for future phases. None can run — GitHub Actions ignores
subfolders of `.github/workflows/`. Each file will be written fresh
(or completed) when its phase arrives. `deploy.yml` already has content;
the other three are empty placeholders.

Move a file up one level (`git mv _pending/<file> <file>`) when its phase
arrives, then fill in the real content.

| File | Activate in phase | Prerequisite |
|---|---|---|
| `frontend-ci.yml` | **Phase 8** — frontend screens exist in `frontend/` | `frontend/package.json` committed |
| `deploy.yml` | **Phase 14** — AWS deploys to ECS Express Mode | AWS account, ECR repo, IAM OIDC role, SSM secrets, `.env` ready |
| `deploy-modal.yml` | **Phase 14C** — Modal second deployment | Modal account, Neon database, Modal Secrets configured |
| `weekly-eval.yml` | **Phase 15** — MLOps weekly exam run | LangFuse workspace, Slack webhook |

Each file's `on:` trigger fires only after it moves up. While in `_pending/`,
running them is impossible — GitHub does not scan this folder.