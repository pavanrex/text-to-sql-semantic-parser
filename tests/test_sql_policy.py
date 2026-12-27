import sqlite3

import pytest

from app.database import metadata_connection, query_connection
from app.errors import InvalidSQL, QueryError, UnauthorizedSQL
from app.executor.sql_executor import execute_sql
from app.schema.schema_loader import get_schema_text
from app.sql_policy import QueryLimits, make_authorizer


@pytest.mark.parametrize(("sql", "expected"), [
    ("SELECT COUNT(*) FROM users", [(100,)]),
    ("SELECT p.price FROM main.products AS p WHERE id=1", [(1099.99,)]),
    ("SELECT COUNT(amount) FROM orders", [(500,)]),
    ("SELECT 'update users; delete' AS \"drop\"", [("update users; delete",)]),
    ('SELECT u."name" FROM "main"."users" AS u WHERE [id]=1', [("Mateo Kim",)]),
    ("SELECT id FROM users WHERE id IN (SELECT id FROM users WHERE id = 2)", [(2,)]),
    ("SELECT 2 UNION SELECT 1 UNION ALL SELECT 2 ORDER BY 1", [(1,), (2,), (2,)]),
    ("SELECT 1 INTERSECT SELECT 1 EXCEPT SELECT 2", [(1,)]),
    ("SELECT row_number() OVER (ORDER BY id), id FROM users ORDER BY id LIMIT 2", [(1, 1), (2, 2)]),
    ("SELECT SUM(id) OVER (ORDER BY id ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) "
     "FROM users ORDER BY id LIMIT 3", [(1,), (3,), (5,)]),
    ("WITH a AS (SELECT id FROM users), b AS (SELECT id FROM A WHERE id=4) SELECT * FROM b", [(4,)]),
    ("WITH users AS (SELECT id FROM main.users WHERE id=2) SELECT * FROM users", [(2,)]),
    ("WITH x(n) AS (SELECT 8) SELECT n FROM (WITH x(n) AS (SELECT 7) SELECT n FROM x)", [(7,)]),
    ("SELECT UPPER(name) AS label FROM users WHERE name LIKE 'Mateo%' ORDER BY id LIMIT 1",
     [("MATEO KIM",)]),
    ("SELECT COUNT(*) FROM users u JOIN orders o ON u.id=o.user_id", [(500,)]),
    ("SELECT date('2024-02-01','+1 day')", [("2024-02-02",)]),
])
def test_supported_analytics(demo, sql, expected):
    assert execute_sql(sql) == expected


@pytest.mark.parametrize("sql", [
    "SELECT invalid_column FROM users",
    "SELECT id FROM users u JOIN orders o ON u.id=o.user_id",
    "SELECT users.invalid_column FROM users",
])
def test_sqlite_resolves_columns(demo, sql):
    with pytest.raises(InvalidSQL):
        execute_sql(sql)


def test_double_quoted_unknown_column_is_not_a_literal(demo):
    if not hasattr(sqlite3, "SQLITE_DBCONFIG_DQS_DML"):
        pytest.skip("DQS configuration requires Python 3.12 and a compatible SQLite build")
    with pytest.raises(InvalidSQL):
        execute_sql('SELECT "missing_field" FROM users')


def test_extra_columns_and_tables_are_neither_shown_nor_readable(demo):
    demo.execute("ALTER TABLE users ADD COLUMN private_note TEXT")
    demo.execute("CREATE TABLE private (id INTEGER)")
    demo.commit()
    schema = get_schema_text()
    assert "private" not in schema
    assert execute_sql("SELECT id FROM users WHERE id=1") == [(1,)]
    for sql in ("SELECT private_note FROM users", "SELECT * FROM users",
                "SELECT u.private_note FROM users u", "SELECT COUNT(*) FROM private"):
        with pytest.raises(UnauthorizedSQL):
            execute_sql(sql)


def test_view_with_approved_name_is_not_a_table(legacy):
    from app.database import connect_database

    with connect_database() as conn, conn:
        conn.execute("CREATE VIEW categories AS SELECT id, name FROM users")
    assert "categories" not in get_schema_text()
    with pytest.raises(QueryError):
        execute_sql("SELECT * FROM categories")


def test_virtual_table_with_approved_name_is_excluded(legacy):
    from app.database import connect_database

    with connect_database() as conn, conn:
        conn.execute("CREATE VIRTUAL TABLE categories USING fts5(name)")
    assert "categories" not in get_schema_text()
    with pytest.raises(QueryError):
        execute_sql("SELECT name FROM categories")


def test_readonly_uri_is_independent_of_query_only(demo):
    with metadata_connection(QueryLimits()) as conn:
        assert conn.execute("PRAGMA query_only").fetchone() == (1,)
        conn.execute("PRAGMA query_only=OFF")  # Trusted test on a temporary database.
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM users")
        if hasattr(sqlite3, "SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION"):
            assert not conn.getconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION)


def test_authorizer_is_independent_of_validation_and_readonly_mode(demo):
    demo.execute("CREATE TABLE other(id INTEGER)")
    demo.execute("CREATE TEMP TABLE users(id INTEGER)")
    demo.execute("ATTACH ':memory:' AS extra")
    demo.execute("CREATE TABLE extra.users(id INTEGER)")
    demo.execute("ALTER TABLE main.users ADD COLUMN private_note TEXT")
    demo.commit()
    demo.set_authorizer(make_authorizer({"users": {"id", "name"}}))
    assert demo.execute("SELECT count(*) FROM main.users").fetchone() == (100,)
    assert demo.execute("SELECT upper(name) FROM main.users WHERE id=1").fetchone() == ("MATEO KIM",)
    for sql in (
        "DELETE FROM main.users", "CREATE TABLE example(id)", "ATTACH ':memory:' AS another",
        "DETACH DATABASE extra", "PRAGMA query_only=OFF", "BEGIN", "SELECT id FROM other",
        "SELECT private_note FROM main.users", "SELECT name FROM sqlite_master",
        "SELECT id FROM temp.users", "SELECT id FROM extra.users", "SELECT sqlite_version()",
        "WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM t WHERE n<3) SELECT * FROM t",
    ):
        with pytest.raises(sqlite3.DatabaseError):
            demo.execute(sql)
    assert make_authorizer({})(-123, None, None, None, None) == sqlite3.SQLITE_DENY


def test_restricted_connection_denies_changes_without_parser(demo):
    with query_connection(QueryLimits()) as conn:
        assert conn.execute("SELECT count(*) FROM orders").fetchone() == (500,)
        for sql in ("PRAGMA query_only=OFF", "ATTACH ':memory:' AS other", "UPDATE users SET name='x'",
                    "SELECT name FROM sqlite_schema", "SELECT load_extension('disabled')"):
            with pytest.raises(sqlite3.DatabaseError):
                conn.execute(sql)


def test_direct_executor_rejects_before_execution_and_preserves_file(demo, isolated_db):
    original = isolated_db.read_bytes()
    for sql in ("DELETE FROM orders", "DROP TABLE users", "SELECT 1; SELECT 2",
                "ATTACH ':memory:' AS other", "SELECT name FROM sqlite_master"):
        with pytest.raises(QueryError):
            execute_sql(sql)
    assert original == isolated_db.read_bytes()
