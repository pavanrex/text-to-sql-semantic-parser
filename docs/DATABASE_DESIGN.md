# E-commerce database design

The application uses `data/demo.db` by default. If present locally, the legacy Phase 2 file `data/database.db` can be selected explicitly. It is absent from the repository and review archive. Both files and their SQLite sidecars are ignored by Git. The schema and seed generator are the reproducible source of the demo.

## Initialize and select a database

Use the tested Python 3.12 runtime with SQLite 3.37 or newer for STRICT tables. From the repository root in Windows PowerShell, use the prepared virtual environment or create one first.

```powershell
if (-not (Test-Path .\.venv\Scripts\python.exe)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Remove-Item Env:TEXT_TO_SQL_DB_PATH -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -m data.setup_db
.\.venv\Scripts\python.exe -m data.setup_db
```

The first invocation creates the demo if needed. The second verifies it without changing any rows. The original `python data/setup_db.py` entry point also works. Setup needs only Python's standard library.

[The shared path helper](../app/config.py) resolves the target at call time. The optional path passed to `initialize_database(path, seed=...)` takes precedence over `TEXT_TO_SQL_DB_PATH`, which takes precedence over the default. Absolute paths are accepted. Relative paths start at the project root even when launched from another directory. The parent directory must exist. Missing application databases raise an error instead of creating a blank file. Restart a running server after changing its environment.

```powershell
# Choose the existing legacy file for inspection. Do not initialize it.
$env:TEXT_TO_SQL_DB_PATH = 'data/database.db'
.\.venv\Scripts\python.exe -c "from app.schema.schema_loader import get_schema_text; print(get_schema_text())"

# Initialize a separate disposable database.
$env:TEXT_TO_SQL_DB_PATH = 'data/scratch.db'
.\.venv\Scripts\python.exe -m data.setup_db

# Return to the default demo.
Remove-Item Env:TEXT_TO_SQL_DB_PATH
```

### Safe initialization and intentional reset

1. Setup rejects the baseline path and aliases to the existing baseline file. Every project connection enables SQLite foreign keys. Setup holds a `BEGIN IMMEDIATE` transaction during inspection, creation, seeding and verification.
2. SQLite parses [schema.sql](../data/schema.sql) in memory. Setup uses its complete definitions for tables, indexes and triggers. It runs the statements individually on a fresh file so script execution cannot implicitly commit part of the seed.
3. A nonempty target must match those definitions. Missing or extra objects, changed constraints or differing stored DDL may cause rejection. An incompatible file is left intact. Setup performs no migrations. An existing compatible database keeps its data even when called with another seed.
4. Integrity, foreign keys, order presence and total checks must pass before commit. A failure rolls back the transaction. A failed first attempt may leave a zero-byte file that can be retried.

For an intentional reset, choose a fresh filename and retain the old one. To recreate the default at its original path, stop all processes using it first. The following commands archive a closed, standalone demo and refuse to proceed if SQLite sidecars are present. Never use them on the baseline.

```powershell
Remove-Item Env:TEXT_TO_SQL_DB_PATH -ErrorAction SilentlyContinue
if (Get-ChildItem -Path .\data\demo.db-* -ErrorAction SilentlyContinue) {
    throw 'SQLite sidecars exist. Keep the files together and use a fresh path instead.'
}
$archive = "demo-backup-$([guid]::NewGuid()).db"
Rename-Item -LiteralPath .\data\demo.db -NewName $archive -ErrorAction Stop
.\.venv\Scripts\python.exe -m data.setup_db
```

## Relationships and constraints

```mermaid
erDiagram
    users ||--o{ orders : places
    categories ||--o{ products : classifies
    orders ||--|{ order_items : contains
    products ||--o{ order_items : appears_in

    users {
        INTEGER id PK
        TEXT name
        TEXT country
        TEXT email UK
    }
    categories {
        INTEGER id PK
        TEXT name UK
    }
    products {
        INTEGER id PK
        TEXT name UK
        INTEGER category_id FK
        INTEGER price_cents
        REAL price "generated USD"
    }
    orders {
        INTEGER id PK
        INTEGER user_id FK
        TEXT date
        TEXT status
        INTEGER amount_cents
        REAL amount "generated USD"
    }
    order_items {
        INTEGER order_id PK,FK
        INTEGER product_id PK,FK
        INTEGER quantity
        INTEGER unit_price_cents
        REAL unit_price "generated USD"
    }
```

