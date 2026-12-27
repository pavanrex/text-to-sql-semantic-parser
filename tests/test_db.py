import sqlite3
from collections import Counter

import pytest

from app.database import connect_database
from data import setup_db

COUNTS = {"users": 100, "categories": 6, "products": 50, "orders": 500, "order_items": 1745}


def test_fresh_demo(demo):
    tables = {name for name, in demo.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    assert tables == set(COUNTS)
    for table, count in COUNTS.items():
        assert demo.execute(f"SELECT count(*) FROM {table}").fetchone() == (count,)
    assert demo.execute("PRAGMA foreign_keys").fetchone() == (1,)
    assert demo.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    assert demo.execute("PRAGMA foreign_key_check").fetchall() == []


def test_seed_reproducibility(tmp_path):
    def snapshot(seed, name):
        path = tmp_path / name
        setup_db.initialize_database(path, seed=seed)
        with connect_database(path) as conn:
            return [conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()
                    for table in COUNTS]

    original = snapshot(42, "one.db")
    assert original == snapshot(42, "two.db")
    assert original != snapshot(43, "three.db")


def test_repeated_setup_preserves_answers_and_edits(isolated_db):
    assert setup_db.initialize_database()
    before = isolated_db.read_bytes()
    assert not setup_db.initialize_database()
    assert isolated_db.read_bytes() == before
    with connect_database() as conn, conn:
        conn.execute("UPDATE users SET name = 'Custom Name' WHERE id = 1")
    edited = isolated_db.read_bytes()
    assert not setup_db.initialize_database(seed=99)
    assert isolated_db.read_bytes() == edited


def test_incompatible_database_is_untouched(legacy):
    before = legacy.read_bytes()
    with pytest.raises(ValueError, match="Incompatible database schema"):
        setup_db.initialize_database()
    assert legacy.read_bytes() == before


def test_protected_baseline_path(legacy, monkeypatch):
    monkeypatch.setattr(setup_db, "LEGACY_DB", legacy)
    with pytest.raises(ValueError, match="Phase 2 baseline"):
        setup_db.initialize_database()


def test_changed_schema_is_rejected(demo):
    demo.execute("DROP TRIGGER items_add_total")
    demo.commit()
    with pytest.raises(ValueError, match="Incompatible"):
        setup_db.initialize_database()
    assert demo.execute("SELECT count(*) FROM orders").fetchone() == (500,)


def test_existing_dangling_reference_is_reported_without_repair(demo, isolated_db):
    # Simulate an external import that did not enable SQLite foreign keys.
    demo.execute("PRAGMA foreign_keys = OFF")
    demo.execute("UPDATE orders SET user_id=999 WHERE id=1")
    demo.commit()
    before = isolated_db.read_bytes()
    with pytest.raises(ValueError, match="Foreign key integrity"):
        setup_db.initialize_database()
    assert isolated_db.read_bytes() == before


def test_existing_empty_order_is_reported(demo):
    demo.execute("DELETE FROM order_items WHERE order_id=1")
    demo.commit()
    with pytest.raises(ValueError, match="Order 1 has no items"):
        setup_db.initialize_database()


def test_failed_seed_rolls_back_tables_and_rows(monkeypatch):
    def broken_seed(conn, seed):
        assert conn.execute("PRAGMA foreign_keys").fetchone() == (1,)
        conn.execute("INSERT INTO categories VALUES (1, 'Kitchen')")
        conn.execute("INSERT INTO orders(user_id, date, status) VALUES (999, '2025-01-01', 'pending')")

    with monkeypatch.context() as patch:
        patch.setattr(setup_db, "seed_demo", broken_seed)
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            setup_db.initialize_database()
    with connect_database() as conn:
        assert conn.execute("SELECT name FROM sqlite_schema").fetchall() == []
    assert setup_db.initialize_database()


def test_totals_and_dataset_coverage(demo):
    amounts = {}
    buyers = set()
    for order, customer, cents, dollars in demo.execute(
        "SELECT id, user_id, amount_cents, amount FROM orders"
    ):
        assert dollars == cents / 100
        amounts[order] = cents
        buyers.add(customer)

    totals, sizes = Counter(), Counter()
    sold = set()
    for order, product, units, cents, dollars in demo.execute(
        "SELECT order_id, product_id, quantity, unit_price_cents, unit_price FROM order_items"
    ):
        assert dollars == cents / 100
        totals[order] += units * cents
        sizes[order] += 1
        sold.add(product)
    assert dict(totals) == amounts
    assert min(sizes.values()) == 2
    assert max(sizes.values()) == 5
    assert len(buyers) == 90
    assert len(sold) == 47
    assert demo.execute("SELECT count(DISTINCT status) FROM orders").fetchone() == (5,)
    assert demo.execute("SELECT count(DISTINCT country) FROM users").fetchone() == (10,)


def test_prices_and_totals_follow_item_changes(demo):
    def total(order):
        return demo.execute("SELECT amount_cents FROM orders WHERE id = ?", (order,)).fetchone()[0]

    before = total(1), total(2)
    demo.execute("INSERT INTO order_items VALUES (1, 50, 2, 123)")
    assert total(1) == before[0] + 246
    demo.execute("UPDATE products SET price_cents = 999 WHERE id = 50")
    assert total(1) == before[0] + 246
    demo.execute("UPDATE order_items SET quantity=3, unit_price_cents=199 WHERE product_id=50")
    assert total(1) == before[0] + 597
    demo.execute("UPDATE order_items SET order_id=2 WHERE product_id=50")
    assert (total(1), total(2)) == (before[0], before[1] + 597)
    demo.execute("DELETE FROM order_items WHERE product_id=50")
    assert (total(1), total(2)) == before
    demo.execute("DELETE FROM order_items WHERE order_id=1")
    assert total(1) == 0


@pytest.mark.parametrize(("sql", "error"), [
    ("INSERT INTO users VALUES (1, 'Test', 'USA', 'new@example.test')", "UNIQUE"),
    ("UPDATE users SET email='CUSTOMER001@example.test' WHERE id=2", "UNIQUE"),
    ("UPDATE users SET name=NULL WHERE id=1", "NOT NULL"),
    ("UPDATE categories SET name='Electronics' WHERE id=2", "UNIQUE"),
    ("UPDATE products SET price_cents=-1 WHERE id=1", "CHECK"),
    ("UPDATE products SET price_cents=1.25 WHERE id=1", "INTEGER"),
    ("UPDATE products SET category_id=99 WHERE id=1", "FOREIGN KEY"),
    ("UPDATE orders SET user_id=999 WHERE id=1", "FOREIGN KEY"),
    ("UPDATE orders SET date='2025-02-30' WHERE id=1", "CHECK"),
    ("UPDATE orders SET status='unknown' WHERE id=1", "CHECK"),
    ("UPDATE orders SET amount_cents=1 WHERE id=1", "Order amount"),
    ("INSERT INTO orders VALUES (999,1,'2025-01-01','pending',50)", "empty order"),
    ("INSERT INTO order_items SELECT order_id,product_id,quantity,unit_price_cents "
     "FROM order_items LIMIT 1", "UNIQUE"),
    ("INSERT INTO order_items VALUES (1,50,0,123)", "CHECK"),
    ("INSERT INTO order_items VALUES (1,50,1,0)", "CHECK"),
    ("INSERT INTO order_items VALUES (999,50,1,123)", "FOREIGN KEY"),
    ("INSERT INTO order_items VALUES (1,999,1,123)", "FOREIGN KEY"),
])
def test_invalid_writes_are_rejected(demo, sql, error):
    with pytest.raises(sqlite3.IntegrityError, match=error):
        demo.execute(sql)
