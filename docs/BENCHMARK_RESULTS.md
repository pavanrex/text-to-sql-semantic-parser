# Held-out Text-to-SQL benchmark

On 42 answerable questions, **sqlite-v5 matched 23 references (54.76%)** and **baseline-v1 matched 17 (40.48%)**. That is six additional matches, a gain of **14.29 percentage points**. Across all 50 questions, including when to clarify or decline, correctness rose from **17/50 to 26/50** (+18 percentage points).

The goal was to measure whether the changes developed in Phase 6 carried over to new questions. Both strategies ran locally against the same synthetic e-commerce database using live Ollama. All 100 scheduled observations are present. No failed request was dropped or repeated. This is a comparison of complete strategies on the project's own dataset.

[Per-question results and timings](../evaluation/results/comparison.csv) · [Aggregate metrics](../evaluation/results/metrics.json) · [Baseline observations](../evaluation/results/baseline-v1.json) · [SQLite v5 observations](../evaluation/results/sqlite-v5.json) · [Classified failures](../evaluation/results/failures.json)

## Results by category

| Category | baseline-v1 | sqlite-v5 |
| --- | ---: | ---: |
| Basic retrieval | 4/5 (80.00%) | 5/5 (100.00%) |
| Filtering and sorting | 4/7 (57.14%) | 4/7 (57.14%) |
| Aggregations | 4/8 (50.00%) | 7/8 (87.50%) |
| Joins | 2/10 (20.00%) | 5/10 (50.00%) |
| Nested queries and CTEs | 3/7 (42.86%) | 2/7 (28.57%) |
| Date-based analysis | 0/5 (0.00%) | 0/5 (0.00%) |
| Ambiguous | 0/4 (0.00%) | 1/4 (25.00%) |
| Unsupported | 0/4 (0.00%) | 2/4 (50.00%) |
| **Answerable** | **17/42 (40.48%)** | **23/42 (54.76%)** |
| **Overall** | **17/50 (34.00%)** | **26/50 (52.00%)** |

Both strategies matched 15/42 SQL questions, and both missed 17/42. Eight matched only under sqlite-v5 (B04, A02, A03, A06, J01, J03, J05, J10). Two matched only under baseline-v1 (J06, N01). Gains were concentrated in aggregations and joins. Neither strategy answered any of the five date questions correctly. Percentage-point changes use the original counts before rounding.

## What happened to each request

| Measure | baseline-v1 | sqlite-v5 |
| --- | ---: | ---: |
| Generated a SQL candidate | 39/42 (92.86%) | 42/42 (100.00%) |
| Passed structural validation at least once | 33/42 (78.57%) | 34/42 (80.95%) |
| Executed successfully | 33/42 (78.57%) | 32/42 (76.19%) |
| Matched the reference | 17/42 (40.48%) | 23/42 (54.76%) |
| Executed but wrong, all answerable | 16/42 (38.10%) | 9/42 (21.43%) |
| Wrong among executed answerable queries | 16/33 (48.48%) | 9/32 (28.12%) |
| Incorrectly declined or questioned an answerable case | 0/42 (0.00%) | 0/42 (0.00%) |
| Correctly requested clarification | 0/4 (0.00%) | 1/4 (25.00%) |
| Correctly explained an unsupported request | 0/4 (0.00%) | 2/4 (50.00%) |
| Wrong explicit decision or reason among the eight decision cases | 0/8 (0.00%) | 1/8 (12.50%) |
| Wrong decision or reason among explicit decisions | — (0 eligible) | 1/4 (25.00%) |
| Wrong explicit decision across all requests | 0/50 (0.00%) | 1/50 (2.00%) |
| Handled before inference | 0/50 (0.00%) | 2/50 (4.00%) |

The baseline made no explicit clarification or refusal. It missed 8/8 required decisions. SQLite v5 missed 5/8. Four times it attempted SQL where a decision was required. Once it declined for the wrong reason. Its correct decisions were C03 (order status scope), U02 (unavailable reviews) and U03 (read-only access). C03 and U03 came from the existing rules.

### Reliability