Each table is STRICT. All stored fields are required. Header IDs are integer primary keys. Foreign keys use SQLite's default NO ACTION, which rejects operations that leave dangling rows when enforcement is enabled.

| Table | Role and additional rules |
| --- | --- |
| `users` | Customer identity. Nonblank name and country, unique case-insensitive email with a basic shape check. A customer can have no orders. |
| `categories` | Shared product classification with a nonblank, case-insensitive unique name. |
| `products` | Each product belongs to one category. Nonblank, case-insensitive unique name and positive list price. |
| `orders` | One customer per order. The date must round-trip through SQLite as a valid ISO calendar day. Status must be pending, shipped, delivered, cancelled or refunded. |
| `order_items` | The pair `(order_id, product_id)` is the primary key of a WITHOUT ROWID table. Multiple units share a line. Quantity and historical unit price must be positive integers. |

An order is created at zero before its items are inserted. The diagram describes completed seed data. SQLite permits a temporarily empty header during editing, while setup rejects orders with no items.

### Prices and totals

USD amounts use integer cents. A 5% discount on 599 cents, for example, gives 569 cents after rounding. Discounts use integer arithmetic and round half up **once per unit** before multiplying by quantity. Each line retains its sale price independently of later catalog edits.

```text
line value in cents = quantity × unit_price_cents
orders.amount_cents = sum of all line values for that order
```

The stored header total is a deliberate convenience for aggregates and legacy queries. Three item triggers recompute it on insert, delete and update, including moves between orders. Two header triggers reject populated initial balances and conflicting total edits. A header with no lines has zero value. The order retains its gross value in every status. For delivered merchandise, use `status = 'delivered'`. Avoid summing the entire header value per joined line.

Generated virtual columns `price`, `unit_price` and `amount` expose dollars for compatibility with existing SQL such as `WHERE price > 400`. SQLite REAL values can approximate decimal fractions. Use `*_cents` for exact arithmetic and divide once for display. The legacy three-table database has only dollar fields.

### Indexes

| Index | Query pattern |
| --- | --- |
| `users_country_name(country, name)` | Filter by country and sort customers by name |
| `products_category_price(category_id, price_cents)` | Category joins, price ranges and category maxima |
| `products_price(price_cents)` | Catalog-wide price filters and ordering |
| `orders_user_date(user_id, date)` | Customer order histories and anti-joins |
| `orders_date(date)` | Calendar windows across statuses |
| `orders_status_date(status, date)` | Delivered orders within a date range |
| `order_items_product(product_id)` | Product lookup, units sold and products without purchases |

The item primary key already supports lookups by order. SQLite also indexes the unique email, category name and product name. No separate indexes repeat those keys.

## Synthetic dataset

[The generator](../data/seed.py) uses a local `random.Random(202503)`, a fixed catalog, fictional name combinations and reserved `example.test` addresses. Order ages are measured from 2025-12-31. Newer orders are pending or shipped. Older orders use weighted status choices. The generator ensures every active customer and available product appears, leaving deliberate gaps for LEFT JOIN and NOT EXISTS queries. No external data, network calls or current clock values affect generation.

### Observed default data

| Table | Rows | Verified characteristics |
| --- | ---: | --- |
| users | 100 | 10 countries, 90 buyers, 89 repeat buyers, 10 without orders |
| categories | 6 | Electronics, Home & Kitchen, Sports & Outdoors, Books & Stationery, Apparel, Personal Care |
| products | 50 | $4.50 to $1,099.99, 47 ordered and 3 never ordered |
| orders | 500 | All 24 months from 2024-01-01 through 2025-12-31 |
| order_items | 1,745 | 2–5 products per order, 1–5 units per line, 2,879 units, 453 discounted lines |

