"""Independent ground truth and freeze checks for the fixed synthetic holdout."""

import hashlib
import json
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from app.config import DEMO_DB, PROJECT_ROOT, Settings
from app.database import metadata_connection
from app.executor.sql_executor import execute_query
from data.seed import DEFAULT_SEED
from data.setup_db import initialize_database
from development.evaluate import DEMO_HASH, digest, rows_match

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "cases.json"
MANIFEST = ROOT / "freeze.json"
SECOND_SEED = 202504
STRATEGIES = ("baseline-v1", "sqlite-v5")
DISTRIBUTION = {
    "basic retrieval": 5, "filtering and sorting": 7, "aggregations": 8, "joins": 10,
    "nested queries and CTEs": 7, "date-based analysis": 5, "ambiguous": 4, "unsupported": 4,
}


def fingerprint(path):
    # Ignore only platform newline conversion on checkout.
    return hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()


def load_cases():
    cases = json.loads(DATA.read_text(encoding="utf-8"))
    if (Counter(c["category"] for c in cases) != DISTRIBUTION
            or len({c["question"].casefold() for c in cases}) != 50
            or len({c["id"] for c in cases}) != 50):
        raise ValueError("Invalid holdout composition")
    return cases


def independent(settings):
    """Read base columns only. No SQL joins, aggregates, generated dollars or header totals."""
    with metadata_connection(settings.limits, settings.db_path) as conn:
        users = {i: (name, country) for i, name, country in conn.execute("SELECT id,name,country FROM users")}
        products = {i: (name, cat, cents) for i, name, cat, cents in conn.execute(
            "SELECT id,name,category_id,price_cents FROM products")}
        cats = dict(conn.execute("SELECT id,name FROM categories"))
        orders = {i: (user, date.fromisoformat(day), status) for i, user, day, status in conn.execute(
            "SELECT id,user_id,date,status FROM orders")}
        lines = list(conn.execute("SELECT order_id,product_id,quantity,unit_price_cents FROM order_items"))

    def average(values, divisor=1):
        value = Decimal(sum(values)) / (len(values) * divisor)
        return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    money, line_counts, tablets = Counter(), Counter(), Counter()
    prices, basket, history, february = (defaultdict(set) for _ in range(4))
    for order, p, qty, price in lines:
        money[order] += qty * price
        line_counts[order] += 1
        prices[p].add(price)
        basket[order].add(products[p][0])
        if products[p][0] == "Tablet":
            tablets[users[orders[order][0]][1]] += qty
    countries = Counter(country for _, country in users.values())
    category_sizes = Counter(cat for _, cat, _ in products.values())
    days, shipped, last = Counter(), Counter(), {}
    for order, (user, day, status) in orders.items():
        days[day] += 1
        history[user].add(status)
        last[user] = max(last.get(user, day), day)
        if status == "shipped":
            shipped[users[user][1]] += 1
        if (day.year, day.month) == (2024, 2):
            february[user].add(day)
    catalog = [price for _, _, price in products.values()]
    cancelled = sorted((i for i, (_, _, s) in orders.items() if s == "cancelled"),
                       key=lambda i: (-money[i], i))
    phone_buyers = {u for i, (u, _, s) in orders.items() if s == "cancelled" and "Phone" in basket[i]}
    apparel = {p for o, p, _, _ in lines
               if orders[o][2] == "refunded" and cats[products[p][1]] == "Apparel"}
    floor = min(c for _, cat, c in products.values() if cat == 5)
    return {
        "B01": [(n,) for n in cats.values()],
        "B02": [(orders[237][1].isoformat(), orders[237][2])],
        "B03": [(country,) for country in countries],
        "B04": [(cat, price) for name, cat, price in products.values() if name == "Rain Jacket"],
        "B05": [(p, q) for o, p, q, _ in lines if o == 17],
        "F01": sorted((n,) for n, _, _ in products.values() if {"Mouse", "Brush"} & set(n.split())),
        "F02": [(o, money[o]) for o in cancelled[:5]],
        "F03": [(u,) for u, (_, c) in users.items() if c == "Portugal"],
        "F04": sorted((n,) for n, _ in users.values() if n.split()[-1] == "Wilson"),
        "F05": [(products[p][0],) for p in sorted(products, key=lambda p: (products[p][2], p))
                if products[p][1] == 2 and 1000 <= products[p][2] <= 3000],
        "F06": sorted(((o,) for o, (_, _, s) in orders.items() if s in {"pending", "shipped"}), reverse=True),
        "F07": sorted((o, q) for o, p, q, _ in lines if p == 3 and q >= 3),
        "A01": [(min(catalog), max(catalog))],
        "A02": sorted(((c, n) for c, n in countries.items() if n >= 10), key=lambda r: (-r[1], r[0])),
        "A03": [(sum("refunded" in s for s in history.values()),)],
        "A04": [(average([money[o] for o in orders if orders[o][2] == "shipped"], 100),)],
        "A05": [(sum(q for o, _, q, _ in lines if o == 128),)],
        "A06": [(o,) for o, n in line_counts.items() if n == 5],
        "A07": [(min(prices[2]), max(prices[2]))],
        "A08": sorted(category_sizes.items(), key=lambda r: (r[1], r[0])),
        "J01": [(o, users[orders[o][0]][1]) for o in (15, 30, 45)],
        "J02": [(products[p][0], q * c) for o, p, q, c in lines if o == 99],
        "J03": [(users[u][0],) for u in phone_buyers],
        "J04": list(shipped.items()),
        "J05": [(len(apparel),)],
        "J06": [(u, last[u].isoformat() if u in last else None) for u in range(85, 96)],
        "J07": [(cats[products[p][1]],) for o, p, _, _ in lines if 1 <= o <= 6],
        "J08": [(sum(money[o] for o, (u, _, _) in orders.items() if users[u][1] == "Brazil"),)],
        "J09": [(o, p) for o, p, _, c in lines if 20 <= o <= 35 and c < products[p][2]],
        "J10": list(tablets.items()),
        "N01": [(n,) for n, _, c in products.values() if c < floor],
        "N02": [(sum({"delivered", "refunded"} <= s for s in history.values()),)],
        "N03": [(average(list(line_counts.values())),)],
        "N04": [(u,) for u, s in history.items() if not {"cancelled", "refunded"} & s],
        "N05": [(o,) for o, names in basket.items() if {"Phone", "Tablet"} <= names],
        "N06": [(c,) for c, n in countries.items() if n == max(countries.values())],
        "N07": [(sum(len(s) >= 2 for s in prices.values()),)],
        "D01": [(sum(d.year == 2024 for _, d, _ in orders.values()),)],
        "D02": sorted(((o, d.isoformat()) for o, (_, d, _) in orders.items()
                       if (d.year, d.month) == (2025, 12) and d.day >= 25),
                      key=lambda r: (-date.fromisoformat(r[1]).toordinal(), r[0])),
        "D03": [(u, min(ds).isoformat()) for u, ds in february.items()],
        "D04": [(sum(d.weekday() >= 5 and s == "refunded" for _, d, s in orders.values()),)],
        "D05": sorted((d.isoformat(), n) for d, n in days.items() if n >= 3),
    }