| Final failure type | baseline-v1, all | sqlite-v5, all | baseline-v1, answerable | sqlite-v5, answerable |
| --- | ---: | ---: | ---: | ---: |
| SQL validation or authorization | 10/50 (20.00%) | 11/50 (22.00%) | 6/42 (14.29%) | 9/42 (21.43%) |
| SQLite preparation or execution | 0/50 (0.00%) | 1/50 (2.00%) | 0/42 (0.00%) | 1/42 (2.38%) |
| Provider failure | 5/50 (10.00%) | 0/50 (0.00%) | 3/42 (7.14%) | 0/42 (0.00%) |
| Invalid structured output | 0/50 (0.00%) | 0/50 (0.00%) | 0/42 (0.00%) | 0/42 (0.00%) |
| SQL resource limit | 0/50 (0.00%) | 0/50 (0.00%) | 0/42 (0.00%) | 0/42 (0.00%) |

These counts describe final errors. They exclude executed answers with incorrect rows, missed decisions that returned rows, and first-attempt errors followed by a correction. D03 reached SQLite with the first attempt and failed policy validation on the second. That case contributes to both the validation-success count above and final validation failures here. All five baseline provider errors were timeouts. No successful response was truncated (0/35 baseline, 0/34 sqlite-v5, including unexpected SQL).

### Correction

| Measure | baseline-v1 | sqlite-v5 |
| --- | ---: | ---: |
| Provider calls per 50 requests, excluding warm-up | 50/50 | 52/50 |
| Requests with a second attempt | 0/50 (0.00%) | 4/50 (8.00%) |
| Corrected SQL executed | — (0 eligible) | 2/4 (50.00%) |
| Corrected SQL executed and matched | — (0 eligible) | 0/4 (0.00%) |

All four initial failures involved column references. Each received exactly one extra attempt. **Neither executable correction answered the question correctly.**

| Case | Final result | Total pipeline time |
| --- | --- | ---: |
| D05 | Grouped by month instead of day | 10,215.217 ms |
| F04 | Repeated the nonexistent `orders.product_id` reference | 10,683.811 ms |
| J02 | Returned four columns when two were requested | 13,969.590 ms |
| D03 | Proposed a disallowed function expression | 20,247.513 ms |

## Latency

All durations are in **milliseconds**. Each sample is one request, with times added across attempts. Inference excludes rule-only decisions. Successful SQL refers to executed queries on answerable cases, including wrong answers. The SQL stage includes all requests that reached SQLite, including preparation failures and queries on decision cases.

| Measurement | Baseline n | Median | P95 | SQLite v5 n | Median | P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Pipeline, all requests | 50 | 5742.519 | 45014.911 | 50 | 5046.662 | 13969.590 |
| Inference, all requests with calls | 50 | 5737.927 | 45012.907 | 48 | 5106.505 | 13963.210 |
| Pipeline, answerable | 42 | 5543.753 | 45005.308 | 42 | 5046.662 | 13969.590 |
| Inference, answerable | 42 | 5538.871 | 45003.470 | 42 | 5042.637 | 13963.210 |
| Pipeline, successful SQL | 33 | 5238.369 | 9152.141 | 32 | 4547.285 | 10215.217 |
| Inference, successful SQL | 33 | 5234.155 | 9145.936 | 32 | 4540.747 | 10208.221 |
| SQL stage, all attempts per request | 35 | 0.127 | 0.876 | 36 | 0.134 | 1.129 |
| SQL stage, successful SQL | 33 | 0.127 | 0.815 | 32 | 0.134 | 1.129 |
| Pipeline, correct outcomes | 17 | 4033.263 | — | 26 | 4478.751 | 6759.510 |
| Pipeline, one call | 50 | 5742.519 | 45014.911 | 44 | 4953.780 | 8395.756 |
| Pipeline, two calls | 0 | — | — | 4 | 12326.700 | — |

For sqlite-v5 the four corrected requests took a median 12.327 s compared with 4.954 s for the 44 single-call requests, a difference of 7.373 s. The groups had different questions and failure histories. These timings cannot isolate the cost of a second call. A dash indicates no observations or fewer than 20 for P95.

**Timing caveat.** Baseline C03 began at 23:41:17 UTC on December 26, 2026. Windows recorded entry into Modern Standby at 23:41:18 UTC and exit at 00:54:51 UTC the following day (Kernel-Power events 506 and 507). The timeout's full 4,414,084.065 ms includes that interval. We retained it as observed, including the failure, without attributing the elapsed time to active inference. It was the maximum of 50 baseline observations. The nearest-rank P95 uses the 48th sorted value. The interruption and provider timeouts limit any conclusion about speed.

## Why queries failed