| Status | Orders | Gross order value (USD) |
| --- | ---: | ---: |
| Delivered | 421 | $234,810.92 |
| Cancelled | 42 | $22,332.18 |
| Refunded | 24 | $24,979.81 |
| Shipped | 11 | $4,431.58 |
| Pending | 2 | $171.55 |
| **All statuses** | **500** | **$286,726.04** |

## Development reference queries

Each case uses the default seed and shows ordered result rows as JSON arrays. Monetary outputs are cents. These examples are available to developers and separate from the [held-out benchmark](BENCHMARK_RESULTS.md). [The reference tests](../tests/test_reference_queries.py) run the following SQL verbatim against temporary databases. They compare both the query results and the listed rows with separate Python calculations over raw records, deriving every order value from its line items.

### Q01. Who are the first three customers by ID, and where are they from?

```sql
SELECT id, name, country FROM users ORDER BY id LIMIT 3;
```

Expected rows `[[1,"Mateo Kim","UK"], [2,"Mateo Brown","Brazil"], [3,"Kenji Wilson","India"]]`

### Q02. Which three customers from the USA have the lowest IDs?

```sql
SELECT id, name FROM users WHERE country = 'USA' ORDER BY id LIMIT 3;
```

Expected rows `[[25,"Leo Lopez"], [26,"Anya Novak"], [33,"Anya Malik"]]`

### Q03. Which products cost more than $400, most expensive first?

```sql
SELECT name, price_cents FROM products
WHERE price_cents > 40000 ORDER BY price_cents DESC, id;
```

Expected rows `[["Laptop",109999], ["Phone",64900], ["Pocket Projector",49900]]`

### Q04. What is the total value of delivered orders in cents?

```sql
SELECT SUM(amount_cents) FROM orders WHERE status = 'delivered';
```

Expected rows `[[23481092]]`

### Q05. How many orders are in each status?

```sql
SELECT status, COUNT(*) FROM orders GROUP BY status ORDER BY status;
```

Expected rows `[["cancelled",42], ["delivered",421], ["pending",2], ["refunded",24], ["shipped",11]]`

### Q06. Which customer IDs have no orders of any status?

```sql
SELECT u.id FROM users AS u
LEFT JOIN orders AS o ON o.user_id = u.id
WHERE o.id IS NULL ORDER BY u.id;
```

Expected rows `[[91], [92], [93], [94], [95], [96], [97], [98], [99], [100]]`

### Q07. Which three products have the most units in delivered orders?

```sql
SELECT p.name, SUM(i.quantity) AS units
FROM order_items AS i
JOIN products AS p ON p.id = i.product_id
JOIN orders AS o ON o.id = i.order_id
WHERE o.status = 'delivered'
GROUP BY p.id, p.name ORDER BY units DESC, p.id LIMIT 3;
```

Expected rows `[["Wireless Mouse",73], ["Jump Rope",70], ["Linen Apron",67]]`

### Q08. Which three customers spent the most on delivered orders?

```sql
WITH spending AS (
    SELECT user_id, SUM(amount_cents) AS cents
    FROM orders WHERE status = 'delivered' GROUP BY user_id
)
SELECT u.id, u.name, s.cents FROM spending AS s
JOIN users AS u ON u.id = s.user_id
ORDER BY s.cents DESC, u.id LIMIT 3;
```

Expected rows `[[88,"Alice Ali",748285], [68,"Zara Brown",714466], [40,"Hugo Brown",687553]]`

### Q09. Which products share the highest list price in their category?

```sql
SELECT c.name, p.name, p.price_cents FROM products AS p
JOIN categories AS c ON c.id = p.category_id
WHERE p.price_cents = (
    SELECT MAX(price_cents) FROM products WHERE category_id = p.category_id
)
ORDER BY c.id, p.id;
```

Expected rows `[["Electronics","Laptop",109999], ["Home & Kitchen","Coffee Grinder",6499], ["Sports & Outdoors","Camping Tent",18900], ["Books & Stationery","SQL Handbook",4899], ["Apparel","Rain Jacket",8900], ["Personal Care","Electric Toothbrush",5999]]`