def verify(cases, path):
    settings = Settings(db_path=path)
    truth = independent(settings)
    if set(truth) != {c["id"] for c in cases if c["expected"] == "sql"}:
        raise ValueError("Reference set differs from independent checks")
    for case in cases:
        if case["expected"] != "sql":
            continue
        result = execute_query(case["sql"], settings=settings)
        expected = truth[case["id"]]
        if len(result.columns) != len(case["columns"]) or not rows_match(
            result.rows, expected, ordered=case["ordered"], truncated=result.truncated
        ):
            raise ValueError(f"Failed independent check for {case['id']}")
    return truth


def frozen_files():
    files = [DATA, ROOT / "truth.py", ROOT / "expected.json", ROOT / "compare.py",
             PROJECT_ROOT / "data/seed.py", PROJECT_ROOT / "data/schema.sql"]
    files.extend(sorted((PROJECT_ROOT / "app").rglob("*.py")))
    return {p.relative_to(PROJECT_ROOT).as_posix(): fingerprint(p) for p in files}


def check_freeze():
    frozen = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if frozen["files"] != frozen_files():
        raise ValueError("A frozen dataset, scoring rule or application file has changed")
    return frozen


def isolated_databases(folder):
    if digest(DEMO_DB) != DEMO_HASH:
        raise ValueError("Expected the verified synthetic database")
    primary, alternate = folder / "primary.db", folder / "alternate.db"
    copyfile(DEMO_DB, primary)
    initialize_database(alternate, seed=SECOND_SEED)
    return primary, alternate


def freeze():
    if MANIFEST.exists():
        raise FileExistsError("Existing freeze is immutable")
    cases = load_cases()
    with TemporaryDirectory() as temp:
        paths = isolated_databases(Path(temp))
        answers = {str(seed): verify(cases, path)
                   for seed, path in zip((DEFAULT_SEED, SECOND_SEED), paths)}
    with (ROOT / "expected.json").open("x", encoding="utf-8", newline="\n") as out:
        json.dump(answers, out, sort_keys=True, separators=(",", ":"))
        out.write("\n")
    record = {"version": "commerce-50-v1", "dataset_sha256": fingerprint(DATA),
              "demo_sha256": DEMO_HASH, "primary_seed": DEFAULT_SEED, "alternate_seed": SECOND_SEED,
              "alternate_subset": "all 42 answerable cases", "files": frozen_files()}
    with MANIFEST.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(record, out, indent=2)
        out.write("\n")
    print(record["version"], record["dataset_sha256"])


if __name__ == "__main__":
    freeze()
