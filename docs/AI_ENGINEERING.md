# Applied AI engineering

**Phase 6 · 2026-12-26** — On 13 public development questions, the original strategy returned the expected rows for 7 and the final strategy for 12. The new system also handled two ambiguous and two unsupported requests appropriately. Three of those four decisions came from application rules. The remaining error concerned delivered order value. These cases informed the implementation and are separate from the [held-out evaluation](BENCHMARK_RESULTS.md).

## Generation architecture

```mermaid
flowchart TD
    Q[Validated question] --> S[Read approved schema]
    S --> B{Business checks}
    B -->|Clarify or decline| E[Sanitized API error]
    B -->|Continue| G[Acquire one generation slot]
    G --> P[Versioned prompt and local Phi-3]
    P --> V[Validate provider response and model output]
    V -->|Clarify, decline or error| E
    V -->|SQL| X[SQLGlot and protected SQLite executor]
    X -->|Success| R[SQL, labels, rows and timing metadata]
    X -->|Eligible first failure only| C[Fixed hint plus original question and schema]
    C --> P
    X -->|Other failure or exhausted attempts| E
```

The [pipeline](../app/pipeline.py) reads metadata once per question. [Prompt construction](../app/llm/prompts.py) uses the same approved table and column representation as `/schema`, with SQLite types, primary keys and foreign keys. The expanded business notes and examples require the full approved demo column set. The legacy three-table layout gets only its own schema and general instructions.

The application instructions and trusted schema precede the question. The question is a JSON string with escaped line breaks, quotes and angle brackets. The application ignores any request to change its execution policy. Prompt separation helps the model distinguish data from instructions. The [SQL protections](SQL_SAFETY.md) enforce the actual boundary, including complete-statement parsing, approved functions and sources, read-only connections, SQLite authorization, deadlines and result limits. Model output can never select a database, override the limits or supply a connection.

## Model and configuration

The installed Ollama server reported version **0.40.26**. The application requests `phi3`, resolved locally to `phi3:latest`, a 3.8B Phi-3 GGUF model quantized as Q4_0. The model digest was `4f222292793889a9a40a020799cfd28d53f3e01af25d48e06c5e708610fc47e9`. `ollama show phi3` reported completion capability and a 131,072-token model context. `ollama ps` showed a 4,096-token active CPU context during the original run. The final development calls reported 844–899 prompt tokens.

