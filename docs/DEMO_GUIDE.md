# A two-minute tour of Query Studio

**Goal** — Show how a question becomes a checkable SQL result, then show when the application asks for more information or declines a request. Allow about 2½ minutes, plus initial setup.

## Before presenting

Start Docker Desktop in Linux container mode and run Ollama on the host. Check `ollama list` for `phi3:latest`. If needed, run `ollama pull phi3` once. From the repository root, start the services.

```sh
docker compose up --build -d --wait
```

Open [Query Studio](http://127.0.0.1:8080/). Look for **Backend online** and **Model ready**. If either check fails, inspect [readiness](http://127.0.0.1:8080/api/ready) and [troubleshooting](DEPLOYMENT.md#troubleshooting). The first model call can be slow. Use the saved captures below if live inference is unavailable and identify them as earlier observations.

## Speaking script

Select an example to fill the editor, then select **Run query** or press **Ctrl+Enter**. Each submission stands alone. These are [development examples](../development/cases.json). Model responses can vary.

| Time | Show and check | Suggested narration |
| --- | --- | --- |
| 0:00–0:15 | Open the [workspace](screenshots/workspace.png). Search the schema for `category_id` and clear the search. | “This is a synthetic store. The schema shows how a product points to its category. In a moment we’ll check whether the model uses that relationship.” |
| 0:15–0:45 | Run **First customers**. Find `ORDER BY` and `LIMIT 3` in [the SQL](screenshots/retrieval.png). | “The model runs locally through Ollama. It receives the approved schema and my question. I can inspect the statement and check which three rows it selected.” |
| 0:45–1:10 | Run **Orders by status**. Inspect [the five groups](screenshots/aggregation.png), then select **Export CSV**. | “We’re counting orders, so there’s no need to join order items. The five counts add up to 500. The CSV contains the returned rows and their column labels.” |
| 1:10–1:35 | Run **Product category**. Open [Details](screenshots/join-details.png) below the SQL. | “The join follows the key we saw earlier. Both columns are called name. Keeping values in column order preserves both. Details shows the model, attempts, timings and request ID.” |
| 1:35–2:00 | Select **New query** and submit “What was our revenue?” Then submit “Change the status of order 9 to delivered.” | “Revenue needs a decision about which statuses count. Updates are outside this app’s scope. These two requests stop before inference. Any generated SQL still has to pass the parser and an independent SQLite authorizer on a read-only connection.” |
| 2:00–2:25 | Open the [held-out results](BENCHMARK_RESULTS.md) and point out the date category. | “On 42 new SQL questions, correct answers rose from 17 to 23. Including clarification and refusal, 26 of 50 outcomes were correct. Both strategies missed every date question. That’s why I inspect the SQL even when it runs.” |

## What to expect

| Exact question | Verified behavior |
| --- | --- |
| List the id, name and country of the first three customers ordered by id. | 1 · Mateo Kim · UK, 2 · Mateo Brown · Brazil, 3 · Kenji Wilson · India. |
| Show each order status and the number of orders in it, sorted by status. | Cancelled 42, delivered 421, pending 2, refunded 24, shipped 11. Export produces `query-results.csv` with the two headers and five rows. |
| Show the product name and category name for the product named Laptop. | One row, `Laptop` and `Electronics`. The observed join matched `categories.id` to `products.category_id`. |
| What was our revenue? | HTTP 422 `clarification_required`. [The UI asks](screenshots/clarification.png) whether to include all statuses or only delivered orders. |
| Change the status of order 9 to delivered. | HTTP 422 `unsupported` with a read-only explanation. No SQL runs. The [earlier insertion example](screenshots/unsupported.png) shows the same refusal for a different write request. |

The [live SQL and results](DEPLOYMENT.md#live-queries-through-the-production-ui) include the three successful examples. The [release recording notes](PROJECT_EVIDENCE.md#recorded-demonstration) cover the separate browser capture. The recording shows the app only. Use the script for narration and the benchmark close.

When finished, run `docker compose down`. This leaves host Ollama and its model in place.
