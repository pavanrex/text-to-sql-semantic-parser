"""Run the documented SQL and cross-check it against Python over raw seed rows."""

import json
import re
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from app.executor.sql_executor import execute_sql

CASE_IDS = [f"Q{n:02}" for n in range(1, 15)]


@pytest.fixture(scope="module")
def references():
    document = Path(__file__).resolve().parents[1] / "docs" / "DATABASE_DESIGN.md"
    cases = re.findall(
        r"^### (Q\d+)\.[^\n]+\n\n```sql\n(.*?)\n```\n\nExpected rows `([^`]+)`",
        document.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL,
    )
    assert [key for key, _, _ in cases] == CASE_IDS
    return {key: (sql, json.loads(rows)) for key, sql, rows in cases}


def independent_answers(conn):
    # Use only base data. In particular, derive spending without reading orders.amount_cents.
    users = {
        i: (name, country)
        for i, name, country in conn.execute("SELECT id,name,country FROM users")
    }
    products = {
        i: (name, category, price)
        for i, name, category, price in conn.execute("SELECT id,name,category_id,price_cents FROM products")
    }
    categories = dict(conn.execute("SELECT id,name FROM categories"))
    orders = {
        i: (user, date.fromisoformat(day), status)
        for i, user, day, status in conn.execute("SELECT id,user_id,date,status FROM orders")
    }

    sold = set()
    units, order_values, category_values = Counter(), Counter(), Counter()
    for order, product, qty, cents in conn.execute(
        "SELECT order_id,product_id,quantity,unit_price_cents FROM order_items"
    ):
        sold.add(product)
        order_values[order] += qty * cents
        if orders[order][2] == "delivered":
            units[product] += qty
            category_values[products[product][1]] += qty * cents

    buyers = set()
    spending, statuses, month_counts, month_values = Counter(), Counter(), Counter(), Counter()
    for order, (user, day, status) in orders.items():
        buyers.add(user)
        statuses[status] += 1
        if status == "delivered":
            spending[user] += order_values[order]
            if day.year == 2025 and day.month <= 3:
                month = day.strftime("%Y-%m")
                month_counts[month] += 1
                month_values[month] += order_values[order]

    by_price = sorted(products, key=lambda p: (-products[p][2], p))
    top_products = sorted(units, key=lambda p: (-units[p], p))[:3]
    top_buyers = sorted(spending, key=lambda u: (-spending[u], u))[:3]
    most_expensive = []
    for category, label in sorted(categories.items()):
        group = [i for i in sorted(products) if products[i][1] == category]
        highest = max(products[i][2] for i in group)
        most_expensive.extend((label, products[i][0], highest) for i in group if products[i][2] == highest)
    total = sum(order_values.values())
    return {
        "Q01": [(i, *users[i]) for i in sorted(users)[:3]],
        "Q02": [(i, users[i][0]) for i in sorted(users) if users[i][1] == "USA"][:3],
        "Q03": [(products[i][0], products[i][2]) for i in by_price if products[i][2] > 40000],
        "Q04": [(sum(spending.values()),)],
        "Q05": sorted(statuses.items()),
        "Q06": [(i,) for i in sorted(users.keys() - buyers)],
        "Q07": [(products[i][0], units[i]) for i in top_products],
        "Q08": [(i, users[i][0], spending[i]) for i in top_buyers],
        "Q09": most_expensive,
        "Q10": [(m, month_counts[m], month_values[m]) for m in sorted(month_counts)],
        "Q11": [(products[i][0],) for i in sorted(products.keys() - sold)],
        "Q12": [(categories[i], category_values[i]) for i in sorted(category_values)],
        "Q13": [(products[i][0],) for i in sorted(products) if products[i][2] > 200000],
        "Q14": [(sum(value * len(orders) > total for value in order_values.values()),)],
    }


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_documented_query(case_id, references, demo):
    sql, published_rows = references[case_id]
    expected = independent_answers(demo)[case_id]
    assert execute_sql(sql) == expected
    assert [list(row) for row in expected] == published_rows