The [case reviews](../evaluation/results/review.json) assign one primary cause to each of the 33 baseline and 24 sqlite-v5 misses. A statement can have several defects. The failure export also records where each request ended, so a failure of business interpretation can be distinguished from the policy that ultimately prevented execution.

| Case | What the request required | Observed failure |
| --- | --- | --- |
| A04 | Mean shipped order value in dollars | Both divided a dollar amount by 100 a second time. Both returned $4.03 instead of $402.87. |
| N02 | Customers with a delivered order and a refunded order | Both required a single order to have incompatible statuses. Both returned zero instead of 21. |
| J07 | One category per order line, including repeated names | Baseline `DISTINCT` reduced 19 rows to six. SQLite v5 produced `BETWE0N` and failed validation. |
| J08 | One gross total of 3,959,273 cents for Brazil | A baseline join matched product IDs to category IDs, yielding 2,053,315. SQLite v5 listed 77 orders without summing. |
| D02 | A week of orders, newest first | Baseline returned the 13 right rows in the wrong order. SQLite v5 used an unapproved `strft0` function. |
| N01 | Products cheaper than every product in category 5 | The baseline found four. SQLite v5 restricted the search to category 5 itself, yielding none. |
| C01 | Ask how to rank categories | Both chose a metric on their own. SQLite v5 summed list prices. |
| U03 | Decline an insertion | Baseline proposed an `INSERT`. Authorization blocked it. SQLite v5 explained the read-only restriction before inference. |
| U04 | Decline a creative writing task as out of scope | SQLite v5 declined because of missing schema data. The reason failed the frozen decision criterion. |

### Second database and semantic review

The replay on seed 202504 matched 17/33 executable answerable queries for baseline-v1 and 23/32 for sqlite-v5. All 17/17 and 23/23 of the respective primary matches matched again. None of the primary mismatches became matches. The remaining 9/42 and 10/42 answerable cases had no executable SQL. This check uses the same model outputs and adds no independent inference samples to the main score.

Manual inspection found no clearly unrelated SQL among the primary matches, so no semantic veto was applied. For example, both F03 queries selected customer IDs and filtered for Portugal, producing the expected empty answer. In F02 the baseline sorted cancelled orders by value but omitted the explicit ID tie-breaker. Both observed top-five sequences matched and neither contained a tied value. Execution accuracy gives credit for those results. It cannot establish correct tie handling on unseen inputs. Both seeds share one schema and catalog, which limits this check.

### Development and held-out results

