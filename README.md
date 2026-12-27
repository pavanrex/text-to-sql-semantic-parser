# Query Studio · Text to SQL

Ask a question about a synthetic online store. Query Studio uses **Phi-3 on your machine** to generate SQL for SQLite, checks what the query can read, then shows the SQL beside the results so you can judge the answer.

[Run with Docker](#docker-quick-start) · [Two-minute demo](docs/DEMO_GUIDE.md) · [Architecture](docs/ARCHITECTURE.md) · [Benchmark](docs/BENCHMARK_RESULTS.md) · [Project evidence](docs/PROJECT_EVIDENCE.md)

![Query Studio showing the five order statuses, their counts, the generated SQL and the schema explorer](docs/screenshots/aggregation.png)

## What makes a good answer?

“How many orders are in each status?” needs one row per status. Joining order items before counting could count the same order several times. The SQL could execute perfectly while answering the wrong question.

Query Studio makes that distinction visible. You can inspect the table relationships, read the generated statement, check the rows and export a CSV. A separate evaluation compares actual answers with independently checked references.

**On 42 held-out SQL questions, the improved strategy matched 23 answers (54.76%), up from 17 (40.48%).** Nine of its 32 executed queries still returned incorrect answers.

## How it works

```mermaid
flowchart LR
    UI["React workspace"] -->|Question| API["FastAPI"]
    API -->|Question and approved schema| LLM["Local Phi-3 via Ollama"]
    LLM -->|Structured response| API
    API -->|SQL candidate| Guard["SQLGlot policy"]
    Guard -->|Checked statement| DB[("Read-only SQLite")]
    DB -->|Columns and bounded rows| API
    API -->|SQL and results or guidance| UI
```

- **Explore** five related tables, search column names and follow primary and foreign keys.
- **Ask** a question or pick a verified example. The API can ask for clarification, decline a request or try one correction for selected SQL errors.
- **Inspect** the SQL, result count, truncation flag, model, attempts, timings and request ID. Copy the SQL or export the returned rows.

The UI uses React, TypeScript, Vite and Tailwind CSS. The API uses Python 3.12, FastAPI and Pydantic. Docker Compose runs the API and an Nginx frontend. Ollama runs on the host. See the [five architecture diagrams](docs/ARCHITECTURE.md) and [mobile workspace](docs/screenshots/mobile.png).

## Docker quick start

Use Docker Desktop with Linux containers and Compose, plus Ollama running on the host. Check `ollama list` and run `ollama pull phi3` only if the model is missing. From the repository root, run the following command.

```sh
docker compose up --build -d --wait
```

Open [Query Studio](http://127.0.0.1:8080/), choose **Orders by status** and select **Run query**. The five counts should add up to 500. First inference may take longer while the model loads.

Only the frontend port is published, on loopback. The image builds its own demo database. If the UI reports an unavailable model, check [readiness](http://127.0.0.1:8080/api/ready) and [host networking](docs/DEPLOYMENT.md#troubleshooting). Stop the services with `docker compose down`.

## Local development

### Installation

Use Python 3.12 with SQLite 3.37 or newer, Node.js 24.11.1 and the same host Ollama setup. These PowerShell commands start in the repository root. On macOS or Linux, use `source .venv/bin/activate` for activation.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m data.setup_db
```

### Start Ollama and FastAPI

With Ollama running and `phi3` installed, start the API in the activated environment.

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Start Query Studio

In a second terminal from the repository root, start Vite for the [frontend](frontend/README.md).

```powershell
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open the [development UI](http://127.0.0.1:5173/) or [interactive API docs](http://127.0.0.1:8000/docs). The API reads process variables at startup. See [example settings](.env.example) and [configuration](docs/BACKEND_ARCHITECTURE.md#configuration). The browser defaults to `http://127.0.0.1:8000` in development and `/api` behind Nginx.

## Database and SQL safety

The [seeded store](docs/DATABASE_DESIGN.md) has 100 customers, 6 categories, 50 products, 500 orders and 1,745 order items. Historical prices and order totals use integer cents. Generated columns expose dollar amounts.

Model output is untrusted. SQLGlot checks the entire statement against a restricted query grammar. SQLite independently authorizes reads on approved tables and columns using a fresh read-only connection. Default limits include a cooperative three-second SQL deadline, 200 rows and 512 KiB of result data. Check the truncation warning before interpreting a result. [Read the SQL policy](docs/SQL_SAFETY.md).

## Held-out evaluation

The frozen comparison recorded **100 live benchmark observations** across 50 questions and two strategies. Each strategy faced 42 answerable questions and eight that required clarification or refusal. Some requests ended before inference.

| Measure | Baseline `baseline-v1` | Improved `sqlite-v5` | Change |
| --- | ---: | ---: | ---: |
| Execution accuracy against reference results | 17/42 (40.48%) | 23/42 (54.76%) | +14.29 percentage points |
| Overall expected-outcome correctness | 17/50 (34%) | 26/50 (52%) | +18 percentage points |

Changes use the original counts before rounding. The strategies differ in business context, structured output, intent checks and correction behavior. The [separate development set](docs/AI_ENGINEERING.md#development-evaluation) informed those choices. Its 12/13 improved SQL matches are excluded from the table.

[Method and failures](docs/BENCHMARK_RESULTS.md) · [Per-question comparison](evaluation/results/comparison.csv) · [Raw observations and metrics](evaluation/results/)

## Testing and CI

In the activated Python environment, run the offline tests and verify the saved evaluation without calling Ollama.

```sh
python -m pip check
python -m pytest -q
python -m evaluation.report --check
```

In `frontend/` after `npm ci`, run `npm run lint`, `npm run build` and `npm test`. Windows uses installed Edge by default. See [Playwright setup](docs/FRONTEND.md#automated-checks) for Chromium.

Local checks passed **386 Python tests** and **13 frontend tests**. Branch-aware coverage for `app/` and `data/` was **97.19%**. The [GitHub Actions workflow](.github/workflows/ci.yml) defines backend, frontend and offline container jobs for pushes and pull requests. The first hosted result is pending.

## Limits

Keep this unauthenticated demo on loopback with synthetic data. Anyone with access can query approved rows. The default API admits one generation at a time. Latency varies with hardware. Both strategies missed all five held-out date questions, and results on this one schema do not establish performance on other databases.

## Technical guides

| For a closer look at | Read |
| --- | --- |
| Running and presenting the app | [Demo script](docs/DEMO_GUIDE.md) · [Deployment and troubleshooting](docs/DEPLOYMENT.md) |
| Request flow, contracts and UI behavior | [Architecture](docs/ARCHITECTURE.md) · [API](docs/BACKEND_ARCHITECTURE.md#api-contract) · [Frontend](docs/FRONTEND.md) |
| Generation and scoring | [AI engineering](docs/AI_ENGINEERING.md) · [Held-out results](docs/BENCHMARK_RESULTS.md) |
| Reviewing this release | [Evidence inventory](docs/PROJECT_EVIDENCE.md) · [Release checklist](docs/RELEASE_CHECKLIST.md) |
