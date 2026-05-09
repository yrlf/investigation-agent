# PROGRESS

**Goal:** Enterprise-grade RCA agent on AWS — full system-design-syllabus coverage (HA, async, observability, security, IaC, CI/CD, multi-tenancy).
**Stack:** LangGraph + FastAPI + Bedrock + ECS Fargate (web + worker) + RDS Postgres + DynamoDB + ElastiCache Redis + Cognito + SQS + AWS CDK.
**Started:** 2026-05-10

## Scope philosophy

Build the enterprise architecture **completely in code + IaC** — CDK stack covers every component, every Protocol boundary is exercised. **Selectively deploy** — `cdk deploy` for demo windows, `cdk destroy` to stop billing. The artifact is the GitHub repo + CDK + working URL during demos, not 24/7 production uptime.

- All components written and tested locally / against LocalStack
- Staging deploys for end-to-end + load test
- Prod deploys timed to demo / interview windows
- AWS Budget alert + cost anomaly detection always on

## Phases

### Epic 1 — Foundation
- [x] **P1: S3 datasource** — `OpenRCADataSource` via `fsspec`; `moto`-based S3 tests. _(Done 2026-05-10)_
- [ ] **P2: VPC + networking** — Multi-AZ VPC, public/private subnets, NAT Gateway × 2 AZ, VPC Endpoints (Bedrock / S3 / ECR / Logs / Secrets / SQS / KMS / DDB), Security Groups, NACLs.

### Epic 2 — Data layer
- [ ] **P3: Persistence** — RDS Postgres Multi-AZ (users, audit, tenants) + Alembic migrations; DynamoDB table for LangGraph checkpoints + idempotency tokens.
- [ ] **P4: Caching** — ElastiCache Redis Multi-AZ; LLM response cache (semantic key); rate-limit token bucket; hot session cache.

### Epic 3 — Security
- [ ] **P5: Auth + secrets** — Cognito User Pool + OIDC + MFA; FastAPI JWT-validation dependency; Secrets Manager + automatic rotation; KMS encryption at-rest for RDS/S3/DDB/Secrets; WAF rules (rate limit, OWASP Top 10).
- [ ] **P6: Multi-tenancy + RBAC** — Tenant ID partition in DDB, row-level filter in RDS, application-level RBAC, audit trail per tenant.

### Epic 4 — Async architecture
- [ ] **P7: SQS + worker tier** — SQS queue + DLQ + visibility timeout; ECS Fargate worker tier (auto-scale on queue depth); idempotency-token check; retry + exponential backoff; PyBreaker circuit breaker for Bedrock.

### Epic 5 — Observability
- [ ] **P8: Three pillars + LLM trace** — OpenTelemetry → X-Ray distributed tracing; Langfuse self-hosted for LLM token/cost/quality; structured JSON logs to CloudWatch; CloudWatch Metrics + EMF custom dimensions; alarms → SNS → email/PagerDuty; SLI/SLO composite alarms + dashboard.

### Epic 6 — Operations
- [ ] **P9: AWS CDK assembly** — Python CDK stack assembling P2-P8; multi-environment configs (dev / staging / prod) via CDK context; `cdk synth` validates locally; LocalStack offline dry-run.
- [ ] **P10: CI/CD pipeline** — GitHub Actions: build + test + Trivy/Snyk scan + push ECR; CDK diff on PR; CDK deploy on merge; CodeDeploy blue/green for ECS; smoke test + automatic rollback on alarm.
- [ ] **P11: Reliability + DR** — RDS PITR; S3 versioning + Cross-Region Replication; runbooks; chaos test (kill task, simulate AZ outage).

### Epic 7 — Quality
- [ ] **P12: Continuous OpenRCA eval** — `scripts/evaluate.py` in CI on every merge; accuracy regression detection; component-accuracy badge in README.

### Bonus (time permitting)
- [ ] **B1: EventBridge** — cross-service events (deploy, alert, audit fan-out).
- [ ] **B2: Frontend rewrite** — React + TS + shadcn/ui replacing vanilla HTML.
- [ ] **B3: gRPC option** — web → worker via gRPC for sync-low-latency path alongside SQS.

## System-design-syllabus coverage (self-check)