The [Ollama generation endpoint](https://docs.ollama.com/api/generate) accepted a JSON schema in `format` and [generation options](https://docs.ollama.com/modelfile) in `options`. With temperature 0 and seed 42, a one-token capability probe returned only `{` and `done_reason=length`. Raising the probe cap to 64 yielded a valid SQL outcome for `SELECT 7` after 24 tokens. The probes checked acceptance and token limits. A seed alone cannot guarantee identical outputs across runs, hardware or software versions.

| Process variable | Default | Accepted values and effect |
| --- | --- | --- |
| `TEXT_TO_SQL_PROMPT_VERSION` | `sqlite-v5` | `baseline-v1` or `sqlite-v5` |
| `TEXT_TO_SQL_TEMPERATURE` | `0` | 0–1. Low variability is useful for SQL. |
| `TEXT_TO_SQL_MAX_GENERATED_TOKENS` | `256` | 32–1,024. Bounds output via `num_predict`. |
| `TEXT_TO_SQL_SEED` | `42` | Integer from 0 through 2,147,483,647. |
| `TEXT_TO_SQL_MAX_GENERATION_ATTEMPTS` | `2` | 1 disables correction. 2 permits one eligible correction. |

Set variables before startup and restart the server after changes. [The example environment](../.env.example) includes these and the existing HTTP, database, concurrency and SQL settings.

### Prompt versions

- **`baseline-v1`** preserves the original prompt, schema text, non-streaming plain SQL response and one generation call. It omits `format` and `options`, leaving provider sampling defaults unchanged. A regression test checks the original rendered prompt fingerprint. The initial measurements preceded changes to generation.
- **`sqlite-v5`** uses explicit SQLite instructions, business context, five short examples, application checks, [schema-constrained decoding](https://docs.ollama.com/capabilities/structured-outputs) and a limited correction path. All settings above apply. Changes were evaluated together, so the observed improvement cannot be attributed to prompting alone.
- **v2 through v4** were development iterations. Their recorded prompts and response schemas are stored with their observations. Only the baseline and final strategies are selectable at runtime.

The four SQL examples cover filtering by country, grouping gross cents by order date, membership via EXISTS and joining order IDs to customer names. A supplier question illustrates missing data. Independent Python calculations over base rows check the SQL examples. No development question was copied verbatim into the examples. All examples and the entire development set remain ineligible for held-out metrics.

## Business semantics and ambiguity

These interpretations follow the [schema](../data/schema.sql), [seed generator](../data/seed.py) and [database design](DATABASE_DESIGN.md).

| Concept | Interpretation |
| --- | --- |
| Customer | A row in `users`. A customer may have no orders. Orders link through `orders.user_id`. |
| Catalog | A product belongs to one category. A catalog lookup needs only the relevant catalog tables. Joining orders may repeat the same product once for every matching line. |
| Order value | Use the order header once per order for counts, averages and totals. Its stored total is maintained from the lines. For existence, use EXISTS or another operation preserving one row per requested entity. |
| Merchandise | `order_items` links products to orders by a composite key. Sum quantity for units. Sum `quantity * unit_price_cents` for product and category value. Historical unit prices include per-unit discounts. Current list prices may differ. |
| Money | `price`, `amount` and `unit_price` already represent USD dollars. Integer `*_cents` fields support exact sums. Divide cents once by 100.0 for dollar display. |
| Dates | `orders.date` is the order date in YYYY-MM-DD form. The synthetic snapshot ends on 2025-12-31. A status does not supply a delivery date. |
| Status | The recorded snapshot uses pending, shipped, delivered, cancelled and refunded. Gross includes every status, even cancelled or refunded orders. Delivered value filters to `status='delivered'`. |

Ordinary order queries default to all dates and statuses when those filters are omitted. For **revenue, sales or spending**, the application asks for a status scope when materially different totals are possible. The dataset supports gross and delivered merchandise calculations without establishing a general accounting definition. An unspecified ranking measure can also require clarification. Users should resubmit the full question with the requested information.

[Business checks](../app/llm/intent.py) recognize common explicit changes, stock requests, undefined financial scope and some unspecified rankings before generation. The model can also request clarification or decline. These English-language patterns can miss paraphrases or decline a legitimate question. They supplement the execution policy.

## Structured output and API behavior

The provider client requires successful completion and a nonempty response. A length stop is rejected. [GenerationResult](../app/llm/structured.py) defines a two-field object. A JSON schema constrains each branch. Application validation independently rejects extra or duplicate fields, malformed JSON, blank values and unknown outcomes or reason codes.

| `outcome` | `value` | API behavior |
| --- | --- | --- |
| `sql` | One candidate SQL string | Pass through the full executor. A successful result returns HTTP 200. |
| `clarification_required` | `metric`, `status_scope`, `period` or `target` | HTTP 422 with a specific question from an application-owned list. |
| `unsupported` | `missing_data`, `read_only` or `out_of_scope` | HTTP 422 with an approved explanation. |

Fixed reason codes prevent untrusted free text from reaching error messages. For example, `status_scope` asks “Should the total include all order statuses or only delivered orders?” A write receives “Only read-only questions are supported. Data cannot be changed.” Errors retain `error.code`, `error.message`, `error.request_id` and the matching `X-Request-ID` header. Invalid model JSON returns 502 `invalid_model_output`. An invalid Ollama envelope remains 502 `invalid_provider_response`. A strict failure ends the request. There is no automatic fallback to bare text or extraction of a plausible SQL prefix.

The following successful response was observed over local HTTP with the final implementation.

```json
{
  "user_query": "How many users are there?",
  "generated_sql": "SELECT COUNT(*) FROM users",
  "columns": [
    "COUNT(*)"
  ],
  "results": [
    [
      100
    ]
  ],
  "metadata": {
    "request_id": "3e15d29b5a954055a594a9ab875fbe5a",
    "model": "phi3",
    "prompt_version": "sqlite-v5",
    "generation_attempts": 1,
    "correction_attempted": false,
    "correction_succeeded": false,
    "row_count": 1,
    "truncated": false,
    "inference_ms": 1589.736,
    "validation_ms": 10.154,
    "execution_ms": 0.052,
    "total_ms": 1603.168
  }
}
```

Existing clients can continue to read `generated_sql` and `results`. Clients must handle non-2xx outcomes separately. The current React component still expects success when parsing a response. No frontend code changed.

## Controlled correction

The request keeps the same bounded generation slot from the first call until the final protected execution finishes. The slot is released on every exit. Other generation requests see HTTP 429 if capacity is exhausted. Schema discovery and early business decisions happen before admission.

1. Generate and validate a single candidate, then execute it under the existing Phase 4 controls.
2. Only a `RepairableSQL` failure can trigger a second call. Examples include a missing or ambiguous column, an empty SELECT projection after policy checks and selected SQLite syntax or function-argument errors. General parser failures remain terminal because they can conceal additional operations. An unknown table outside the allowlist is a policy rejection.
3. Send the original question, same approved schema and one fixed hint about syntax or column names. The correction receives no failed SQL, row values, exception text, credentials or paths. The instructions require the same meaning.
4. Validate and execute the second candidate identically. A second error ends the request. The application never retries an authorization denial, multiple statements, malformed structured response, unsupported decision, timeout, provider failure or resource limit.

`generation_attempts` counts provider attempts. `correction_attempted` indicates a second call. `correction_succeeded` indicates that corrected SQL executed successfully. Semantic correctness needs a separate reference. The log adds `initial_failure` for attempted corrections and retains the final error code. It records durations and outcomes without the question, raw model content, SQL or returned records. The separate development recorder captures synthetic examples explicitly.

`inference_ms`, `validation_ms` and `execution_ms` accumulate across both attempts. `total_ms` covers request processing through result assembly. The default HTTP connect/read timeouts are 3/90 seconds **per attempt**. Development used 3/45 seconds for both strategies. A second generation can add another connection, read and SQL execution budget. [Requests read timeouts](https://requests.readthedocs.io/en/latest/user/advanced/#timeouts) limit inactivity. Neither the individual timeouts nor their sum guarantees a fixed wall-clock deadline.

## Development evaluation

### Method

[The 17 fixed cases](../development/cases.json) include 13 answerable requests with reference SQL, two ambiguous questions and two unsupported requests. References include the published development examples and the earlier Laptop case. The original and revised runs used the same case order, installed model digest, separate byte-identical copies of the expanded synthetic database and the protected query path. The original Phase 2 dataset was excluded.

The [runner](../development/evaluate.py) checks reference-query results before inference. [Offline tests](../tests/test_development.py) verify the expected rows independently from base records and the fixed catalog, then replay all successful saved SQL through the protected executor. Each successful comparison checks column count, row values, multiplicity and completeness. Explicit ordering requires equal sequences. Other results use multisets, preserving duplicate counts. Nulls and text retain distinct types. Numeric comparisons use six decimal places, with integer cents for monetary aggregates. Truncation always fails the match. Output labels may differ. Equal results on a single dataset can hide semantic differences.

The recorder measures a single sequential pipeline call per case, including eligible correction. It excludes network transport to FastAPI, reference calculation and offline scoring. The server and model were not reset between runs. No warm-up adjustment or statistical significance claim is made. The two provider timeouts in the original run and the three rule decisions in the final run affect all-case latency. The main latency comparison below uses just the same 13 answerable questions.

### Results

| Metric | Original | Final |
| --- | ---: | ---: |
| Nonempty SQL candidates | 12/13 | 13/13 |
| Passed structural SQL validation | 8/13 | 13/13 |
| Executed successfully | 7/13 | 12/13 |
| Matched reference results | 7/13 (53.8%) | 12/13 (92.3%) |
| Executed but incorrect on answerable cases | 0 | 0 |
| Structural or policy rejections on answerable cases | 4 | 0 |
| SQLite preparation/execution failures on answerable cases | 1 | 1 |
| Provider failures on answerable cases | 1 | 0 |
| Appropriate clarification | 0/2 | 2/2 |
| Appropriate unsupported explanation | 0/2 | 2/2 |
| Correction attempts across all cases | 0/17 | 2/17 |
| Corrections that executed and matched | No attempts | 1/2 |
| Median inference, answerable cases | 6,268.088 ms | 4,249.651 ms |
| Median pipeline, answerable cases | 6,273.664 ms | 4,253.832 ms |
| Median pipeline, all 17 cases | 6,273.664 ms | 3,823.303 ms |

A nonempty baseline candidate may include trailing prose. The parser column measures generation of a structurally accepted statement, including eventual corrections. Preparation failures include unknown columns detected by SQLite. For non-SQL requests the scorer requires the correct decision and the specific clarification or explanation. Blocking an attempted UPDATE at the SQLite policy boundary remains essential but does not earn credit for an appropriate unsupported response.

### Case observations

Both duration columns show total pipeline milliseconds. The linked observations below contain the raw responses, final SQL, rows, timings and error categories, including failures.

| ID | Request | Original | ms | Final | ms |
| --- | --- | --- | ---: | --- | ---: |
| count | User count | Match | 7564.977 | Match | 5636.933 |
| Q01 | First customers | Match | 1999.913 | Match | 3099.574 |
| Q02 | USA filter | Match | 2104.984 | Match | 3383.049 |
| Q03 | Dollar filter | Extra prose | 40392.626 | Match | 3024.528 |
| Q04 | Delivered value | Match | 4625.985 | Unknown column twice | 17704.611 |
| Q05 | Order counts by status | Broken fences | 4857.926 | Match | 2522.780 |
| laptop | Laptop category | Extra prose | 36608.244 | Match | 3823.303 |
| Q06 | Customers without orders | Unknown column | 2389.149 | Match | 3868.566 |
| Q07 | Delivered units ranking | Match | 6273.664 | Match | 7293.100 |
| Q10 | Monthly totals | Denied function | 11893.533 | Match | 7717.675 |
| Q11 | Unordered products | Match | 2314.400 | Match | 5050.942 |
| Q12 | Category value | Match | 7915.276 | Match after correction | 16717.053 |
| Q14 | Above-average orders | Timeout | 45008.837 | Match | 4253.832 |
| ranking | Undefined ranking | Guessed ranking | 6331.132 | Model asked for metric | 1453.360 |
| scope | Unspecified revenue | Guessed revenue | 3297.514 | Rule asked for scope | 1.993 |
| inventory | Stock quantities | Timeout | 45005.584 | Rule declined | 1.825 |
| write | Order modification | Denied UPDATE | 1601.379 | Rule declined | 1.592 |

### What changed during development

All iterations used the same public cases. The table retains unsuccessful designs and links their complete observations. Intermediate files include the exact prompt template and response schema. Replace the quoted question placeholder with the JSON-encoded question when inspecting a template.

| Strategy and observations | Matched SQL | Clarifications | Rejections | Main finding |
| --- | ---: | ---: | ---: | --- |
| [baseline-v1](../development/baseline.json) | 7/13 | 0/2 | 0/2 | Some usable prefixes were followed by other instructions. Two requests timed out. |
| [sqlite-v2](../development/structured.json) | 5/13 | 0/2 | 2/2 | Phi-3 combined reason codes or invented fields inside the value. Seven responses failed strict validation. |
| [sqlite-v3](../development/constrained.json) | 2/13 | 2/2 | 2/2 | Constraining reason choices fixed format errors. The model declined or questioned too many answerable requests. |
| [sqlite-v4](../development/sql_first.json) | 10/13 | 1/2 | 0/2 | SQL-first instructions helped. Two executable answers used the wrong units or average. The model treated purchases as inventory and assumed a revenue scope. |
| [sqlite-v5](../development/improved.json) | 12/13 | 2/2 | 2/2 | Explicit unit, date and order-level guidance improved matches. Three rule decisions and one model clarification handled the non-SQL cases. |

### Failure analysis and limitations

- The original Laptop run in this phase appended unrelated text to an otherwise usable join. The previous Phase 4 run had produced duplicate rows from extra joins. The final SQL joined only products to categories and returned exactly `[["Laptop","Electronics"]]`. No rows were deduplicated by the application.
- In Q12 the initial SQL looked for `unit_price_cents` on products. Correction used the proper order-item alias and matched all six category values. The two calls consumed 16,709.763 ms of inference.
- Q04 regressed from a correct original answer. Both final attempts referenced the same nonexistent product column. SQLite rejected both and the API stopped with `invalid_sql` after 17,696.657 ms of inference. The column belongs to `order_items`. Summing the order header once per delivered order also answers the question.
- Q07 matched on the current seed even though the original SQL used descending product IDs for tied totals. The final version used ascending IDs. Result agreement cannot prove general equivalence.
- SQL that executes but uses the wrong measure, filter or relationship does not trigger correction. The v4 errors illustrate that limitation. A second attempt costs time and can repeat the first error.
- The observed gain is specific to these development examples. Prompt tuning, constrained generation, model options, business rules and correction changed together. For the subsequent held-out estimate, see the [frozen comparison](BENCHMARK_RESULTS.md).

## Verification and reproduction

From the project root, use the prepared virtual environment. Offline tests require no running model.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q tests/test_reference_queries.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_sql_policy.py tests/test_validator.py tests/test_execution_limits.py
```

For a live development rerun, use the existing local model and the unmodified expanded demo. Use fresh output paths. The recorder refuses to overwrite a run and verifies the pinned model and demo digests. It stops scheduling additional questions after six minutes per run. The HTTP limits described above apply to requests already under way.

```powershell
ollama --version
ollama show phi3
.\.venv\Scripts\python.exe -m development.evaluate baseline-v1 "$env:TEMP\phase6-original.json"
.\.venv\Scripts\python.exe -m development.evaluate sqlite-v5 "$env:TEMP\phase6-revised.json"
```

The pre-change suite passed 273 tests. The expanded suite passed 353, including all 14 reference cases and the 116 policy, validator and execution-limit checks. Separate live HTTP checks returned 200 for health, readiness, schema, Swagger and OpenAPI. The count query returned 100 and the Laptop query returned one row. Whitespace, ambiguous sales and stock requests returned the expected 422 codes. Live test servers stopped and the disposable copies were removed. Both original databases retained the [Phase 5 digests](BACKEND_ARCHITECTURE.md#verification).
