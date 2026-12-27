# Deploy Query Studio locally

Use Docker Desktop with Linux containers, Docker Compose with `up --wait` support, and a running host Ollama instance. The two images contain the production browser client, the Python API and a synthetic database. The model stays on the host. The first build needs network access to the container and package registries.

## Quick start

From the repository root, check `docker version`, `docker compose version` and `ollama list`. The verified model was `phi3:latest`. If it is missing, fetch it once on the host with `ollama pull phi3`.

```powershell
docker compose up --build -d --wait
```

Open [Query Studio](http://127.0.0.1:8080/) and check [readiness](http://127.0.0.1:8080/api/ready). Try **Orders by status**. Startup can succeed while Ollama is offline. In that case, start Ollama and refresh the connection in the header.

```powershell
docker compose ps
docker compose logs --tail=50
docker compose down
```

Shutdown stops the project services and removes their network. The host Ollama process, models and database files are independent. Use `docker compose restart` for a process restart. After changing Compose settings, run `docker compose up -d --wait` to apply them. Use `--build` when source, dependency or image inputs change.

## Architecture

```mermaid
flowchart LR
    Browser["Browser at 127.0.0.1:8080"] -->|HTTP| UI
    subgraph Compose["Compose project network"]
        UI["frontend · Nginx :8080"] -->|static files| Dist["React production bundle"]
        UI -->|"/api/*"| API["backend · Uvicorn :8000"]
        API -->|validated read-only SQL| Demo["Seeded SQLite demo"]
    end
    API -->|"host.docker.internal:11434"| Ollama["Host Ollama · Phi-3"]
```

[Compose](../compose.yaml) publishes only the frontend port on IPv4 loopback. The backend has no host port. The default project bridge provides service discovery and lets the backend reach the host. There is no published Ollama container or database mount. The browser requests assets and API paths from the same origin.

- **Backend.** The [Dockerfile](../Dockerfile) pins the Python 3.12 slim Bookworm image by digest. A separate dependency layer installs exact runtime versions from [requirements.txt](../requirements.txt) and runs `pip check`. The unprivileged `studio` user runs one Uvicorn process. The existing settings, single generation slot, prompt, correction policy and [SQL controls](SQL_SAFETY.md) still apply.
- **Frontend.** The [multi-stage build](../frontend/Dockerfile) pins the Node 24.11.1 Alpine builder and Nginx Alpine runtime by digest. It runs `npm ci` against the existing lockfile and `npm run build` with `VITE_API_BASE_URL=/api`. Only built assets and the [Nginx configuration](../frontend/nginx.conf) are added to the runtime. The `nginx` user listens on 8080. Its PID and temporary files use a 16 MiB tmpfs.
- **Isolation.** Both services use read-only root filesystems, drop Linux capabilities and disallow privilege escalation. The [backend](../.dockerignore) and [frontend](../frontend/.dockerignore) allowlists omit host databases, credentials, environment files, Git history, virtual environments, local dependencies and caches. The API image excludes test tools. The web server has no Node runtime.
- **HTTP.** Nginx proxies only `/api/health`, `/api/ready`, `/api/schema` and `/api/query`. It removes the prefix and resolves `backend` using the Compose network DNS with a five-second cache. It does not retry upstream requests. The proxy preserves response status, JSON and the request ID. Its read timeout is 220 seconds. The existing browser query timer is 210 seconds. Default connect and read timeouts are 3 and 90 seconds per provider call, with at most two attempts. Read inactivity limits are not absolute wall-clock deadlines.

### Deterministic database

The backend build copies the [DDL](../data/schema.sql), [generator](../data/seed.py) and [initializer](../data/setup_db.py). It checks for SQLite 3.37 or newer and runs `python -m data.setup_db` during construction. Seed `202503` and the fixed date generate the data anew. The initializer checks SQLite integrity, foreign keys, nonempty orders, line items and monetary totals. The resulting `/app/data/demo.db` is root-owned with mode `0444`.

A demo needs no mutable state between starts. This design avoids first-run races and stale volumes, and a restart never needs write permission. The protected executor opens a read-only URI and installs its existing SQLite authorizer. The deployment check also compares ordered table contents to a known digest. SQLite builds can generate different file bytes for the same logical database.

## Configuration

No environment file is required. [.env.example](../.env.example) lists local API settings and the two Compose-specific inputs. The Python application reads process variables. Compose interpolates selected values from the shell or project `.env`. It does not forward the entire host environment.

| Purpose | Local development | Docker Compose |
| --- | --- | --- |
| Frontend origin | `http://127.0.0.1:5173` | `http://127.0.0.1:8080` by default, controlled by `QUERY_STUDIO_PORT` |
| Browser API base | `VITE_API_BASE_URL` defaults to `http://127.0.0.1:8000` | `/api` compiled into the bundle |
| SQLite path | `TEXT_TO_SQL_DB_PATH` defaults to `data/demo.db` | Fixed at `/app/data/demo.db` inside the image |
| Ollama origin | `TEXT_TO_SQL_OLLAMA_BASE_URL` defaults to `http://127.0.0.1:11434` | `QUERY_STUDIO_OLLAMA_URL` defaults to `http://host.docker.internal:11434` and maps to the backend setting |
| Model | `TEXT_TO_SQL_OLLAMA_MODEL=phi3` | Same, configurable |
| CORS | localhost and 127.0.0.1 on 5173 | localhost and 127.0.0.1 on the selected frontend port |
| Provider limits | `TEXT_TO_SQL_CONNECT_TIMEOUT_SECONDS=3`, `TEXT_TO_SQL_READ_TIMEOUT_SECONDS=90` | Same, configurable per call |
| SQL budget | `TEXT_TO_SQL_TIMEOUT_SECONDS=3`, `TEXT_TO_SQL_MAX_ROWS=200` | Same, configurable |
| Size limits | `TEXT_TO_SQL_MAX_SQL_BYTES=16384`, `TEXT_TO_SQL_MAX_RESULT_BYTES=524288` | Same, configurable |

Other backend settings retain [application defaults](BACKEND_ARCHITECTURE.md#configuration). The one-slot model limit, question length of 2,000 and `sqlite-v5` settings remain unchanged. Keep secrets out of browser variables. Changing only a provider timeout does not extend the browser timer.

For local development, use the [two-terminal instructions](../README.md#start-ollama-and-fastapi). A PowerShell example for a local API override is `$env:TEXT_TO_SQL_OLLAMA_BASE_URL = 'http://127.0.0.1:11434'`. For a different Compose frontend port, set `$env:QUERY_STUDIO_PORT = '8088'` before running Compose commands and open `http://127.0.0.1:8088/`. Use consistent settings when inspecting or restarting that stack.

## Health and recovery

| Check | Meaning |
| --- | --- |
| `GET /` on Nginx | Container health checks that the frontend can serve its index. |
| `GET /api/health` | FastAPI process health. Compose waits for the backend's internal `/health` before starting Nginx. |
| `GET /api/ready` | HTTP 200 when the approved database and matching model inventory are available. HTTP 503 carries dependency states. This check does not generate SQL. |
| `GET /api/schema` | Approved schema, column types and relationships. |

Health checks run every ten seconds with a four-second timeout, a five-second start period and three retries. There is no automatic restart policy for this local demo. An unavailable model should leave the UI usable for diagnosis. Both services have a 220-second shutdown grace period. Uvicorn allows 210 seconds for outstanding work. Nginx uses graceful quit.

### Troubleshooting

- **Docker cannot connect.** Start Docker Desktop, select Linux containers and check that `docker version` shows a server. Check port availability with `docker compose ps` and change `QUERY_STUDIO_PORT` if required.
- **Model unavailable.** Inspect `/api/ready`. Check `ollama list` and `curl.exe http://127.0.0.1:11434/api/tags` on Windows. Compare with the in-container inventory probe below. A missing model and an unreachable provider need different fixes.
- **Host resolution.** Container loopback belongs to the container. The tested Windows Docker Desktop setup reached host loopback through `host.docker.internal` without changing Ollama's bind address. On a different engine, verify DNS and routing first. If that alias is absent, use a privately reachable host address with access restricted to the Docker network, or a private relay. A DNS alias alone cannot make a loopback-only listener reachable on every Linux host. Do not open port 11434 to the LAN or internet.
- **Database unavailable.** Check backend logs and rebuild the backend from source. Do not mount an existing personal database as a shortcut.
- **HTTP 429 or timeout.** Wait for the current inference to finish. Stopping the browser request cannot guarantee cancellation of model work. Inspect the request ID in backend logs.
- **Proxy error after replacement.** Check container health and retry after DNS refresh. Ensure both services share the Compose network and the configured provider is reachable from the backend.

```powershell
docker compose exec -T backend python -c "import os,requests; r=requests.get(os.environ['TEXT_TO_SQL_OLLAMA_BASE_URL']+'/api/tags',timeout=5); r.raise_for_status(); print([m['name'] for m in r.json()['models']])"
```

## Reproduce the checks

From the repository root, build both images from scratch and run the integration probe. These commands assume a reachable host model.

```powershell
docker compose config --quiet
docker compose build --no-cache
docker compose up -d --wait --wait-timeout 90
Get-Content -Raw scripts/check_deployment.py | docker compose exec -T backend python -
docker compose restart
docker compose up -d --wait --no-build --no-recreate
Get-Content -Raw scripts/check_deployment.py | docker compose exec -T backend python -
docker compose down
```

[The probe](../scripts/check_deployment.py) runs from stdin in the backend container. It verifies the runtime user, database permissions and contents, both layers of SQL write protection, HTML and a built JavaScript asset, health, schema, invalid question handling and readiness through Nginx. It does not invoke model generation. Run it only against this project's synthetic demo.

To exercise the offline path, use a disposable PowerShell session. The override points at an unused port inside the backend container. It leaves the host service alone.

```powershell
$env:QUERY_STUDIO_OLLAMA_URL = 'http://127.0.0.1:1'
docker compose up --build -d --wait
Get-Content -Raw scripts/check_deployment.py | docker compose exec -T backend python - --offline
docker compose down
Remove-Item Env:QUERY_STUDIO_OLLAMA_URL
```

### Development tests and CI

Use the [development requirements](../requirements-dev.txt) in a Python 3.12 virtual environment. These include the runtime plus pytest, HTTPX, coverage.py and their dependencies. The following commands reproduce the backend checks.

```powershell
python -m pip install -r requirements-dev.txt
python -m pip check
python -m coverage run --branch --source=app,data -m pytest -q
python -m coverage report -m --precision=2
python -m evaluation.report --check
```

For tests without coverage, run `python -m pytest -q`. The suite reads the SQL references in [DATABASE_DESIGN.md](DATABASE_DESIGN.md) and the frozen fixtures from the repository. It creates temporary databases and blocks provider traffic.

Run frontend checks inside `frontend/` using Node 24.11.1. The following commands target a clean Linux environment. For Windows, see the [installed Edge option](FRONTEND.md#automated-checks).

```bash
npm ci
npm run lint
npm run build
npx playwright install --with-deps chromium
npm test
```

The [GitHub Actions workflow](../.github/workflows/ci.yml) runs three independent Ubuntu jobs on pushes and pull requests. It grants read-only repository contents access and uses pinned action commits with checkout credential persistence disabled. The backend runs all offline tests, reports coverage and checks the frozen exports. The frontend builds and tests against intercepted API responses. The container job builds both images, starts them with an intentionally unavailable provider, runs the offline probe and tears them down even after failure. No job publishes images or deploys to a remote service. Dependency and browser installation need network access. The checks need no model, private database, secret or GPU.

## Observed verification

Local verification used Docker Desktop 4.103.0 on Windows with Docker Engine 29.10.2, Linux amd64 containers and Compose 5.8.1. The browser was headless Microsoft Edge. The host listener remained on `127.0.0.1:11434`. Both a disposable Python container and the application backend could list the existing `phi3:latest` through `host.docker.internal`. There was no model download or listener change.

| Check | Observed result |
| --- | --- |
| Clean image builds | Both passed with `--no-cache`. Compose reported 151 MB backend and 69 MB frontend. |
| Runtime | Python 3.12.16, SQLite 3.40.1 and Nginx 1.30.9. UIDs 10001 and 101 respectively for backend and frontend. Both filesystems read-only. |
| Exposure | Only `127.0.0.1:8080` published. The API had no host port binding. |
| Demo | SQLite integrity OK, no foreign-key violations, 100 users, 6 categories, 50 products, 500 orders and 1,745 order items. |
| Write protection | The parser rejected an update. The SQLite authorizer independently returned `SQLITE_AUTH`. The UI received HTTP 422 `unsupported` for an insertion request. |
| Healthy stack | Both containers healthy, browser loaded production assets and five schema tables. All observed browser requests shared the frontend origin. Health and readiness returned 200. |
| Offline provider | Both containers remained healthy. Readiness returned 503 with database OK, provider unavailable and model unknown. Edge showed the warning and schema and disabled submission. |
| Recovery | Restoring the provider recreated the backend. The proxy recovered. Both services passed checks again after a controlled restart. Uvicorn logged shutdown completion. A new aggregation matched all five rows in 3,651.385 ms of server time. |
| Backend CI commands | 386 tests passed on Windows and in a clean Python 3.12 Linux environment. Linux branch-aware coverage across `app/` and `data/` was 97.19%. `pip check` and benchmark replay passed. |
| Frontend CI commands | Clean Linux `npm ci`, lint, build, browser installation and all 13 Chromium tests passed. Windows lint, production build and all 13 Edge tests passed. |
| Workflow | actionlint 1.7.9 passed. The job commands were exercised locally, including the offline Docker job. No GitHub-hosted run has been observed. |

The first image inspection found host bytecode in an included directory. The final allowlists exclude those files. Both images were rebuilt from scratch and reinspected. The first temporary Linux test checkout omitted the SQL reference document. Including that repository fixture restored all 14 reference tests without changing tests or backend code.

The ordered contents digest was `55f14c391706ed96df0fd7e571ea6ce3751a19430df1195b974cd5da2677eb72` on both host and container. The image database file SHA-256 remained `5776b4fc5d93f919e087197782783065e0b54eedb8be750d643807531ec509e2` across provider changes and restart. Host database files and all [frozen benchmark artifacts](BENCHMARK_RESULTS.md) retained their original hashes.

### Live queries through the production UI

The real browser submitted the four existing [example questions](../development/cases.json) through `POST /api/query`. Each returned HTTP 200 using `phi3`, `sqlite-v5`, one attempt, no correction and no truncation. Rendered cells and headings matched the HTTP bodies, and rows matched the development references. Below, inference and server totals come from backend metadata. Browser time was measured from initiating the click through parsing the JSON response. These are individual integration observations, separate from the held-out evaluation.

| Case | Inference (ms) | Server total (ms) | Browser (ms) |
| --- | ---: | ---: | ---: |
| Q01 · retrieval | 23,984.304 | 24,032.807 | 24,150 |
| Q03 · filtering | 3,404.714 | 3,411.140 | 3,455 |
| Q05 · aggregation | 3,093.648 | 3,099.525 | 3,152 |
| Laptop · join | 4,448.556 | 4,453.673 | 4,523 |

**Q01 — List the id, name and country of the first three customers ordered by id.**

```sql
SELECT u.id, u.name, u.country FROM users u ORDER BY u.id ASC LIMIT 3
```

```json
{"columns":["id","name","country"],"results":[[1,"Mateo Kim","UK"],[2,"Mateo Brown","Brazil"],[3,"Kenji Wilson","India"]]}
```

**Q03 — Show the names and prices of products priced above 400 dollars.**

```sql
SELECT p.name, p.price FROM products p WHERE p.price > 400
```

```json
{"columns":["name","price"],"results":[["Laptop",1099.99],["Phone",649],["Pocket Projector",499]]}
```

**Q05 — Show each order status and the number of orders in it, sorted by status.**

```sql
SELECT status, COUNT(*) FROM orders GROUP BY status ORDER BY status ASC
```

```json
{"columns":["status","COUNT(*)"],"results":[["cancelled",42],["delivered",421],["pending",2],["refunded",24],["shipped",11]]}
```

**Join — Show the product name and category name for the product named Laptop.**

```sql
SELECT p.name, c.name FROM products p JOIN categories c ON c.id=p.category_id WHERE p.name='Laptop'
```

```json
{"columns":["name","name"],"results":[["Laptop","Electronics"]]}
```

## Limits and future deployment options

This is a single-host demonstration. Approved rows are accessible to anyone who can reach the application. Keep access local. One request can occupy the generation slot for a long time. Provider availability, hardware and sampling affect latency and answer quality. The container test used Windows Docker Desktop on amd64. Other host routing, architectures and devices remain unverified.

A private VM with Docker Compose and host-local inference is the closest future option. It keeps networking simple but requires capacity planning for model memory, CPU or GPU use and maintenance. A managed container service could separate the UI and API from a private inference service, with additional cost, cold-start and data-boundary tradeoffs. Either approach would need authentication, authorization, TLS, rate controls, monitoring and an explicit data-access policy before broader use. No infrastructure was provisioned.