| Topic | Covered by | Phase |
|---|---|---|
| Load balancing (L7) | ALB cross-AZ | P9 |
| HA / Multi-AZ | ECS × 2 AZ, RDS Multi-AZ, Redis Multi-AZ | P2 / P3 / P4 / P9 |
| Auto-scaling | ECS service scaling on CPU + queue depth | P7 / P9 |
| AuthN | Cognito User Pool + OIDC + MFA | P5 |
| AuthZ | IAM Task Role + app RBAC + tenant filter | P5 / P6 |
| Caching | ElastiCache Redis + CloudFront edge | P4 / P9 |
| Rate limiting | Redis token bucket + WAF rate rules | P4 / P5 |
| Async / queue | SQS + DLQ + worker tier | P7 |
| Idempotency | Idempotency token in DDB | P7 |
| Retry / circuit breaker | Tenacity + PyBreaker | P7 |
| Distributed tracing | X-Ray + Langfuse | P8 |
| Logging | CloudWatch structured JSON | P8 |
| Metrics | CloudWatch Metrics + EMF | P8 |
| Alerting | CloudWatch Alarms → SNS | P8 |
| SLI / SLO | Composite alarms + dashboard | P8 |
| RDBMS | RDS Postgres Multi-AZ + Alembic | P3 |
| NoSQL / KV | DynamoDB | P3 |
| Object storage | S3 + versioning + CRR + KMS | P3 / P11 |
| CDN | CloudFront | P9 |
| Secrets management | Secrets Manager + rotation + KMS | P5 |
| Encryption (rest + transit) | KMS + ACM TLS | P5 / P9 |
| Network isolation | VPC, subnets, SG, NACLs | P2 |
| WAF / DDoS | WAF + Shield Standard | P5 |
| CI / CD | GitHub Actions + CDK + CodeDeploy blue/green | P10 |
| IaC | AWS CDK Python | P9 |
| DB migration | Alembic | P3 |
| Audit logging | RDS append-only table + CloudTrail | P5 / P11 |
| Backup / DR | RDS PITR + S3 CRR + runbook | P11 |
| Multi-tenancy | Tenant partition + row filter | P6 |
| Event-driven | EventBridge | B1 |
| Continuous eval | OpenRCA accuracy in CI | P12 |

## Current focus

**P2 next** — VPC + networking foundation. Starting `infra/` CDK package: VPC construct (10.0.0.0/16, 2 AZs), subnets, NAT Gateway × 2, Security Groups, VPC Endpoints. `cdk synth` validates; deploy waits for Epic-2/3 to be ready (no point standing up empty network).

## Decisions log

- **2026-05-10** — Picked AWS over GCP/PaaS; user is AWS SDE; project already wires Bedrock provider.
- **2026-05-10** — Use `fsspec` (not custom S3 subclass / not cloudpathlib) — single code path for local + `s3://` + `gs://`, streaming reads avoid the cache-and-download tax cloudpathlib charges per file.
- **2026-05-10** — OpenRCA *code* is MIT, but the *dataset* is on Google Drive without explicit redistribution terms. Strategy: host privately on personal S3 (own IAM only, no public-read), reference original Google Drive in docs.
- **2026-05-10** — Tests use `ThreadedMotoServer`, not `@mock_aws` decorator. `s3fs` is async (aiobotocore); decorator-mode mock is sync-only and breaks with `TypeError: object bytes can't be used in 'await' expression`.
- **2026-05-10** — `OpenRCADataSource(dataset_root=...)` accepts `Path | str`; factory passes raw env-var string so `s3://` URIs aren't mangled by `Path()`.
- **2026-05-10** — **Scope expansion**: initial 5-phase plan was tuned to "personal demo + cost-friendly". User explicitly required mimicking enterprise scale, no system-design-interview component omitted. New scope: 12 phases + 3 bonus, full syllabus coverage. Deploy strategy: code + IaC always complete, cloud spend gated to demo windows.
- **2026-05-10** — **GitHub remote**: published to `git@github.com:yrlf/investigation-agent.git` (private). Push uses WSL SSH key (already trusted by GitHub). Started private to keep room before P5 (auth) lands; flip with `gh repo edit yrlf/investigation-agent --visibility public --accept-visibility-change-consequences` when ready.

## Open questions / blockers

- **Time commitment** — weekends-only vs full-time sets pace.
- **Cognito vs hand-rolled JWT** — Cognito is the realistic enterprise choice (matches AWS-native story); confirm worth the setup overhead.

## Done

### P1 — S3 datasource (2026-05-10)

- `src/datasources/openrca.py` rewritten to use `fsspec`. Same Protocol surface, but the same code now drives local + `s3://` + `gs://` backends.
- `src/datasources/factory.py` no longer wraps `OPENRCA_DATA_ROOT` in `Path()`, so URIs survive intact.
- `tests/test_datasources_openrca_s3.py` — 6 new tests exercising the same query API against a `ThreadedMotoServer`-backed bucket.
- `requirements.txt` — added `fsspec>=2024.6`, `s3fs>=2024.6`.
- `requirements-dev.txt` — added `moto[s3,server]>=5`.
- `README.md` + `.env.example` updated with `s3://` usage and `AWS_ENDPOINT_URL_S3` for LocalStack/MinIO.

Verification: `pytest tests/ -v` → **30 passed** (8 existing OpenRCA + 6 new S3 + 16 unrelated; zero regressions).
