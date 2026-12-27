# Backend architecture and reliability

The FastAPI process reads one SQLite file and calls a host Ollama provider. See [installation](../README.md#installation), [the full system diagrams](ARCHITECTURE.md) and [SQL controls](SQL_SAFETY.md). This guide describes the current API and preserves the original Phase 5 verification record.

## Review and design

The starting suite passed 182 tests. The earlier route mixed HTTP concerns and error handling, provider settings were hardcoded, and database and limit settings were read at different points in the pipeline. The generator assumed a successful JSON response containing SQL. Failures could escape without a stable error code. Rows had no labels and the application reported only SQL time. The existing SQL validator, authorizer and executor already shared a protected path, so this phase retained those boundaries.

```mermaid
flowchart TD
    Client[React or HTTP client] --> API[FastAPI middleware and routes]
    Settings[Validated settings] --> API
    API -->|GET / and /health| Local[Process response]
    API -->|GET /ready| Checks[Dependency checks]
    Checks -->|GET /api/tags| Ollama[Local Ollama with Phi-3]
    Checks --> Schema[Approved schema metadata]
    API -->|GET /schema| Schema
    API -->|POST /query| Pipeline[Query pipeline]
    Pipeline --> Schema
    Schema -->|read-only introspection| DB[(SQLite)]
    Pipeline -->|acquire generation slot| Generator[Ollama client]
    Generator -->|POST /api/generate| Ollama
    Generator -->|untrusted output| Validator[SQLGlot validation]
    Validator --> Executor[SQLite authorizer and bounded fetch]
    Executor -->|read-only query| DB
    Executor --> Reply[Columns, rows and timings]
    Reply --> API
    API -->|status and timings| Logs[Structured application log]
```

| Module under `app/` | Responsibility |
| --- | --- |
| `main.py` | Build the app, apply CORS, assign request IDs, log outcomes and convert exceptions to safe JSON. |
| `api.py`, `models.py` | Declare the five business routes, Pydantic request and response types and OpenAPI examples. |
| `config.py` | Validate the immutable `Settings` and `QueryLimits` objects and resolve paths from the project root. |
| `pipeline.py` | Coordinate dependency checks, schema loading, generation capacity, model calls and result assembly. |
| `schema/schema_loader.py` | Extract one approved metadata representation for both the prompt and the schema API. |
| `llm/intent.py`, `llm/prompts.py` | Check business intent and prepare versioned context. |
| `llm/generator.py`, `llm/structured.py` | Make one HTTP request per attempt or inventory probe, validate output and classify failures. |
| `sql_policy.py`, `validator/sql_validator.py` | Define approved objects and functions, enforce the SQLite authorizer and validate the entire statement and its syntax tree. |
| `database.py`, `executor/sql_executor.py` | Open and close connections, apply SQLite protections, collect column labels and bounded results and translate execution errors. |
| `errors.py`, `observability.py` | Define stable public errors, request-local measurements and the fields emitted to the log. |

## Request lifecycle

1. The application takes a single settings snapshot at creation. The browser's origin is checked by CORS middleware. Each application request gets a fresh UUID4 encoded as 32 lowercase hexadecimal characters. An inbound `X-Request-ID` cannot override it.
2. FastAPI parses the JSON body. Pydantic validates the question before any model call. The route passes the question, settings, per-request metrics and the app's generation semaphore to the pipeline.
3. The pipeline opens a read-only connection, intersects available ordinary tables and columns with the static policy, builds the schema text and closes the connection. It never holds a database connection while waiting for the model.
4. With `sqlite-v5`, intent checks may request clarification or decline a request. Otherwise the API reserves a generation slot or returns 429. The slot covers the model call, SQL processing and at most one [correction](AI_ENGINEERING.md#controlled-correction). A `finally` block releases it on both success and failure.
5. `execute_query` checks the complete SQL candidate after validation of the provider response. A fresh read-only connection enforces the independent SQLite authorizer, query-only mode, runtime limits and a progress deadline. The executor reads labels from `cursor.description` and iterates rows under the row and byte budgets. It never infers names from data.
6. The response uses the cleaned SQL that actually ran. FastAPI validates the response. Middleware adds `X-Request-ID` and emits a structured event. Errors take the same header and logging path, with a fixed public message. The outer CORS layer also covers unexpected errors.

## Configuration

Use [`.env.example`](../.env.example) as a reference for process environment variables. There is no implicit dotenv loader. Set overrides in the shell before starting Uvicorn and restart after changing them. Use only a trusted provider because it receives both the question and approved schema.

| Variable | Default | Meaning and accepted values |
| --- | --- | --- |
| `TEXT_TO_SQL_DB_PATH` | `data/demo.db` | Nonempty absolute or project-relative path. A missing file fails readiness and is never created by a query. |
| `TEXT_TO_SQL_OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | HTTP or HTTPS origin without credentials, path, query string or fragment. |
| `TEXT_TO_SQL_OLLAMA_MODEL` | `phi3` | Model identifier, 1–128 characters. Start with an ASCII letter or digit. Subsequent characters may also include `_`, `.`, `/`, `:` and `-`. |
| `TEXT_TO_SQL_PROMPT_VERSION` | `sqlite-v5` | Structured generation, or `baseline-v1` for the original plain-text strategy. |
| `TEXT_TO_SQL_TEMPERATURE` | `0` | Temperature from 0 through 1 for structured generation. |
| `TEXT_TO_SQL_MAX_GENERATED_TOKENS` | `256` | Structured generation cap of 32–1,024 tokens. |
| `TEXT_TO_SQL_SEED` | `42` | Structured generation seed from 0 through 2,147,483,647. |
| `TEXT_TO_SQL_MAX_GENERATION_ATTEMPTS` | `2` | Set to 1 to disable correction. The baseline always uses one attempt. |
| `TEXT_TO_SQL_CONNECT_TIMEOUT_SECONDS` | `3` | Provider connection timeout, 0.01–30 seconds. |
| `TEXT_TO_SQL_READ_TIMEOUT_SECONDS` | `90` | Provider read timeout, 0.01–600 seconds. |
| `TEXT_TO_SQL_MAX_QUESTION_LENGTH` | `2000` | 1–16,000 characters after trimming whitespace. Also sets the OpenAPI constraint. |
| `TEXT_TO_SQL_MAX_CONCURRENT_GENERATIONS` | `1` | 1–16 simultaneous inference calls per app instance. |
| `TEXT_TO_SQL_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated HTTP or HTTPS origins. Wildcards and empty entries are rejected. |
| `TEXT_TO_SQL_LOG_LEVEL` | `INFO` | Minimum application level. Accepts DEBUG, INFO, WARNING, ERROR or CRITICAL, case insensitive. |
| `TEXT_TO_SQL_TIMEOUT_SECONDS` | `3` | Cooperative SQL execution deadline, 0.01–30 seconds. |
| `TEXT_TO_SQL_MAX_ROWS` | `200` | 1–1,000 returned rows. |
| `TEXT_TO_SQL_MAX_SQL_BYTES` | `16384` | 1–65,536 UTF-8 bytes of SQL input to the validator. |
| `TEXT_TO_SQL_MAX_RESULT_BYTES` | `524288` | 2–2,097,152 bytes for the compact UTF-8 JSON results array. Other response fields are outside this budget. |

Invalid settings stop app creation. The process can still start if a configured dependency is offline so operators can use `/health` and `/ready`. `Settings.from_env(mapping)` reads just that mapping. `create_app(settings)` builds an isolated instance with its own schema constraints, CORS policy and generation capacity. Direct Python calls without a settings object read the current environment. The old `app.database.database_path` and `app.sql_policy.QueryLimits` imports remain available.

## API contract

The default base URL is `http://127.0.0.1:8000`. Responses use JSON except for the documentation UI. Each application response exposes the header `X-Request-ID`. Examples use observed responses from local API checks and the release demonstration. IDs and durations vary with each request.

| Method | Path | Success | Expected failures |
| --- | --- | --- | --- |
| GET | `/` | 200 `{"message":"Text-to-SQL API is running"}` | 500 |
| GET | `/health` | 200 `{"status":"ok"}` without dependency access | 500 |
| GET | `/ready` | 200 for readable approved metadata and a matching model tag | 503, 500 |
| GET | `/schema` | 200 with approved tables, ordered columns and keys | 503, 500 |
| POST | `/query` | 200 with SQL, column names, rows and metadata | 400, 403, 413, 422, 429, 500, 502, 503, 504 |
| GET | `/docs`, `/openapi.json` | 200 with Swagger UI or the machine-readable contract | 500 |

### Readiness and schema

`/ready` checks both dependencies even if one fails. The SQLite lock wait is capped at the smaller of 250 ms and the SQL budget. A progress callback checks a metadata budget of at most one second every 1,000 SQLite instructions. The Ollama inventory request caps connect and read timeouts at 1 and 2 seconds respectively, honoring smaller configured values. Neither health nor readiness generates SQL. The local service returned HTTP 200 with all dependencies available.

```json
{
  "status": "ready",
  "dependencies": {
    "database": "ok",
    "ollama": "ok",
    "model": "available"
  }
}
```

`database` can be `ok` or `unavailable`. `ollama` can be `ok`, `unavailable`, `timeout` or `invalid_response`. `model` can be `available`, `missing` or `unknown`. A missing model with a responsive inventory produces `ollama: ok` and `model: missing`. A failed inventory probe leaves model availability unknown. Directing a separate app instance to a non-listening loopback port produced HTTP 503 with this body.

```json
{
  "status": "not_ready",
  "dependencies": {
    "database": "ok",
    "ollama": "timeout",
    "model": "unknown"
  },
  "error": {
    "code": "not_ready",
    "message": "One or more required dependencies are unavailable.",
    "request_id": "bfe74d49f248480dabaca7e93907ece9"
  }
}
```

`/schema` returns a `tables` array. Each table has a name, a list of columns in SQLite order, primary key names in key order and foreign keys between approved columns. Each column reports its name, declared type and whether it is generated. The response excludes data rows, paths, unapproved columns and SQLite internals. This excerpt is the complete `orders` entry from the five-table response.

```json
{
  "name": "orders",
  "columns": [
    {"name": "id", "type": "INTEGER", "generated": false},
    {"name": "user_id", "type": "INTEGER", "generated": false},
    {"name": "date", "type": "TEXT", "generated": false},
    {"name": "status", "type": "TEXT", "generated": false},
    {"name": "amount_cents", "type": "INTEGER", "generated": false},
    {"name": "amount", "type": "REAL", "generated": true}
  ],
  "primary_key": [
    "id"
  ],
  "foreign_keys": [
    {
      "column": "user_id",
      "referenced_table": "users",
      "referenced_column": "id"
    }
  ]
}
```

### Query

Send `Content-Type: application/json` with exactly one required field. `query` must be a string. Leading and trailing whitespace is stripped. A missing, blank, non-string or oversized value fails validation. The default maximum is 2,000 characters.

```json
{"query":"Show each order status and the number of orders in it, sorted by status."}
```

The [release demo](DEMO_GUIDE.md) returned HTTP 200 and `X-Request-ID: d5336b5bad744e529a1379e4e07f5462` through the Nginx proxy.

```json
{
  "user_query": "Show each order status and the number of orders in it, sorted by status.",
  "generated_sql": "SELECT status, COUNT(*) FROM orders GROUP BY status ORDER BY status ASC",
  "columns": ["status", "COUNT(*)"],
  "results": [["cancelled", 42], ["delivered", 421], ["pending", 2], ["refunded", 24], ["shipped", 11]],
  "metadata": {
    "request_id": "d5336b5bad744e529a1379e4e07f5462",
    "model": "phi3",
    "prompt_version": "sqlite-v5",
    "generation_attempts": 1,
    "correction_attempted": false,
    "correction_succeeded": false,
    "row_count": 5,
    "truncated": false,
    "inference_ms": 2394.917,
    "validation_ms": 2.72,
    "execution_ms": 1.312,
    "total_ms": 2402.147
  }
}
```

| Field | Meaning |
| --- | --- |
| `user_query`, `generated_sql` | Trimmed question and validated SQL sent to SQLite, both strings. |
| `columns` | Ordered output labels, including aggregate expressions and aliases. Duplicate names from joins are preserved. Match values by index. |
| `results` | Array of row arrays. Values are strings, integers, finite floats or JSON null. Binary values and non-finite numbers cause an execution error. An empty answer retains column labels and returns `[]`. |
| `metadata.request_id` | Same identifier as the response header and application event. |
| `metadata.row_count`, `metadata.truncated` | Number of rows actually returned and a boolean indicating additional output withheld by the application. A SQL LIMIT alone does not imply truncation. An oversized first row fails with 413. |
| `metadata.model`, `metadata.prompt_version` | Configured model and generation strategy. |
| `metadata.generation_attempts`, `metadata.correction_attempted`, `metadata.correction_succeeded` | Number of calls and repair outcome. A successful correction means the revised SQL executed. |
| `metadata.inference_ms` | Total provider time, including HTTP and response processing across attempts. |
| `metadata.validation_ms` | SQL cleanup, tokenization, parsing and policy validation. |
| `metadata.execution_ms` | SQLite statement execution and bounded result collection, after connection setup. |
| `metadata.total_ms` | Server time from middleware entry through pipeline result assembly. Includes request validation, scheduling, metadata discovery and connection overhead. Excludes final response serialization and delivery. |

### Error responses

The API uses a single `error` object with a stable `code`, fixed `message` and `request_id`. Readiness adds dependency states. A whitespace-only question `{"query":"   "}` returned 422 without an inference call.

```json
{
  "error": {
    "code": "invalid_request",
    "message": "Provide a non-empty query string within the documented length limit.",
    "request_id": "6434c2c7da4a421cac58110f03c9e342"
  }
}
```

The isolated failure check returned 503 for the same valid count question. The real Ollama service remained running.

```json
{
  "error": {
    "code": "provider_unavailable",
    "message": "The model provider is unavailable.",
    "request_id": "57cf1de17acc4857b516f109c4eb9357"
  }
}
```

| HTTP | Code | Cause |
| --- | --- | --- |
| 400 | `sql_execution_error` | SQLite execution or result encoding failed. |
| 403 | `unauthorized_sql` | A source, operation, column or function violated the SQL policy. |
| 404 | `not_found` | Unknown route. |
| 405 | `method_not_allowed` | Unsupported method on a known route. |
| 413 | `sql_limit_exceeded` | Input, complexity or result limits prevented a response. |
| 422 | `invalid_request` | JSON body or question failed request validation. |
| 422 | `invalid_sql` | Generated SQL failed parsing or name resolution. |
| 422 | `clarification_required` | Ask again with the requested business detail. |
| 422 | `unsupported` | Unsupported operation, missing data or question outside the scope of this schema. |
| 429 | `generation_busy` | All local generation slots were occupied. |
| 500 | `internal_error` | An unexpected application exception occurred. |
| 502 | `provider_http_error` | The provider returned another unsuccessful HTTP status, including a redirect. |
| 502 | `invalid_provider_response` | Invalid JSON, error object, missing or incomplete fields, or empty output. |
| 502 | `invalid_model_output` | The structured response was malformed or hit the token limit. |
| 503 | `database_configuration_error` | The database or approved metadata is unavailable. |
| 503 | `provider_unavailable` | Provider connection failure, upstream 429 or upstream 503. |
| 503 | `model_unavailable` | The generation endpoint returned 404, interpreted as a missing model. |
| 503 | `not_ready` | At least one dependency check failed. |
| 504 | `provider_timeout` | Connection or read timeout, or upstream 408 or 504. |
| 504 | `sql_deadline_exceeded` | The SQLite execution deadline expired. |

## Provider and concurrency

[Ollama generation](https://docs.ollama.com/api/generate) uses `POST /api/generate` with the configured model, the existing prompt and `stream: false`. The provider client disables redirects and makes one attempt. It checks HTTP status before decoding JSON. A successful generation requires an object without an `error` field, a boolean `done` equal to true, and a nonblank string `response`. The client closes the response in a `finally` block, including on decode or HTTP failure. There is no HTTP retry or fallback model. The pipeline can request one fresh generation for a narrow class of SQL failures. It never retries provider failures or authorization denials.

Readiness uses [the model list](https://docs.ollama.com/api/tags) at `GET /api/tags`. It validates the `models` array and checks `name` or `model`. The untagged name `phi3` matches `phi3:latest`. Other tags require an exact match. A healthy inventory cannot guarantee a subsequent inference will succeed.

**Timeouts have separate scopes.** The connection timeout applies when establishing a connection. The read timeout limits inactivity between reads. A peer sending data intermittently, multiple connection addresses or scheduling delays can extend elapsed time beyond the configured values. These [Requests timeout settings](https://requests.readthedocs.io/en/latest/user/advanced/#timeouts) provide no absolute inference or overall request deadline. A timed-out client cannot ensure that Ollama has stopped its work. The separate SQL deadline starts after validation and connection setup.

The root and liveness handlers are async and perform no blocking I/O. The query, readiness and schema handlers use normal `def` functions so [FastAPI runs them in its worker thread pool](https://fastapi.tiangolo.com/async/). Each application owns a bounded semaphore for the generator. Admission uses a nonblocking acquire with zero queue time. Schema extraction happens first. Worker scheduling, SQLite and readiness checks are outside the semaphore. Multiple processes each have their own capacity, and direct Python calls bypass HTTP admission control.

## Observability

The standard library logger `text_to_sql.requests` writes one JSON line per application response at the configured threshold. Successes use INFO, 4xx responses WARNING and 5xx responses ERROR. The following event corresponds to the successful query above. It is formatted for readability.

```json
{
  "level": "INFO",
  "request_id": "d5336b5bad744e529a1379e4e07f5462",
  "method": "POST",
  "route": "/query",
  "status": 200,
  "model": "phi3",
  "prompt_version": "sqlite-v5",
  "generation_attempts": 1,
  "correction_attempted": false,
  "correction_succeeded": false,
  "initial_failure": null,
  "inference_ms": 2394.917,
  "validation_ms": 2.72,
  "execution_ms": 1.312,
  "total_ms": 2403.189,
  "row_count": 5,
  "truncated": false,
  "error_code": null
}
```

`perf_counter` measures monotonic durations in milliseconds. Each stage records elapsed time even if it raises an exception. Stages that never started and unavailable row metrics remain null. The logged total runs through creation of the response, so it can exceed the total embedded in the response body. Neither total includes delivery to the client. The verification table below uses a separate HTTP client timer.

The application logs route templates or fixed documentation paths. Unknown paths use `<unmatched>`. The event omits query strings, headers, request bodies, SQL, result values, provider payloads, exception text and filesystem paths. Use the ID to match a client report to an event. Uvicorn access logs are separate. Keep sensitive values out of URLs. CORS preflight is handled before request instrumentation. Allowed origins can read `X-Request-ID` on both success and failure.

## Verification

The counts and timings below describe Phase 5. See the [release checklist](RELEASE_CHECKLIST.md) for current tests and [deployment checks](DEPLOYMENT.md#observed-verification) for the container runs.

### Offline tests

Run from the root in Windows PowerShell with a prepared virtual environment. Only the dependency installation step may need package downloads. The tests use temporary SQLite files, in-process HTTP clients and mocked provider calls. The test fixture rejects unexpected Requests traffic. Docker and a running Ollama server are unnecessary.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q tests/test_reference_queries.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_sql_policy.py tests/test_validator.py tests/test_execution_limits.py
.\.venv\Scripts\python.exe -m pip check
git diff --check
git diff --cached --check
```

| Check | Observed result |
| --- | --- |
| Before Phase 5 | 182 passed in 5.00 s |
| Phase 5 suite | 273 passed in 7.12 s, including the original coverage and 91 additional cases |
| Reference SQL subset | 14 passed |
| Policy, validator and execution limit subset | 116 passed |
| Environment | Python 3.12.2, SQLite 3.43.1, SQLGlot 30.41.0. Dependency check passed. |

Tests exercise real SQLite column labels, empty results, typed values, stable errors and CORS. Independent app instances verify that settings stay isolated. A blocked mock generation verifies that health remains responsive and a second request gets 429. A separate timeout test checks that the next request can acquire the released slot.

### Live verification on 2026-12-26

Uvicorn ran on loopback using a fresh copy of `data/demo.db` with the protected executor. Local Ollama served `phi3:latest`. A second app used a reserved loopback port without a listener to exercise failure handling without changing Ollama. The table records the final run. These measurements describe individual requests.

| Request | HTTP | Client elapsed (ms) | Observation |
| --- | ---: | ---: | --- |
| GET `/` | 200 | 30.986 | API identification |
| GET `/health` | 200 | 2.287 | Process responsive |
| GET `/ready` | 200 | 16.847 | Database and Ollama OK, model available |
| GET `/schema` | 200 | 5.056 | `categories`, `order_items`, `orders`, `products`, `users` |
| GET `/docs` | 200 | 1.948 | HTML contained `SwaggerUIBundle` |
| GET `/openapi.json` | 200 | 20.588 | Five business paths, question bounds and all ten query response statuses |
| POST `/query` | 422 | 2.389 | `invalid_request` |
| GET `/ready` | 503 | 1009.490 | `not_ready` |
| POST `/query` | 503 | 2053.845 | `provider_unavailable` |
| POST `/query` | 200 | 573.859 | `[[100]]` matched a direct count on the copy |

The direct count and the generated result both returned 100. Each HTTP response had a distinct request ID and the allowed origin header. IDs in the query and error bodies matched the response headers. The earlier live count also returned 100 and supplied the Swagger success example. The existing compiled React UI was served from `http://127.0.0.1:5173`. In Brave, submitting the count question showed `Generating...`, then `SELECT COUNT(*) FROM users;` and `[[100]]`. No frontend files changed.

Both runs stopped their temporary servers and removed the copies. The copies kept the source SHA-256 digest. SQLite returned `ok` from `integrity_check` and zero rows from `foreign_key_check`. The original digests were unchanged.

| Original file | SHA-256 |
| --- | --- |
| `data/database.db` | `295c24e17f90852b55850fb6714b6c8d2c803c1e116b209ebd900a80e0b18ebf` |
| `data/demo.db` | `a7964daa783b982bf64f9a69e8e97f8ea97624d5ae41c340719a85294cd675ec` |

## Known limitations

- Approved columns are visible across all rows. The local demo has no authentication or per-user authorization. Keep it on loopback with trusted synthetic data. CORS only governs browser access.
- A valid, authorized query may still choose the wrong join, aggregation or units. The [previous join example](SQL_SAFETY.md) illustrates this. The count check establishes connectivity and a correct result for one question.
- SQLite deadlines are cooperative. OS delays, lock waits, individual functions and provider work can extend total wall time. The result byte cap covers the rows only. There is no global memory limit, distributed queue or absolute request deadline.
- Readiness requires readable approved metadata and a matching installed tag. It does not verify every table or perform an inference. The 404 mapping assumes a correctly configured Ollama generation endpoint.
- The [current frontend](FRONTEND.md) validates response shapes and displays empty results separately from failures. Its last readiness check can become stale.