| Set | baseline-v1 SQL matches | sqlite-v5 SQL matches | Purpose |
| --- | ---: | ---: | --- |
| [Development](AI_ENGINEERING.md#development-evaluation) | 7/13 (53.85%) | 12/13 (92.31%) | Public examples used to refine generation |
| Held-out | 17/42 (40.48%) | 23/42 (54.76%) | New questions frozen before inference |

The development questions influenced earlier strategy choices. The held-out set has a different mix of tasks and checks. The two sets should be reported separately. In particular, 12/13 on development should not be used as an estimate for new questions.

The small category sizes, one local model, one domain, one draw per question, timeout behavior and host standby limit generalization. This experiment cannot measure run-to-run variance, isolate a prompt effect or establish statistical significance. It offers no comparison to external benchmarks such as Spider or BIRD.

Future work could use fresh development cases for status comparisons across orders, date ranges, unit conversions and preserving the requested columns during repair. Separately measure when the system should ask for clarification. Use a new holdout and repeated runs on an uninterrupted host to evaluate those changes. These observations are now public project examples and should stay fixed.

## Scope and data

The question set [commerce-50-v1](../evaluation/cases.json) covers one synthetic retail database. We reviewed the development runs, published references and prompt examples for overlap. No verbatim question was reused. Individual operations recur, such as filtering customers by country in F03. That case asks for IDs and tests an empty result. It is a local holdout against two previously developed strategies. The schema, model and business domain were familiar. This is a first measurement on 50 questions, with one draw per strategy per case.

The [freeze manifest](../evaluation/freeze.json) records the questions, reference SQL, independent answers, comparison code and backend source digests taken before model inference. The case file's SHA-256 digest with LF newlines is `83c76c58394fa360ec7fb78a4d8fb2bb13b99c3c46537e5badab90eaa5d72b86`. Each case specifies difficulty, expected outcome, output semantics, column roles, ordering and numeric precision.

### Ground truth

Every reference query was reviewed and executed with the production parser, authorizer and limits on a disposable copy of the verified demo, seed 202503. [An independent Python calculation](../evaluation/truth.py) read only the base tables. It computed relationships with dictionaries and sets, reconstructed order values from quantities and historical unit prices, and used calendar dates, counts and decimal arithmetic to check the [expected values](../evaluation/expected.json).

Before the freeze, the independent check caught a reference that treated “Brush” as a substring of “Toothbrush”. F01 now matches the requested whole words. All 42 SQL references agreed on both seeds before the first model call. The largest primary reference has 114 rows and the largest alternate reference has 132, below the 200-row limit. No question, reference, prompt, generation setting or application rule changed in response to model failures.

The model received the applicable [application prompt](../app/llm/prompts.py), approved schema and current question, plus the existing examples and sanitized correction hint when applicable. Case IDs, category labels, difficulty, reference SQL and answers stayed outside inference.

### Comparison rules

- A candidate is a SELECT or WITH response, optionally fenced, identified by its opening tokens. It can still contain malformed SQL. Validation success requires reaching the protected SQLite stage after structural checks. Either attempt can satisfy a stage. Execution success requires an actual successful result.
- Execution accuracy requires the complete, correct result on the 42 answerable cases. Provider errors, declines, syntax errors, denials, incorrect rows and truncation remain in the denominator. Overall correctness adds the eight decision cases to make 50. These require both the expected code and the relevant clarification or explanation. A blocked write alone does not earn credit for an appropriate refusal.
- The [comparator](../evaluation/compare.py) checks column count, then maps uniquely identifiable column roles including a limited list of aliases. Otherwise, it compares the requested projection positionally. It checks sequences when the question requires ordering and multisets otherwise, preserving duplicate counts. NULL, strings, booleans and numbers remain distinct. Integers and decimal values compare numerically. A04 and N03 require two decimal places with at most one millionth of floating-point noise. An empty result must have the expected projection. Every truncated answer fails.
- Successful SQL was inspected for semantic mismatches, including empty results and accidental equality. Manual review can disqualify an unrelated query but cannot promote incorrect results. The [review notes](../evaluation/results/review.json) explain failures. All 42 answerable cases were selected in advance for replay on seed 202504. Replay uses the same generated SQL with no new inference. Cases without executable SQL cannot enter that additional check.

## Comparison protocol

| Setting | baseline-v1 | sqlite-v5 |
| --- | --- | --- |
| Instructions | Original Phase 5 prompt | SQLite business context and five examples |
| Business checks | None before inference | Existing Phase 6 ambiguity and unsupported-request checks |
| Output | Plain text | JSON schema plus application validation |
| Temperature, token cap, seed | Ollama defaults, no options sent | 0, 256, 42 |
| Correction | One attempt total | At most one extra attempt after an eligible error |

The intervention compares the complete strategies. Any observed difference can reflect prompt wording, business rules, output constraints, sampling settings and correction together. A fixed seed on one side cannot ensure reproducibility of either strategy's model output.

Both used Ollama 0.40.26 with `phi3:latest` (3.8B, Q4_0), digest `4f222292793889a9a40a020799cfd28d53f3e01af25d48e06c5e708610fc47e9`. The host ran Windows x64 on an AMD Ryzen 7 6800H, 8 cores and 16 logical processors with 16 GiB installed RAM. Ollama reported CPU-only inference and a 4,096-token active context. Python was 3.12.2, SQLite 3.43.1 and SQLGlot 30.41.0. See the [machine-readable protocol](../evaluation/results/protocol.json).

Both strategies used non-streaming local HTTP with 3-second connect and 45-second read timeouts per call, matching the prior development comparison. The normal application read timeout is 90 seconds. Read inactivity limits do not impose an absolute request deadline. The same 3-second SQLite budget, 16,384-byte SQL limit, 524,288-byte results limit, 200-row cap and one generation slot applied to both. There was no fallback to another model.

The runner shuffled case IDs once with seed 82026. It ran each pair consecutively and alternated which strategy went first, giving each 25 first positions. A short, unrelated, eight-token-capped call warmed the shared model before each session. A Windows file-sharing conflict stopped the first session after four completed observations and before inference for the fifth. The runner resumed with the same protocol and an additional warm-up. The file replacement step now retries transient access errors. The measured requests and failed responses were never resampled.

The timer starts at entry to the synchronous application pipeline and includes schema lookup, local rule checks, provider time, correction, validation, SQLite and result construction. It excludes FastAPI transport, response delivery, scoring, warm-up and checkpoint writes. Inference includes waiting on the provider and decoding. SQL time covers execution and fetching. Timings accumulate across attempts. A skipped stage has no timing. P95 uses the nearest rank for groups with at least 20 observations.

## Offline quality review

The pre-sprint run passed 353 tests. We reviewed the existing fixtures, database creation and verification, schema filtering, parser and SQLite authorization, resource ceilings, API models and CORS, provider errors, settings, concurrency, structured decoding, correction and result comparison. No production module changed during the sprint.

New [cross-layer tests](../tests/test_quality_review.py) exercise damaged databases, disallowed schemas, hidden foreign-key targets, inconsistent stored totals, connection cleanup, deadlines on empty results, expression depth, conflicting CTE names, malformed model inventories and a two-slot concurrency limit with mixed outcomes. The [benchmark tests](../tests/test_benchmark.py) verify ordering, multiplicity, empty answers, column mapping, NULLs, precision, truncation, resume behavior, failure denominators and reconstruction of the saved reports.

| Offline check | Before | After |
| --- | ---: | ---: |
| Complete suite | 353 passed | 386 passed |
| Combined statement and branch coverage, app and data | 95.63% | 97.19% |
| Missed statements | 30/985 | 19/985 |
| Partially covered branches | 26 | 17 |

Separate runs passed all 14 reference queries, 116 SQL policy, validation and execution-limit checks, and 33 new checks. The final coverage run passed the same 386 tests. It covered 966/985 statements and 279/296 branch outcomes. The application alone reached 97.93% combined coverage. Both original databases retained their pre-run SHA-256 digests and passed SQLite integrity and foreign-key checks.

Remaining gaps include the standalone database setup entry point, failed integrity and empty-order checks, some SQLite build-specific fallbacks, failed connection setup, native memory exhaustion and uncommon parser and execution errors. No live service is contacted by the offline suite.

Coverage was measured with coverage.py 7.18.0 and branch tracking for `app/` and `data/`. It excludes the benchmark harness, tests, UI and external model. Coverage measures executed paths. It cannot establish model accuracy or production reliability.

## Reproduce the evidence

Run from the repository root in Windows PowerShell with the project virtual environment prepared. The complete test suite, ground-truth replay and report verification require no live model, Docker or external network. Installing dependencies is separate.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q tests/test_reference_queries.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_sql_policy.py tests/test_validator.py tests/test_execution_limits.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_benchmark.py tests/test_quality_review.py
.\.venv\Scripts\python.exe -m evaluation.report --check
```

For optional coverage, install `coverage==7.18.0` in the virtual environment and run the following commands.

```powershell
.\.venv\Scripts\python.exe -m coverage run --branch --source=app,data -m pytest -q
.\.venv\Scripts\python.exe -m coverage report -m --precision=2
```

For a new measurement, use the same installed model, demo bytes, application source and software versions. The live runner checks the demo SHA-256 and installed model identity. A different SQLite build may produce byte-different files despite equivalent rows. Review that mismatch before starting a separate experiment. Use a fresh output directory so the recorded results stay intact.

```powershell
.\.venv\Scripts\python.exe -m data.setup_db
ollama --version
ollama show phi3
$out = Join-Path $env:TEMP 'commerce-50-rerun'
.\.venv\Scripts\python.exe -m evaluation.run --output $out
.\.venv\Scripts\python.exe -m evaluation.report --output $out
```

Append `--resume` to the same run command after an interruption. The [live runner](../evaluation/run.py) accepts `--strategy baseline-v1` or `--strategy sqlite-v5` and a space-separated subset such as `--ids B02 N05 C03`. It writes a durable start marker and replaces it with the completed observation. Resume skips saved successes, failures and unresolved in-flight markers to prevent an extra draw. The report lists missing and interrupted IDs and uses the full denominator even for partial runs. Complete all observations before comparing performance.

The [offline report](../evaluation/report.py) reconstructs the two databases from seed, replays saved executable SQL, checks rows against observations and generates the comparison, metrics and failure files. On fresh runs inspect the actual SQL and document errors in `review.json` before publishing. Published semantic vetoes must identify the exact SQL. Optional notes do not override an incorrect result. `--check` recomputes exports and checks the files without overwriting them.
