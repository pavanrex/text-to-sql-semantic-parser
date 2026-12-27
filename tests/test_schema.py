from app.schema.schema_loader import get_schema_text


def test_legacy_schema(legacy):
    assert get_schema_text().splitlines() == [
        "Table orders(id INTEGER, user_id INTEGER, amount REAL, date TEXT, PK(id))",
        "Table products(id INTEGER, name TEXT, price REAL, PK(id))",
        "Table users(id INTEGER, name TEXT, country TEXT, PK(id))",
    ]


def test_demo_schema_includes_keys_and_generated_columns(demo):
    schema = get_schema_text()
    assert len(schema.splitlines()) == 5
    assert "Table categories(id INTEGER, name TEXT, PK(id))" in schema
    assert "Table users(id INTEGER, name TEXT, country TEXT, email TEXT, PK(id))" in schema
    assert "PK(order_id, product_id)" in schema
    assert "FK product_id -> products.id" in schema
    assert "FK order_id -> orders.id" in schema
    assert "FK user_id -> users.id" in schema
    assert "FK category_id -> categories.id" in schema
    assert "unit_price_cents INTEGER, unit_price REAL" in schema
    assert "price_cents INTEGER, price REAL" in schema
    assert "amount_cents INTEGER, amount REAL" in schema


def test_internal_tables_are_excluded(demo):
    demo.execute('CREATE TABLE "special name" (id INTEGER PRIMARY KEY AUTOINCREMENT)')
    assert demo.execute("SELECT name FROM sqlite_schema WHERE name='sqlite_sequence'").fetchone()
    schema = get_schema_text()
    assert "special name" not in schema
    assert "sqlite_sequence" not in schema