### Q10. How many delivered orders were placed each month in Q1 2025, and what was their value?

```sql
SELECT strftime('%Y-%m', date) AS month, COUNT(*), SUM(amount_cents)
FROM orders
WHERE status = 'delivered' AND date >= '2025-01-01' AND date < '2025-04-01'
GROUP BY month ORDER BY month;
```

Expected rows `[["2025-01",24,1020513], ["2025-02",16,1564060], ["2025-03",18,463224]]`

### Q11. Which products have never appeared on an order?

```sql
SELECT p.name FROM products AS p
WHERE NOT EXISTS (SELECT 1 FROM order_items AS i WHERE i.product_id = p.id)
ORDER BY p.id;
```

Expected rows `[["Pocket Projector"], ["Weekly Planner"], ["Bath Salts"]]`

### Q12. How much delivered merchandise value came from each category?

```sql
SELECT c.name, SUM(i.quantity * i.unit_price_cents) AS cents
FROM categories AS c
JOIN products AS p ON p.category_id = c.id
JOIN order_items AS i ON i.product_id = p.id
JOIN orders AS o ON o.id = i.order_id
WHERE o.status = 'delivered'
GROUP BY c.id, c.name ORDER BY c.id;
```

Expected rows `[["Electronics",16372063], ["Home & Kitchen",1517716], ["Sports & Outdoors",2761826], ["Books & Stationery",838550], ["Apparel",1367825], ["Personal Care",623112]]`

### Q13. Which products have a list price above $2,000?

```sql
SELECT name FROM products WHERE price_cents > 200000 ORDER BY id;
```

Expected rows `[]`

### Q14. How many orders exceed the average value across all orders?

```sql
SELECT COUNT(*) FROM orders
WHERE amount_cents > (SELECT AVG(amount_cents) FROM orders);
```

Expected rows `[[135]]`

## Verification

Run these commands from the project root. The second command runs just the reference cases included in the first.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q tests/test_reference_queries.py
```

These Phase 3 results were observed on Windows with Python 3.12.2 and SQLite 3.43.1. See the [release checklist](RELEASE_CHECKLIST.md) for the current suite.

| Check | Observed result |
| --- | --- |
| Full offline suite | 55 passed, 0 failed, no collection errors |
| Reference subset | 14 passed, including joins, sorting, aggregation, subqueries, a CTE, date ranges and an empty set |
| Repeated setup | First run created the demo. Running the other entry point verified it with the same SHA-256 hash. Tests also preserved intentional edits and compared all rows for two fresh copies with the same seed. |
| SQLite checks | `PRAGMA integrity_check` returned `ok`, `PRAGMA foreign_key_check` returned no rows, and all 500 totals matched their lines |
| Baseline | The original file's SHA-256 was unchanged. Its three tables and USA query still worked with the override. |
| API | FastAPI imported successfully. An in-process POST to `/query` with a controlled generator returned HTTP 200, the SQL and the three unsold product names. |

The previous six print scripts now exercise the same operations with assertions. Collection makes no database or model calls. Temporary fixtures reproduce both database layouts, override the configured path and block unexpected Requests calls. The generator test supplies a simulated Ollama response. The pipeline tests supply trusted SQL before the existing cleanup, validation and execution steps. The suite requires neither Ollama nor Docker.

## Known limitations

- This is a fixed historical snapshot. Prices are in USD and status is a single snapshot per order. Taxes, shipping, partial returns, inventory and exchange rates are outside the dataset. The synthetic distributions support demonstrations without representing a real customer population.
- Only the original file supports the exact old `SELECT *` shape. Select named columns for stable output. The legacy schema has no category or line-item relationships.
- Setup verifies the stored schema and consistency, without repairing data or enforcing the original counts after user edits. The reference rows assume the unmodified default fixture. External SQLite tools must enable foreign keys on their own connections.
- The [read-only SQL controls](SQL_SAFETY.md) apply to application queries. Setup uses a separate trusted connection with write permission.
