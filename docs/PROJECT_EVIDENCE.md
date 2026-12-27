# Query Studio evidence inventory

This inventory separates what the code implements, what automated tests exercised and what happened when the application called a live model. [Release status](RELEASE_CHECKLIST.md) · [Reproduction commands](DEPLOYMENT.md#reproduce-the-checks)

## Implementation checked locally

| Area | Verified scope | Evidence |
| --- | --- | --- |
| Backend | Python 3.12, FastAPI, Pydantic, Requests, SQLGlot and SQLite. | [Runtime versions](../requirements.txt), [settings](../app/config.py), [app entry point](../app/main.py) |
| Browser | React, TypeScript, Vite and Tailwind CSS. Searchable schema, SQL copy, positional result rows, CSV export and per-request details. | [Package manifest](../frontend/package.json), [workspace](../frontend/src/App.tsx), [output](../frontend/src/Output.tsx), [screenshots](FRONTEND.md) |
| API | `GET /` identifies the service. `GET /health` checks liveness, `GET /ready` probes dependencies, `GET /schema` lists approved metadata and `POST /query` accepts one question. The Compose proxy exposes the last four under `/api`. | [Routes](../app/api.py), [contracts](../app/models.py), [response example and event](BACKEND_ARCHITECTURE.md#query), [Nginx](../frontend/nginx.conf) |
| Synthetic fixture | Five tables with 100 users, 6 categories, 50 products, 500 orders and 1,745 line items. Seed `202503` and fixed reference date 2025-12-31. | [DDL](../data/schema.sql), [seed](../data/seed.py), [verified row counts](DEPLOYMENT.md#observed-verification) |
| Generation | Local Ollama and Phi-3. The default `sqlite-v5` strategy combines business rules, schema-aware prompting, constrained JSON and at most one correction for selected SQL errors. | [Pipeline](../app/pipeline.py), [prompts](../app/llm/prompts.py), [output validation](../app/llm/structured.py), [provider](../app/llm/generator.py) |
| SQL controls | One structurally allowed statement. Approved tables, columns and functions. A fresh read-only URI, query-only mode, SQLite authorization and bounded execution. Defaults of 200 rows, 512 KiB of result data and a cooperative three-second SQL deadline. | [Validator](../app/validator/sql_validator.py), [policy](../app/sql_policy.py), [connection](../app/database.py), [executor](../app/executor/sql_executor.py) |

## Automated checks

| Local observation | How to inspect or repeat |
| --- | --- |
| 386 Python tests passed on Windows with Python 3.12.2. The suite uses temporary databases and blocks unexpected provider calls. | [Test fixtures](../tests/conftest.py), [backend suite](../tests/), [pinned test dependencies](../requirements-dev.txt) |
| Coverage.py with branch measurement reported 97.19% across `app/` and `data/`. There were 985 statements, 19 missed statements, 296 branches and 17 partial branches. | [Recorded commands and results](RELEASE_CHECKLIST.md#local-verification), [earlier Linux verification](DEPLOYMENT.md#observed-verification) |
| 13 frontend tests passed on installed Edge. Four cover contracts and formatting, nine cover the workspace with intercepted HTTP. ESLint, TypeScript and the Vite production build passed. | [Contract tests](../frontend/tests/contracts.spec.ts), [workspace tests](../frontend/tests/workspace.spec.ts), [test configuration](../frontend/playwright.config.ts) |
| Database correctness and SQL restrictions have separate tests, including 14 reference queries, independent authorization checks and execution limits. These are part of the backend count. | [Reference tests](../tests/test_reference_queries.py), [policy tests](../tests/test_sql_policy.py), [execution limits](../tests/test_execution_limits.py), [cross-layer checks](../tests/test_quality_review.py) |
| Offline benchmark replay reproduced the stored results with zero missing or interrupted observations. | [Freeze manifest](../evaluation/freeze.json), [reference checks](../evaluation/truth.py), [report](../evaluation/report.py) |

Coverage excludes the browser, external model and evaluation harness. The automated test count measures software behavior. The model's answer quality requires separate evidence.

## Live model observations

The [frozen dataset](../evaluation/cases.json) contains 42 answerable questions, four ambiguous requests and four unsupported requests. The two strategies produced **100 live benchmark observations**. This counts requests, including pre-inference decisions and failures. A correction can involve a second call.

| Outcome | `baseline-v1` | `sqlite-v5` |
| --- | ---: | ---: |
| Executed on answerable cases | 33/42 | 32/42 |
| Execution accuracy against references | 17/42 (40.48%) | 23/42 (54.76%) |
| Executed but incorrect | 16/33 | 9/32 |
| Correct clarifications | 0/4 | 1/4 |
| Correct refusals | 0/4 | 2/4 |
| Overall expected-outcome correctness | 17/50 (34%) | 26/50 (52%) |

The improvement in execution accuracy was **14.29 percentage points**, calculated from six additional matches divided by 42. The [protocol](../evaluation/results/protocol.json) records the model identity and settings. Compare [baseline observations](../evaluation/results/baseline-v1.json), [improved observations](../evaluation/results/sqlite-v5.json), [aggregate metrics](../evaluation/results/metrics.json), [case-level scores](../evaluation/results/comparison.csv) and [reviewed failures](../evaluation/results/failures.json).

The 17 [development examples](../development/cases.json) informed the approach. The improved strategy matched 12 of 13 answerable development examples. Their [results](AI_ENGINEERING.md#development-evaluation) are separate from the held-out measurements. This release review replayed the saved benchmark offline and left the generation strategy and observations unchanged.

## Recorded demonstration

A separate Edge session ran the [demo questions](DEMO_GUIDE.md#what-to-expect) through the local production UI, Nginx and FastAPI. The screen recording is a silent 1:52 MP4 distributed separately from the source archive. All three successful queries used one live `phi3` attempt, with no correction or truncation. The two 422 decisions were made by the [intent rules](../app/llm/intent.py) before model generation.

| Action | Observed browser outcome | Server time from response metadata |
| --- | --- | ---: |
| First customers | 200, three matching customer rows | 18,374.531 ms |
| Orders by status | 200, five matching groups. The downloaded CSV matched both column labels and all five rows. | 2,402.147 ms |
| Product category | 200, Laptop and Electronics under separate `name` labels | 3,796.167 ms |
| Revenue without a status scope | 422 `clarification_required` | No query metadata |
| Change order 9 | 422 `unsupported` | No query metadata |

These timings belong to this recording. The [earlier Docker observations](DEPLOYMENT.md#live-queries-through-the-production-ui) include the SQL, rows and a fourth filtering example. Neither demonstration contributes to benchmark accuracy.

## Deployment and automation

- **Docker Desktop on Windows, Linux amd64.** Both [images](DEPLOYMENT.md#architecture) previously passed uncached builds. The release review reused them, checked both services healthy, confirmed only `127.0.0.1:8080` was published and reached the host model through `host.docker.internal`. The [integration probe](../scripts/check_deployment.py) passed before and after the recording, including table counts, ordered content digest, proxy and write denial checks. The [deployment record](DEPLOYMENT.md#observed-verification) covers the earlier offline-provider and restart tests.
- **CI implemented, hosted result pending.** The [workflow](../.github/workflows/ci.yml) defines three Ubuntu jobs for pushes and pull requests with read-only contents permission. Its commands and actionlint were checked locally during deployment verification. No GitHub-hosted result is claimed.

## Limits of the evidence

One synthetic schema and one observation per strategy per question cannot establish general accuracy. Both strategies missed all five date questions. Authorized reads can still produce wrong answers. Anyone with API access can read approved rows. There is no authentication, row-level isolation, absolute inference deadline or hard process memory budget. Keep the demo on loopback. See [benchmark limitations](BENCHMARK_RESULTS.md) and [execution boundaries](SQL_SAFETY.md#remaining-limitations).
