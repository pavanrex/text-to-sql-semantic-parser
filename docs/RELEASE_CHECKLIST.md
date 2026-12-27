# Query Studio release checklist

**Local release candidate · Ready for independent review.** GitHub publication, hosted CI and a merge remain pending. This is a single-host portfolio demonstration for synthetic data.

## Scope and audit

- [x] Reviewed the backend, schema and generator, SQL policy, model pipeline, API and error contracts, evaluation, tests, UI, Docker images, Compose, workflow and documentation.
- [x] Verified the schema explorer, live question submission, generated SQL, results, CSV export, clarification and refusal paths.
- [x] Confirmed the application uses read-only SQLite access, independent authorization and bounded results. The synthetic schema and example questions are reproducible from source.
- [x] Removed four unreferenced Vite starter assets. Corrected older documentation about the SQL filter, correction behavior, error responses, setup and benchmark availability. The [baseline audit](BASELINE_AUDIT.md) remains a historical record.
- [x] Reviewed source, configuration, manifests, tests, screenshots and evaluation files for private material and accidental artifacts. The only environment template is [`.env.example`](../.env.example). Local databases, credentials, real environment files, dependencies, output directories, logs, caches and video are excluded from the release tree.

No application defect requiring a behavior change was found in this review. The frozen application, questions, scoring inputs and recorded evaluation are unchanged. The full live benchmark was not rerun.

## Local verification

Final Windows checks used Python 3.12.2, Node.js 24.11.1, installed Microsoft Edge and Docker Desktop with Linux containers. Install [development requirements](../requirements-dev.txt) and run `npm ci` in `frontend/` when starting from a fresh checkout.

| Check | Observed result |
| --- | --- |
| `python -m pip check` and offline dry run of the pinned development requirements | No broken requirements or pending installs |
| `python -m coverage run --branch --source=app,data -m pytest -q` | 386 passed |
| `python -m coverage report -m --precision=2` | 97.19% combined statement and branch coverage of `app/` and `data/` |
| `python -m evaluation.report --check` | Frozen inputs and stored exports verified. 100 observations, no missing or interrupted cases. |
| `npm ls --depth=0`, `npm run lint` and `npm run build` in `frontend/` | Dependencies resolved, ESLint passed and TypeScript plus Vite produced the production bundle |
| `npm test` in `frontend/` | 13 passed on Edge using intercepted API calls |
| `docker compose config --quiet` and `docker compose up --no-build -d --wait` | Valid configuration. Both existing images started healthy on the local project network. |
| [Integration probe](../scripts/check_deployment.py) before and after the demo | Database integrity, expected content, read-only controls, web bundle, proxy, schema and readiness passed |
| [Live demo](PROJECT_EVIDENCE.md#recorded-demonstration) | Three matching live SQL results, verified CSV, correct clarification and refusal, then clean Compose shutdown |
| Documentation and Git checks | Relative links, heading anchors, screenshots, external links, local endpoints and whitespace checked |

The [deployment record](DEPLOYMENT.md#observed-verification) covers earlier no-cache builds, clean Linux installations, Chromium tests, actionlint, provider outage and restart recovery. These checks used the same application and production inputs. This review reused the images to conserve disk space.

## Documentation

- [x] [README and startup](../README.md), [architecture diagrams](ARCHITECTURE.md), [API contract](BACKEND_ARCHITECTURE.md#api-contract) and [deployment guide](DEPLOYMENT.md)
- [x] [Database design](DATABASE_DESIGN.md), [SQL safety](SQL_SAFETY.md), [model engineering](AI_ENGINEERING.md) and [held-out evaluation](BENCHMARK_RESULTS.md)
- [x] [Frontend and screenshots](FRONTEND.md), [demo script](DEMO_GUIDE.md) and [evidence inventory](PROJECT_EVIDENCE.md)

## Commit and review snapshot

The local release commit on `feature/engineering-upgrade` is the commit that introduced this checklist. Its subject is `feat: deliver Query Studio full-stack Text-to-SQL application`. Resolve the exact identifier in the checkout with the following command.

```sh
git log -1 --diff-filter=A --format="%H %s" -- docs/RELEASE_CHECKLIST.md
```

The review artifact is `query-studio-release-review.zip`, created outside the repository with `git archive` from that commit. Its ZIP comment identifies the commit. It contains the committed tree without Git history, local database files or installed dependencies. The silent browser recording is separate. Reviewers can follow the [Docker quick start](../README.md#docker-quick-start) or reproduce the [offline checks](DEPLOYMENT.md#development-tests-and-ci).

## Limitations and next steps

The held-out comparison reached 23/42 correct SQL outcomes and 26/50 correct outcomes overall. Nine executed SQL answers were wrong, and neither strategy solved a date question. One synthetic database and one run per strategy per question limit generalization. Model latency, browser compatibility and host routing depend on the environment. There is no login or per-user access control.

- [ ] Complete independent review of the source snapshot. Address any blocking findings and repeat affected checks.
- [ ] After approval, push only the feature branch. No release changes have been pushed, merged into `main` or published as images.
- [ ] Inspect all three [GitHub Actions jobs](../.github/workflows/ci.yml) on the exact revision. Hosted status is pending.
- [ ] Review the pull request and decide separately on merge, tagging and release publication. No public deployment or GitHub release has been created.
