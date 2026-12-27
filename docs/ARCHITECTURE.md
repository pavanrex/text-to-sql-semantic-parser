# Query Studio architecture

Query Studio is a local, single-database application. The browser sends English text. The API owns schema discovery, generation, authorization and execution. Ollama receives the approved schema and question, and has no database connection from the application.

[Full stack](#full-stack) · [Request lifecycle](#request-lifecycle) · [Protected execution](#protected-execution) · [Data model](#data-model) · [Deployment](#deployment)

## Full stack

```mermaid
flowchart TB
    Browser["React workspace, schema explorer and CSV export"]
    Browser -->|HTTP| API["FastAPI routes and Pydantic contracts"]
    API -->|health| Health["Process liveness"]
    API -->|readiness| Probe["Dependency checks"]
    Probe -->|Model inventory| Model["Host Ollama with Phi-3"]
    Probe --> Schema["Approved schema metadata"]
    API -->|schema| Schema
    API -->|query| Pipeline["Generation pipeline"]
    Pipeline --> Schema
    Schema -->|Read metadata| DB[("SQLite demo")]
    Pipeline -->|Prompt| Model
    Model -->|Untrusted output| Pipeline
    Pipeline --> Executor["SQLGlot and protected executor"]
    Executor -->|Read authorized data| DB
    Executor -->|Labels, rows and truncation| API
    API -->|JSON and request ID| Browser
    API --> Log["Structured application log"]
```

The browser checks `/health`, `/ready` and `/schema` on load and manual refresh. Health only checks the API process. Readiness inspects database metadata and the installed model inventory. Neither runs inference. [API routes](../app/api.py) and [response types](../app/models.py) define the contract. The [frontend](FRONTEND.md) checks response shapes and preserves positional columns, including repeated labels.

## Request lifecycle

```mermaid
flowchart TD
    Q["POST /query"] --> V{"Valid question?"}
    V -->|No| Bad["422 invalid_request"]
    V -->|Yes| S["Load approved schema and close metadata connection"]
    S --> I{"Intent checks"}
    I -->|Clarify or decline| Decision["422 with a reason"]
    I -->|Continue| Slot{"Generation slot available?"}
    Slot -->|No| Busy["429 generation_busy"]
    Slot -->|Yes| G["Build prompt and call Phi-3"]
    G --> Parse{"Validated structured outcome"}
    Parse -->|Clarify or decline| Decision
    Parse -->|SQL| E["Validate and execute"]
    E -->|Success| OK["200 with SQL, columns, rows and timings"]
    E -->|Selected SQL error| Retry{"First attempt and repair enabled?"}
    Retry -->|Yes| Hint["Add a fixed error hint"]
    Hint --> G
    Retry -->|No| Err["Sanitized failure with request ID"]
    E -->|Policy denial, limits or other error| Err
    Parse -->|Invalid output| Err
    G -->|Provider failure| Err
```

This is the default `sqlite-v5` path. The [pipeline](../app/pipeline.py) reserves one slot per admitted question through execution and any correction. A `finally` block releases it. Only specific syntax and column failures allow a second attempt. The model receives a fixed hint and the original task. It never gets database error text or result rows as feedback. The comparison strategy `baseline-v1` uses one plain-text generation and the same SQL controls. See [generation rules and settings](AI_ENGINEERING.md#model-and-configuration).

## Protected execution

```mermaid
flowchart TD
    Raw["Untrusted candidate"] --> Syntax{"Size, tokens and single query valid?"}
    Syntax -->|No| Fail["Reject or interrupt"]
    Syntax -->|Yes| Tree{"Allowed syntax tree, sources and CTE scope?"}
    Tree -->|No| Fail
    Tree -->|Yes| Conn["Fresh mode=ro connection with query_only"]
    Conn --> Policy["Intersect approved columns with ordinary tables in main"]
    Policy --> Auth{"SQLite authorizer permits each operation?"}
    Auth -->|No| Fail
    Auth -->|Yes| Run["Run original checked SQL with progress handler"]
    Run -->|Deadline or hard failure| Fail
    Run --> Fetch["Read column labels and fetch within row and byte limits"]
    Fetch -->|First row too large| Fail
    Fetch -->|Additional rows exceed budget| Partial["Returned rows with truncated=true"]
    Fetch -->|Complete| Complete["Returned rows with truncated=false"]
```

[SQLGlot validation](../app/validator/sql_validator.py) restricts structure and sources. SQLite resolves actual column accesses under an [independent authorization policy](../app/sql_policy.py). The [executor](../app/executor/sql_executor.py) preserves the model's ordering and limit. It reads at most one extra row to detect truncation. An execution success says nothing about whether the model chose the right business definition. See [limits and trust assumptions](SQL_SAFETY.md).

## Data model

```mermaid
erDiagram
    users ||--o{ orders : places
    orders ||--|{ order_items : contains
    products ||--o{ order_items : appears_in
    categories ||--o{ products : classifies
    users {
        INTEGER id PK
        TEXT email UK
    }
    orders {
        INTEGER id PK
        INTEGER user_id FK
        TEXT date
        TEXT status
        INTEGER amount_cents
    }
    order_items {
        INTEGER order_id PK, FK
        INTEGER product_id PK, FK
        INTEGER quantity
        INTEGER unit_price_cents
    }
    products {
        INTEGER id PK
        INTEGER category_id FK
        INTEGER price_cents
    }
    categories {
        INTEGER id PK
        TEXT name UK
    }
```

Selected columns are shown for the seeded data. Each completed order has at least one line. Joining lines changes the unit being counted. Use the order header for an order total and `quantity * unit_price_cents` for historical product value. Triggers maintain header totals. [Full schema and generated columns](DATABASE_DESIGN.md#relationships-and-constraints) · [DDL](../data/schema.sql) · [Seed generator](../data/seed.py)

## Deployment

```mermaid
flowchart LR
    Browser["Browser on the host"] -->|"127.0.0.1:8080"| Web
    subgraph Network["Compose network"]
        Web["frontend · Nginx and React assets"] -->|"/api/*"| Backend["backend · Uvicorn on port 8000"]
        Backend -->|Read only| Demo[("/app/data/demo.db")]
    end
    Backend -->|"host.docker.internal:11434"| Host["Host Ollama"]
```

The [Compose configuration](../compose.yaml) publishes one loopback port. Nginx forwards only health, readiness, schema and query paths. The backend image builds the synthetic database from source. Docker health checks allow the UI to report an offline model without a restart loop. In local development Vite calls FastAPI directly on port 8000. See [deployment and recovery](DEPLOYMENT.md#health-and-recovery).
