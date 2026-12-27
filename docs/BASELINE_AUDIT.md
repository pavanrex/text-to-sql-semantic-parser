# Phase 2 baseline audit

**2026-12-26 · PARTIAL · Ready to begin corrective work after review**

> Historical snapshot at `e19ca1b`. The findings and launch commands below refer to that checkout. For the release candidate, use the [current setup](../README.md#docker-quick-start) and [verification results](RELEASE_CHECKLIST.md).

The local UI submitted a real question and displayed SQL and rows. Four of six separate API requests matched independent SQLite queries. Two returned HTTP 500. A fresh frontend install and lint both failed, and pytest collected no tests. These issues prevent a reliable clean-checkout demo.

## 1. Repository

- Verified the working directory was the root of [pavanrex/text-to-sql-semantic-parser](https://github.com/pavanrex/text-to-sql-semantic-parser). Both fetch and push URLs for `origin` matched.
- Started on a clean `main` at the same commit as the local `origin/main` reference, `e19ca1b618ac1a0b366531aa68994ee86e084cde` (“Remove accidentally committed root node_modules”). Created and switched to `feature/engineering-upgrade` there.
- Changes for review are the root `.gitignore` and this report. No changes to application code, seed script, tests, Dockerfile, dependency manifests or tracked lockfiles. No commit, merge or push.
- The root ignore rules now cover local Python environments, caches, coverage, dependencies, build output, logs, environment files and SQLite files including sidecars. Existing rules and `frontend/.gitignore` remain in place. `.env.example` stays available for sanitized templates. Verified representative paths with `git check-ignore` and inspected ignored files.

## 2. Current architecture

`frontend/src/App.tsx` uses React state and fetch. Vite loads the React plugin without an API proxy. The client posts JSON to `http://127.0.0.1:8000/query`. FastAPI in `app/main.py` permits the browser origin `http://localhost:5173`.

`app/pipeline.py` reads table and column names through `app/schema/`, prompts Ollama through `app/llm/`, strips SQL fences and checks five keyword substrings in `app/validator/`, then calls SQLite through `app/executor/`. Both database modules resolve `data/database.db` from their source location. The seed script is in `data/`. The six scripts in `tests/` run on import. The root contains the Python requirements, Dockerfile, README and a separate npm manifest and lockfile.

## 3. Environment

| Component | Observed version | Verification |
| --- | --- | --- |
| Python | 3.12.2 | Windows host and project `.venv` |
| pip | 26.3 host, 24.0 virtual environment | Installed only into `.venv` |
| SQLite | 3.43.1 | Python runtime, integrity check passed |
| Git | 2.54.0.windows.1 | Local branch created |
| Node.js / npm | 24.11.1 / 11.6.2 | Used `npm.cmd` in PowerShell |
| Ollama | 0.40.26 | `ollama list`, local `/api/tags` and live generation succeeded |
| Docker CLI / Engine | 29.3.1 / 29.3.1 | Docker Desktop initially stopped, started and verified running |
| Docker Compose | v5.1.0 | Version checked only |

The only listed model was `phi3:latest` (ID `4f2222927938`, 2.2 GB, 3.8B, Q4_0). The application requests `phi3` from `http://localhost:11434/api/generate` with streaming off. No model download was needed.

## 4. Dependency installation

**Python.** Created `.venv` with `python -m venv .venv`. The offline installation could not resolve pytest. With package index access, `.\.venv\Scripts\python.exe -m pip install -r requirements.txt pytest httpx` succeeded. The four unpinned runtime requirements resolved to FastAPI 0.168.5, Uvicorn 0.58.0, Pydantic 2.14.4 and Requests 2.34.2. Added pytest 9.2.0 and HTTPX 0.29.0 locally. `pip check` found no broken requirements. All modules under `app` imported successfully.

**Frontend.** Both npm lockfiles use format 3. The outcome depended on whether npm could use the registry.

| Experiment | Result |
| --- | --- |
| `npm.cmd ci` in `frontend/` with npm configured offline | Exit 0, 237 packages. npm warned about unresolved `@emnapi/core` and `@emnapi/runtime` peers. Windows used the native Rolldown binding. |
| Same tracked frontend in an isolated directory, empty cache, registry available | Exit 1, `EUSAGE`. Missing `@emnapi/core@1.11.3` and `@emnapi/wasi-threads@1.2.3`. |
| `npm.cmd install` in that copy, then `npm.cmd ci` | Both succeeded. The lockfile diff added exactly those two entries. The subsequent build passed and lint still failed. |

The optional Rolldown WASM binding brings in `@napi-rs/wasm-runtime@1.1.4`, whose peer requirements include `@emnapi/core` and `@emnapi/runtime` at `^1.7.1`. The tracked lock has 1.9.2 copies nested under the WASM binding and `@emnapi/wasi-threads@1.2.1` at the top level. Online resolution added top-level `@emnapi/core@1.11.3` and its nested `@emnapi/wasi-threads@1.2.3`. Both tracked lockfiles retained their original SHA-256 hashes.

**Root npm files.** The root has no scripts or workspaces. Its only development dependencies are Tailwind 4.2.2, PostCSS and Autoprefixer in the lockfile. The frontend has its own PostCSS and Autoprefixer, Tailwind 3.4.3, content scanning for HTML and source files, and the three Tailwind CSS directives. It built and ran without a root install. Only the frontend configuration was needed for the observed workflow. The root pair was left intact.

## 5. Database

`data/database.db` was absent. Ran `data/setup_db.py` once with the virtual environment. Read the schema and rows using a read-only SQLite connection. `PRAGMA integrity_check` returned `ok`. Duplicate groups were counted across all non-ID columns.

| Table | Schema | Expected | Actual | Duplicate groups |
| --- | --- | ---: | ---: | ---: |
| users | id INTEGER PRIMARY KEY, name TEXT, country TEXT | 4 | 4 | 0 |
| orders | id INTEGER PRIMARY KEY, user_id INTEGER, amount REAL, date TEXT | 4 | 4 | 0 |
| products | id INTEGER PRIMARY KEY, name TEXT, price REAL | 3 | 3 | 0 |

The seed script guards table creation but always inserts the same rows. Rerunning it would append data with new IDs and reuse the original user IDs in orders. No reseeding was performed. The source database hash after testing matched its initial hash and the disposable copy.

## 6. Backend

Uvicorn served the existing FastAPI app at `127.0.0.1:8000`. The audit used byte-identical source and test copies with a disposable copy of the synthetic database. An external Python harness restricted SQLite connections to that copy, enabled query-only mode and enforced a read authorizer and execution limits. It observed model and cleaner return values for diagnostics. No guard rejected a query. These safeguards belong to the audit process only.

| Request | HTTP | Observed |
| --- | --- | --- |
| `GET /` | 200 | `{"message":"Text-to-SQL API is running"}` |
| `GET /docs` | 200 | HTML containing Swagger UI bootstrap |
| `GET /openapi.json` | 200 | Paths `/` and `/query`. Required string field `query`. Success response schema unspecified. |
| `OPTIONS /query` | 200 | Allowed POST and JSON content type from `http://localhost:5173` |
| `POST /query` with `{}` | 422 | Validation error identifying the missing `query` field |
| `POST /query` with `{"query":"Show all users from USA."}` and five other questions | 200 or 500 | Successful JSON contained `user_query`, `generated_sql` and `results` as row arrays. Both 500s returned plain text without an allow-origin header. |

## 7. Live Phi-3 checks

Each row records one sequential HTTP request, including inference, SQLite execution and response transfer. HTTPX used a 4-second connection timeout and 120-second read timeout for inference. No request timed out. No model, HTTP response or database result was mocked. These are development checks from one run. They do not establish accuracy or typical latency.

Expected rows came from independently written SQL against the original read-only database before inference. Comparison ignored row order and retained column order and duplicate rows. The names question asks for each qualifying user once. Product questions use complete product rows. SQL whitespace is normalized below. For failed responses, only the SQL-like portion observed on the server is shown. The model also emitted unrelated prose described below.

| # | Question | Generated SQL | HTTP | Time | Verdict |
| --- | --- | --- | ---: | ---: | --- |
| 1 | Show all users from USA. | `SELECT * FROM users WHERE country = 'USA';` | 200 | 10.924 s | Correct |
| 2 | Show all products. | `SELECT * FROM products;` | 200 | 2.581 s | Correct |
| 3 | How many users are there? | `SELECT COUNT(*) AS total_users FROM users;` followed by unrelated text | 500 | 22.795 s | Incorrect |
| 4 | What is the total amount of all orders? | `SELECT SUM(amount) FROM orders;` | 200 | 3.476 s | Correct |
| 5 | Show the names of users who have placed orders. | `SELECT DISTINCT name FROM users INNER JOIN orders ON users.id = orders.user_id;` | 200 | 4.064 s | Correct |
| 6 | Show products priced above 400. | `SELECT name, price FROM products WHERE price > 40 end.` followed by unrelated text | 500 | 22.697 s | Incorrect |

| # | Actual results or response body | Independently expected results |
| --- | --- | --- |
| 1 | `[[1,"Alice","USA"],[3,"Charlie","USA"]]` | `[[1,"Alice","USA"],[3,"Charlie","USA"]]` |
| 2 | `[[1,"Laptop",1000.0],[2,"Phone",500.0],[3,"Tablet",300.0]]` | `[[1,"Laptop",1000.0],[2,"Phone",500.0],[3,"Tablet",300.0]]` |
| 3 | `Internal Server Error` (no rows) | `[[4]]` |
| 4 | `[[750.5]]` | `[[750.5]]` |
| 5 | `[["Alice"],["Bob"],["Charlie"]]` | `[["Alice"],["Bob"],["Charlie"]]` |
| 6 | `Internal Server Error` (no rows) | `[[1,"Laptop",1000.0],[2,"Phone",500.0]]` |

- **3.** A second prompt about clinical trials followed the count statement. The cleaner retained it and validation accepted it. SQLite raised `ProgrammingError: You can only execute one statement at a time.`
- **6.** The model used 40, added `end.` and continued with another prompt about German and Austrian customers. SQLite raised `OperationalError: near "end": syntax error`.
- The other four requests had no errors. The cleaner removed SQL fences on questions 1 and 4.

Reference queries, in request order

```sql
SELECT id,name,country FROM users WHERE country='USA' ORDER BY id;
SELECT id,name,price FROM products ORDER BY id;
SELECT count(id) FROM users;
SELECT sum(amount) FROM orders;
SELECT name FROM users WHERE EXISTS (SELECT 1 FROM orders WHERE user_id=users.id) ORDER BY id;
SELECT id,name,price FROM products WHERE price>400 ORDER BY id;
```

## 8. Frontend

| Check | Result |
| --- | --- |
| `npm.cmd run build` | Passed with TypeScript 6.0.2 and Vite 8.0.8. Produced HTML, CSS and JS. Browserslist warned that its data was eight months old. |
| `npm.cmd run lint` | Exit 1, one error, zero warnings. `frontend/src/App.tsx:6:42` uses `useState<any[]>([])`, violating `@typescript-eslint/no-explicit-any`. |
| `npm.cmd run dev -- --host localhost --port 5173 --strictPort` | Started and returned HTTP 200. Vite initially hit `spawn EPERM` under restricted Windows process permissions. Both build and dev worked with normal permissions. |
| Browser submission | The styled UI rendered in Brave. Submitting “Show all users from USA.” changed the button to `Generating...` and then back to `Generate SQL`. The backend logged OPTIONS 200 and POST 200. |

The browser request was separate from the six API checks. It displayed `SELECT id, name FROM users WHERE country = 'USA';` and `[[1,"Alice"],[3,"Charlie"]]`. The user IDs matched the first request, but this generation omitted the country column. No visible error occurred on that submission.

## 9. Existing tests

Inspected every file in `tests/`. All six are manual, top-level print scripts with no assertions or pytest test functions. Ran them individually and through pytest 9.2.0 in the guarded copy, allowing 120 seconds per script and 240 seconds for pytest. All six individual runs exited 0.

| File | Type and dependencies | Observed output |
| --- | --- | --- |
| `test_db.py` | SQLite integration, seeded database | Four users |
| `test_executor.py` | Executor integration, seeded database | Alice and Charlie |
| `test_schema.py` | Schema integration, seeded database | Three tables and their columns |
| `test_validator.py` | Local cleanup and validation example | Removed fences, returned True |
| `test_generator.py` | Schema and live Ollama/Phi-3 integration | Fenced SELECT for USA users in the standalone run |
| `test_pipeline.py` | End-to-end Python pipeline, database and live Ollama/Phi-3 | USA query and two matching users |

**Pytest exit 5.** Discovered 0 test items, 0 passed, 0 failed, 0 collection errors. Importing the modules during collection executed their print statements, database calls and two live model calls. Script completion provides no automated regression guarantee.

## 10. Docker

Docker Desktop was initially unavailable on the `desktop-linux` context. Starting it made Engine 29.3.1 reachable. The image built successfully with the unchanged Dockerfile in an isolated context containing only the Dockerfile, `requirements.txt`, tracked `app/` Python files and `data/setup_db.py`. No working database, frontend, Git data, caches, credentials or environment files entered the context. The image remains local as `text-to-sql-audit:phase2-7bcc648c`.

- The Dockerfile uses `python:3.10-slim`, sets `/app`, copies the whole context, installs requirements with `pip install --no-cache-dir`, exposes 8000 and starts Uvicorn on `0.0.0.0:8000`. There is no `.dockerignore`. A normal root-context build would include local artifacts even when Git ignores them. Copying all files before dependency installation also invalidates that layer on source changes.
- The floating base and unpinned packages resolved to Python 3.10.22, FastAPI 0.162.5 and Uvicorn 0.54.0 in the image, differing from the host environment.
- Ran the image's Uvicorn command in a temporary read-only container with networking disabled and no host ports or mounts. An internal `GET /` returned 200 and the API message. Verified `/app/data/database.db` was absent. The container exited and was removed.
- No database initialization or persistent volume is configured. A clean deployment would need a seeded database. The hard-coded `localhost:11434` targets the container itself under normal isolation. The backend lacks a configurable endpoint for host Ollama. No image was published and no Compose configuration was added.

## 11. Confirmed defects

1. The cleaner and keyword filter admitted two malformed outputs. Both escaped as unhandled SQLite errors. The filter checks only `DROP`, `DELETE`, `UPDATE`, `INSERT` and `ALTER` substrings. The application opens writable connections and does not enforce a single read-only query. The executor closes connections only on the success path.
2. The Ollama call has no application timeout or HTTP status check. The client assumes JSON success without checking `response.ok`. Its catch handler reports a connection failure even for JSON parsing errors. The loading label changes while the button remains enabled.
3. Repeated initialization can duplicate the seed rows. The README's clone URL and directory also use the old `nl-to-sql-semantic-parser` name.
4. Clean online npm installation fails with the tracked lockfile. ESLint fails independently. Pytest executes live dependencies at collection and has no runnable assertions.
5. The Dockerfile lacks context exclusions, data provisioning and host Ollama configuration. Dependency resolution already differs across the two Python environments.

## 12. Unverified functionality

Containerized inference, persistent container data, frontend recovery from a 500, concurrent submissions and model outage handling were not exercised. Serving the Swagger HTML was verified without running its interactive operations. No production deployment, security certification, performance benchmark or general model accuracy claim follows from this audit.

## 13. Recommended next priorities

1. Enforce one read-only SQLite statement, restrict database access, bound execution and close connections on errors. Handle malformed model output without executing fragments.
2. Add bounded Ollama calls and structured API failures. Show actionable errors and prevent overlapping requests in the UI.
3. Add deterministic assertions with disposable database fixtures and separate opt-in live inference checks. Make database seeding repeatable.
4. Review the two lockfile additions, fix the lint error and verify a clean install and build in CI. Decide whether to retire the unused root npm files. Record compatible Python dependency versions.
5. Limit the Docker context, define how to supply seeded data and make the Ollama endpoint configurable. Correct setup documentation.

These are proposed follow-ups. Phase 3 has not started.

## Launch from the prepared checkout

Start in the repository root in two PowerShell terminals. The existing `.venv`, frontend dependencies, seeded synthetic database and installed Phi-3 are prerequisites. Do not rerun the seed script. If Ollama is stopped, run `ollama serve` in a separate terminal first.

**Terminal 1 — backend.** Confirm `phi3:latest` is listed. The following commands create a fresh disposable source and database copy under the ignored virtual environment. The read-only file attribute protects that copy against ordinary writes. This launch recipe does not install the audit harness's SQLite authorizer. Use only local synthetic data.

```powershell
ollama list
$demo = Join-Path .venv ([guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path "$demo\data" -Force | Out-Null
Copy-Item .\app $demo -Recurse -ErrorAction Stop
Copy-Item .\data\database.db "$demo\data" -ErrorAction Stop
(Get-Item "$demo\data\database.db").IsReadOnly = $true
.\.venv\Scripts\python.exe -B -m uvicorn app.main:app --app-dir $demo --host 127.0.0.1 --port 8000
```

**Terminal 2 — frontend**

```powershell
Set-Location frontend
npm.cmd run dev -- --host localhost --port 5173 --strictPort
```

Open [the UI](http://localhost:5173/) using the exact hostname shown for CORS. [API docs](http://127.0.0.1:8000/docs) are on the backend. Stop each server with Ctrl+C. Both audit servers were stopped after verification.
