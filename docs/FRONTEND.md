# Query Studio frontend

Query Studio is the React client for the local Text-to-SQL Semantic Parser. Use it to inspect the approved SQLite schema, ask a question and check the returned SQL alongside the rows. The browser sends a natural-language question. All generation, policy checks and execution remain in the [backend](BACKEND_ARCHITECTURE.md#api-contract).

![Live results for the first three customers](screenshots/retrieval.png)

## Run locally

The verified setup used Node.js 24.11.1, npm 11.6.2, Python 3.12.2 and a locally installed `phi3:latest`. Follow the [project installation instructions](../README.md#installation) to prepare the Python environment and Ollama. In PowerShell, start from the repository root with the project virtual environment activated.

```powershell
python -m data.setup_db
ollama list
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, start the client from the npm project.

```powershell
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open [Query Studio](http://127.0.0.1:5173/). Choose an example to populate the editor. Use **Run query** or Ctrl+Enter (Cmd+Enter on Mac). Plain Enter inserts a newline. **New query** clears the draft and output.

### Configuration

The default API base is `http://127.0.0.1:8000`. To change it, set `$env:VITE_API_BASE_URL = 'http://127.0.0.1:8001'` in PowerShell before starting Vite or making a production build. A same-origin path prefix also works behind a suitable proxy. Restart Vite after a change. Client variables are public. Keep credentials, provider settings and database paths out of them.

The API allows browser origins `http://127.0.0.1:5173` and `http://localhost:5173` by default. The strict port prevents an unnoticed switch to a different origin. A custom frontend origin needs a corresponding explicit backend CORS entry. No CORS policy changed in Phase 9. Use the workspace locally with synthetic data.

## Architecture

The application uses React state and refs. There is no persisted query history, global store or direct browser connection to SQLite or Ollama.

| File | Responsibility |
| --- | --- |
| [App.tsx](../frontend/src/App.tsx) | Responsive layout, draft, verified example prompts, keyboard submission, current request and reset |
| [Connection.tsx](../frontend/src/Connection.tsx) and [useConnection.ts](../frontend/src/useConnection.ts) | Header indicators, concurrent probes, refresh and cleanup |
| [SchemaExplorer.tsx](../frontend/src/SchemaExplorer.tsx) | Search, expand and collapse approved tables, display column types, generated fields and key relationships |
| [api.ts](../frontend/src/api.ts) | Configurable HTTP transport, JSON parsing, abort signals, timeouts and public errors |
| [contracts.ts](../frontend/src/contracts.ts) | TypeScript models and runtime validation of otherwise unknown JSON |
| [Output.tsx](../frontend/src/Output.tsx) | Status, error and clarification views, SQL, timings, results and export controls |
| [format.ts](../frontend/src/format.ts) | SQL display tokens, duration units and CSV fields |
| [index.css](../frontend/src/index.css) | Tailwind layers, responsive layout, overflow handling and focus styling |

### API integration

The client follows the running [OpenAPI document](http://127.0.0.1:8000/openapi.json), including the [Phase 6 generation metadata](AI_ENGINEERING.md#model-and-configuration).

| HTTP request | Handling |
| --- | --- |
| `GET /health` | A valid `ok` response indicates a reachable backend. |
| `GET /ready` | Checks the database, Ollama and installed model. A 503 `not_ready` body retains dependency status and the sanitized message. |
| `GET /schema` | Displays only returned tables and columns. A schema failure offers a retry. Names, primary keys, declared types and foreign-key targets come from this response. |
| `POST /query` | Sends only `{"query":"…"}` with trimmed text. Checks the echoed question, SQL, columns, row widths, cell types, returned count, truncation flag and available metadata. |

Connection checks run on mount and when refreshed. Submission requires a healthy, ready backend and a nonblank question. A schema endpoint failure is shown separately. Browser time limits are eight seconds per probe and 210 seconds per query. The latter allows for the default two possible model attempts and overhead. Custom backend timeouts may exceed it. The browser never retries a query automatically.

The original prototype compiled but failed lint on `any[]`. It used a fixed URL, assumed every response contained rows, ignored HTTP failures and confused empty answers with the initial state. The current API returns ordered arrays. A cell can be text, a finite number or null. The table matches cells by position, retains repeated names and rows and uses no automatic currency formatting. Successful responses must include the request ID, row count and truncation status. Missing optional display details use a dash.

### Query states and accuracy

- **Idle** shows an empty workspace. Examples insert questions only. The four examples are from the [development cases](../development/cases.json) and assume the expanded demo schema.
- **Running** clears the previous result, locks the submitted draft and disables duplicate submissions. **Stop waiting** aborts the browser fetch and retains the draft. Resetting or leaving the page invalidates the request. Its eventual response cannot replace a newer answer. The server may still be busy.
- **Executed** shows the returned SQL, ordered rows and actual count. Visual line breaks and syntax colors do not change the string used by **Copy SQL**. There is no SQL editor or SQL execution endpoint in the client. Editing the draft clears the previous successful answer.
- **Empty** retains column headings and displays zero rows. **Truncated** explicitly limits the displayed and exported rows to the returned subset.
- **Clarification** displays the exact request for information. **Revise question** returns focus to the original input. Submit a complete revised question because the server has no conversational memory.
- **Failure** replaces the result with a code-specific heading, sanitized message and available request ID. Provider, client and SQL deadline timeouts have separate messages. The UI distinguishes refusals, invalid SQL, policy blocks, busy responses, invalid requests, unavailable services and unexpected errors. Raw error pages are never inserted into the page.

**Details** reports backend timing, model, strategy, attempts, correction and request ID. Server total excludes delivery to the browser. Correction records whether a second attempt executed. Review the query's meaning before relying on the result. The [held-out benchmark](BENCHMARK_RESULTS.md) measured **23/42 (54.76%)** execution accuracy for `sqlite-v5`.

### Accessibility and export

Native labels, buttons, headings, disclosure controls and table headers support keyboard navigation. Status and alert regions announce outcomes. Readiness uses text as well as color. The sidebar switches to a modal dialog below 768 CSS pixels. Escape closes it. Long values wrap, wide tables scroll inside a focusable region and spinning indicators respect reduced motion.

CSV is generated locally from the displayed columns and rows, with a UTF-8 byte order mark, CRLF records and quoted text. Embedded quotes are doubled. Formula-like text and headings receive a leading apostrophe, including common whitespace and control-character prefixes. Numeric negatives stay numeric. Null is an empty field. A truncated result downloads as `returned-rows.csv`. CSV readers vary in how they interpret empty cells and text, so keep the API response for exact types.

## Automated checks

Run inside `frontend/` after `npm ci`. Tests use installed Microsoft Edge on Windows by default. If Edge is unavailable, install the Playwright Chromium browser once and choose it in the test shell.

```powershell
npx playwright install chromium
$env:PW_CHANNEL = 'chromium'
```

Other platforms default to Playwright Chromium. An installed Chrome can be selected with `PW_CHANNEL=chrome`. Browser installation may require a network connection. The tests themselves use a separate Vite test server on loopback port 4173 with its own cache and intercepted `/mock-api` requests. They require neither Ollama nor a backend server.

```powershell
npm run build
npm run lint
npm test
```

For the offline backend suite and benchmark replay, return to the repository root with the Python environment activated.

```powershell
python -m pytest -q
python -m evaluation.report --check
```

| Check | Observed result |
| --- | --- |
| Fresh `npm ci` | 244 packages installed. npm reported zero vulnerabilities on this install. |
| TypeScript and Vite production build | Passed. Main JavaScript 220.48 kB, 70.44 kB gzip. |
| ESLint | Passed. |
| [Contract and formatter tests](../frontend/tests/contracts.spec.ts) | 4 passed. |
| [Mocked browser tests](../frontend/tests/workspace.spec.ts) | 9 passed. |
| Backend tests | 386 passed. |
| Frozen report verification | Matched the stored exports. Both original database files and all benchmark files retained their pre-phase SHA-256 hashes. |

Controlled tests exercised malformed responses, HTML-like text, duplicate rows and headings, NULLs, truncation, long cells, zero rows, clipboard-independent CSV serialization, unavailable dependencies, retry, error codes and clarification. A simulated delayed response ignored cancellation to exercise the stale-response guard. A separate test expired the browser timer immediately.

### Dependency review

The root npm pair had no scripts or workspace and only duplicated PostCSS, Autoprefixer and a different major version of Tailwind. It was removed. Use only the [frontend manifest](../frontend/package.json) and [lockfile](../frontend/package-lock.json). The original lockfile lacked two transitive entries for the optional Rolldown WASM binding. Regenerating it resolved the missing peers. The initial clean install then reported 21 npm advisories. Compatible lockfile fixes moved Vite from 8.0.8 to 8.4.6, PostCSS from 8.5.10 to 8.5.35 and typescript-eslint from 8.58.2 to 8.77.0 within the original ranges. The updated dependency graph no longer needs the old `@emnapi` entries.

React, TypeScript and Tailwind stayed on their existing locked versions. Lucide supplies consistent SVG controls and Fontsource supplies local Inter files. Neither requires a third-party request at runtime. Playwright is a development dependency for browser tests and verification.

## Live browser verification

On December 26, 2026, headless Microsoft Edge ran the workspace against local Vite, FastAPI, the protected demo database and Ollama with Phi-3. Health, readiness, schema and OpenAPI returned successfully. The browser displayed five tables and the model-ready state. Search, expansion, collapse, mobile drawer open/close, keyboard submission, disabled loading controls and exact clipboard contents were checked.

The following are observations from the final live checks. Times come from `metadata.total_ms`. They are illustrative single requests. The four example results matched the development references, and the rendered headers and cells matched the HTTP bodies.

| Live check | Observed result | Server total |
| --- | --- | ---: |
| [First customers](screenshots/retrieval.png) | 200, IDs 1, 2 and 3 with names and countries | 3,283.764 ms |
| [Products over $400](screenshots/filtering.png) | 200, Laptop, Phone and Pocket Projector | 3,032.860 ms |
| [Orders by status](screenshots/aggregation.png) | 200, five groups with counts 42, 421, 2, 24 and 11 | 2,439.977 ms |
| [Laptop category](screenshots/join-details.png) | 200, Laptop and Electronics under two separate `name` headings | 4,405.709 ms |
| [Customers in Portugal](screenshots/empty.png) | 200, one `id` heading and zero rows | 2,599.133 ms |
| [Unspecified revenue](screenshots/clarification.png) | 422, asked whether to include every status or only delivered orders | — |
| [Category insertion](screenshots/unsupported.png) | 422, read-only refusal | — |

Additional captures show the [initial workspace](screenshots/workspace.png), [loading state](screenshots/loading.png), [phone results](screenshots/mobile.png) and [phone schema drawer](screenshots/mobile-schema.png). These images came from the live app. Page widths from 320 through 1440 CSS pixels were checked, including tablet sizes. No horizontal page overflow was observed on the tested aggregation view.

### Known limitations

The viewport checks used desktop Edge emulation. Physical devices, other browser engines and screen-reader combinations remain unverified. Clipboard access depends on a secure context and browser permission. Readiness reflects the last check and can become stale. Use refresh after starting or changing the server. Browser cancellation does not guarantee the provider stopped. The demo examples can fail on other schemas or with different model outputs. A valid query can still choose the wrong filters, units or aggregation.
