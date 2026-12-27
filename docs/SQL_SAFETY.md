# SQL safety and execution limits

The parser and SQLite enforce separate checks. In the Phase 4 smoke tests both live runs returned duplicate join rows. An authorized query can still answer a question incorrectly. See the [current request flow](ARCHITECTURE.md#protected-execution) and [held-out results](BENCHMARK_RESULTS.md).

## Threat model and trust boundaries

Treat model output as untrusted, even when the prompt asks for a single SELECT. It may include extra statements, unsupported syntax, unauthorized data access or expensive computation. The policy protects a locally configured SQLite database from these operations. It assumes the application code, configuration, SQLite installation and database files themselves come from trusted sources. Anyone allowed to query can potentially read **all rows in the approved columns**, including the demo's synthetic emails.

Previously the pipeline stripped fences globally and tested five substrings. A direct call to the executor bypassed those checks, opened a writable file and fetched every result. The new path is:

```text
POST /query → approved schema → Ollama → execute_query(raw SQL)
                                          ├─ size, fence, tokens, AST and scope checks
                                          ├─ new read-only connection and SQLite authorizer
                                          └─ deadline, bounded fetch and result metadata
execute_sql(sql) ───────────────────────→ execute_query(sql).rows
```

[The pipeline](../app/pipeline.py) and direct Python callers share [the executor](../app/executor/sql_executor.py). Use `execute_query` when truncation and timing matter. `execute_sql` preserves the original list-of-tuples interface. Neither accepts a connection from its caller. The writable `connect_database` helper is reserved for trusted initialization and fixtures. Keep untrusted SQL out of it and out of the metadata helper.

## Parsing and access policy

[The validator](../app/validator/sql_validator.py) uses [SQLGlot 30.41.0](https://pypi.org/project/sqlglot/30.41.0/) with the SQLite dialect. This pure-Python release supports the project's Python version. The version is pinned because the policy uses parser node keys. Review [SQLGlot's parsing and versioning documentation](https://sqlglot.com/sqlglot.html) and rerun the policy and reference suites before changing it.

1. Check UTF-8 size before parsing. Accept plain SQL or one complete, newline-delimited triple-backtick block with an optional `sql` or `sqlite` tag. Trim outer whitespace. Preserve quoted content. Reject NULs, SQL comments, incomplete or multiple fences, extra statements and prose outside the statement. A final semicolon is optional. Use an explicit AS for an alias on a separate final line. Text that is already a valid same-line SQL alias can be indistinguishable from an extra word.
2. Tokenize and parse the entire input with immediate errors. Require one SELECT, UNION, INTERSECT or EXCEPT tree. Check allowed nodes throughout expressions, subqueries and CTE definitions, including unused CTEs. Reject unsupported nodes and parser failures. Execute the original cleaned text without transpiling, repairing or extracting a prefix.
3. Permit ordinary filters, arithmetic, CASE, ordering, grouping, joins, subqueries, aliases, DISTINCT, supported windows, UNION ALL and non-recursive CTEs. CTEs may see outer scopes and earlier siblings. Self-references and forward references are rejected even without the optional [RECURSIVE keyword](https://sqlite.org/lang_with.html). An explicit `main.table` refers to a physical table.
4. Reject writes and DDL including REPLACE, transaction control, ATTACH/DETACH, PRAGMA, EXPLAIN, recursive queries, table-valued functions, parameter bindings and unapproved sources. Quoted words such as `'update'` remain ordinary values. The compatibility predicate `validate_sql` tests structure only. SQLite resolves column names, ambiguity, alias references and function calls on the actual database.

### Approved data

[The policy](../app/sql_policy.py) intersects this fixed list with ordinary tables and available columns in `main`. Schema introspection uses [table_list and table_xinfo](https://sqlite.org/pragma.html#pragma_table_xinfo). It includes ordinary and generated columns (hidden flags 0, 2 and 3), excludes hidden virtual-table fields, and only describes relationships between approved columns.

| Table | Allowed column names |
| --- | --- |
| users | id, name, country, email |
| categories | id, name |
| products | id, name, category_id, price_cents, price |
| orders | id, user_id, date, status, amount_cents, amount |
| order_items | order_id, product_id, quantity, unit_price_cents, unit_price |

The legacy file exposes only its three existing tables and columns. Newly discovered tables and columns are never approved automatically. A wildcard that includes an unauthorized column fails as a whole. Views, virtual and shadow tables, SQLite catalogs, temporary schemas and attached databases are outside the policy. Metadata inspection uses trusted application SQL before the authorizer is installed.

### Independent SQLite enforcement

[Connection setup](../app/database.py) uses the configured file's escaped [URI with mode=ro](https://sqlite.org/uri.html), preventing creation of missing files. Each query gets a new connection without cached statements. It enables [query_only](https://sqlite.org/pragma.html#pragma_query_only), disables trusted schema and extension loading, and registers no user functions. Where available, SQLite defensive mode is enabled, and views and double-quoted string fallback are disabled. A read transaction keeps catalog inspection and execution on one snapshot. Connections close in a finally block even on exceptions.

The [SQLite authorizer](https://sqlite.org/c3ref/set_authorizer.html) independently allows SELECT, approved reads and specified functions. It returns SQLITE_DENY for every other action, including recursive processing. Named columns require schema `main`. For a table-only read such as COUNT(*), this SQLite build can report an empty column and omit the schema. That exception requires an approved table on the isolated connection. No secondary database or temporary tables are provisioned.

The function list covers basic aggregates, bounded string operations, null handling, date/time conversions, arithmetic helpers and ranking, offset and value windows. The exact runtime list is `ALLOWED_FUNCTIONS`. Extension loading, file access, random blob allocation, SQLite environment information and unknown functions are denied. SQLite checks the actual function name even when SQLGlot represents it differently.

## Resource limits

The operator may configure these environment variables before starting the API. Out-of-range, non-numeric and non-finite settings fail closed. HTTP callers cannot supply limits.

| Variable | Default | Accepted range | Purpose |
| --- | ---: | ---: | --- |
| `TEXT_TO_SQL_MAX_ROWS` | 200 | 1–1,000 | Enough for typical demo answers without returning every line item |
| `TEXT_TO_SQL_TIMEOUT_SECONDS` | 3 | 0.01–30 | Bound time spent preparing, executing and consuming a query |
| `TEXT_TO_SQL_MAX_SQL_BYTES` | 16,384 | 1–65,536 | Bound input to the parser, including supplied fences |
| `TEXT_TO_SQL_MAX_RESULT_BYTES` | 524,288 | 2–2,097,152 | Bound the compact UTF-8 JSON results array independently of row count |

The executor reads incrementally and inspects at most one row beyond the row cap. It preserves SQL LIMIT, OFFSET, ordering and set semantics. If a row exceeds the remaining byte budget, the returned prefix is marked truncated. An oversized first row produces a controlled error. Non-finite numbers and binary values are rejected before JSON serialization. The byte cap covers the results array, excluding the request echo, generated SQL, headers and metadata.

The [SQLite progress handler](https://sqlite.org/c3ref/progress_handler.html) checks a high-resolution monotonic [performance counter](https://docs.python.org/3.12/library/time.html#time.perf_counter) every 1,000 VM instructions. Fetch and completion also check the deadline. Lock waits are configured for the smaller of 250 ms and the query budget. The reported SQL time starts after parsing and connection setup. It includes statement execution and result collection, excluding model inference and HTTP handling.

SQLGlot is given a 1,024-node budget and traversal depth is limited to 64. With Python 3.11+ the connection also lowers [SQLite runtime limits](https://www.sqlite.org/limits.html) to at most 65,536 bytes per value or encoded row, 64 columns, expression depth 64, 12 compound terms, 25,000 compiled instructions, 16 function arguments, 512 bytes per LIKE pattern, zero attachments and zero bound parameters. SQL length uses the configured byte cap. See the [Python sqlite3 connection APIs](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Connection.setlimit) and [SQLite hardening guidance](https://sqlite.org/security.html).

## API contract

The examples in this section record the Phase 4 contract. See the [current API](BACKEND_ARCHITECTURE.md#api-contract) for the request ID, ordered labels, generation metadata and structured error codes.

A successful `POST /query` still returns `user_query`, `generated_sql` and `results`. Its new `metadata` object contains `row_count` (rows actually returned), `truncated` (whether more output was suppressed), and `execution_ms` (SQL time). A valid empty answer returns HTTP 200, an empty list, count zero and no truncation.

[Application errors](../app/errors.py) return a fixed JSON shape, for example

```json
{"error":{"code":"unauthorized_sql","message":"The query requests an operation or data outside the allowed policy."}}
```

| HTTP | Code | Meaning |
| ---: | --- | --- |
| 400 | `sql_execution_error` | Execution or serialization failure, such as integer overflow |
| 403 | `unauthorized_sql` | Denied operation, source, function or column |
| 413 | `sql_limit_exceeded` | Input, complexity or result limit exceeded |
| 422 | `invalid_sql` | Invalid model output, malformed SQL or unresolved column |
| 503 | `database_configuration_error` | Missing or unavailable database, no approved schema or invalid configuration |
| 504 | `sql_deadline_exceeded` | Execution interrupted or deadline reached |

The handler sends fixed messages without raw SQL, database errors, paths or traces. Existing FastAPI request-body validation retains its own 422 response. Provider connectivity and response-schema redesign are outside this phase.

## Offline verification

Run in PowerShell from the repository root after preparing the virtual environment.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q tests/test_validator.py tests/test_sql_policy.py tests/test_execution_limits.py tests/test_pipeline.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_reference_queries.py
```

The following counts were recorded in Phase 4 on Windows with Python 3.12.2 and SQLite 3.43.1. See the [release checklist](RELEASE_CHECKLIST.md) for current results. The existing suite passed 55 tests before changes. The completed suite passed 182 with no failures or skips. The following subsets are part of that total.

| Subset | Passed | What was checked |
| --- | ---: | --- |
| SQL validation | 66 | Fences, preservation of quoted text, malformed output, multi-statement rejection, nested policies and parser failure |
| SQLite policy | 27 | Analytical queries, both CTE forms, generated values, invalid columns, unapproved sources, authorizer and read-only controls |
| Execution limits | 23 | Offset, boundaries, UTF-8 bytes, configuration, deadline interruption, connection cleanup, native limits and JSON values |
| Pipeline and API | 14 | Mocked generator, success metadata, truncated output, controlled failures, CORS and missing database |
| Phase 3 reference queries | 14 | Every [documented reference answer](DATABASE_DESIGN.md#development-reference-queries) still matched the independent Python calculation |

The four focused safety and pipeline files passed 130 tests. The suite uses temporary files, blocks network calls and needs no running Ollama or Docker. The authorizer was also tested on a writable fixture without the parser. Separately, an attempted write failed on a read-only URI even after the test disabled query-only mode. A controlled clock interrupted an aggregate in the SQLite VM and confirmed that its connection was closed. Direct rejected calls left the temporary database byte-for-byte unchanged.

## Live local smoke checks

Ollama 0.40.26 served the installed `phi3:latest` model. Each run used a fresh disposable copy of the expanded demo, the existing prompt, Uvicorn on loopback and an HTTP client with a three-second connection timeout and 90-second read timeout. No retry or correction logic was added. The questions below are development checks with separate reference SQL. Row comparisons ignore ordering and preserve duplicates.

1. Show the names and prices of products priced above 400 dollars.
2. How many users are there?
3. Show the product name and category name for the product named Laptop.

### Final run

| Question | HTTP | End to end | SQL duration | Actual result | Comparison |
| --- | ---: | ---: | ---: | --- | --- |
| 1 | 200 | 3.878 s | 0.097 ms | `[["Laptop",1099.99],["Phone",649.0],["Pocket Projector",499.0]]` | Matched three products priced above 40,000 cents |
| 2 | 200 | 2.683 s | 0.072 ms | `[[100]]` | Matched the user ID count |
| 3 | 200 | 7.847 s | 0.632 ms | `["Laptop","Electronics"]` repeated 45 times | Incorrect. The product-to-category join alone returns one row. |

All three responses had `truncated: false`. No HTTP, validation or execution errors occurred. The SQL below is the actual returned SQL with blank lines normalized. The model wrapped 1 and 3 in SQL fences.

```sql
SELECT name, price FROM products WHERE price > 400;
```

```sql
SELECT COUNT(*) FROM users;
```

```sql
SELECT products.name AS product_name, categories.name AS category_name
FROM products
JOIN categories ON products.category_id = categories.id
JOIN order_items ON products.id = order_items.product_id
JOIN orders ON order_items.order_id = orders.id
WHERE products.name = 'Laptop';
```

The extra order joins repeated the product for each matching line. The independent reference was `SELECT p.name, c.name FROM products p JOIN categories c ON p.category_id = c.id WHERE p.name = 'Laptop'`. The executor preserved the rows the model requested.

### Initial run and timing adjustment

The first run also returned HTTP 200 and the same results, including the 45 duplicate join rows, with no truncation or exceptions. End-to-end times were 10.130 s, 2.668 s and 7.642 s. The first query was `SELECT products.name, products.price FROM products WHERE products.price > 400;`. The count SQL was identical and the join omitted the terminal semicolon. The initial Windows monotonic clock had a 15.625 ms resolution and reported 0.0 ms for all three executions. The final run used the higher-resolution monotonic performance counter after rerunning the suite.

Each disposable file and its source retained identical SHA-256 hashes after the requests. Both copies returned `ok` from integrity_check and no rows from foreign_key_check. Both temporary servers stopped and the copies were removed. The baseline and demo hashes were also verified separately. No formal accuracy or latency benchmark was performed.

## Remaining limitations

- A progress callback is cooperative. Lock waits, expensive individual functions, compilation, parsing, schema inspection, inference and OS scheduling can extend wall time. SQLite may allocate working memory or temporary storage before producing the first row. The controls do not provide process isolation, a hard memory quota or a service-wide concurrency limit.
- Use Python 3.12+ with a compatible SQLite build for the tested configuration. Python 3.10 lacks per-connection native limits. Database configuration flags such as disabling double-quoted string fallback depend on Python 3.12+ and the SQLite build. Earlier runtimes can interpret an unknown double-quoted identifier as a string.
- SQLGlot and SQLite have different grammars. Conservative rejection may exclude otherwise valid SQL. Authorization and read-only connections remain necessary even after parsing. The approved schema is for synthetic data and provides no per-user row isolation or protection against inference from allowed results.
- Successful execution establishes neither business correctness nor freedom from duplicates. The [current correction path](AI_ENGINEERING.md#controlled-correction) repeats all SQL checks on a second candidate. Provider timeouts do not impose a hard deadline on Ollama.
