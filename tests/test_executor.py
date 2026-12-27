import sqlite3

import pytest

from app.database import DEMO_DB, PROJECT_ROOT, connect_database, database_path
from app.errors import DatabaseConfigurationError, InvalidSQL, UnauthorizedSQL
from app.executor.sql_executor import execute_sql
from app.schema.schema_loader import get_schema_text


def test_existing_usa_filter(legacy):
    assert execute_sql("SELECT * FROM users WHERE country = 'USA' ORDER BY id") == [
        (1, "Alice", "USA"), (3, "Charlie", "USA"),
    ]


def test_legacy_dollar_columns_on_demo(demo):
    assert execute_sql("SELECT name, price FROM products WHERE price > 400 ORDER BY id") == [
        ("Laptop", 1099.99), ("Phone", 649.0), ("Pocket Projector", 499.0),
    ]
    assert execute_sql("SELECT ROUND(SUM(amount), 2) FROM orders") == [(286726.04,)]


def test_default_and_relative_paths(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TEXT_TO_SQL_DB_PATH")
    assert database_path() == DEMO_DB == PROJECT_ROOT / "data" / "demo.db"
    monkeypatch.setenv("TEXT_TO_SQL_DB_PATH", "data/database.db")
    assert database_path() == PROJECT_ROOT / "data" / "database.db"


def test_path_override_is_shared_and_dynamic(demo, tmp_path, monkeypatch):
    assert execute_sql("SELECT count(*) FROM users") == [(100,)]
    target = tmp_path / "second #1.db"
    monkeypatch.setenv("TEXT_TO_SQL_DB_PATH", str(target))
    with connect_database(create=True) as conn, conn:
        conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        conn.execute("INSERT INTO users VALUES (7)")
        conn.execute("CREATE TABLE alternate (id INTEGER PRIMARY KEY)")
    assert get_schema_text() == "Table users(id INTEGER, PK(id))"
    assert execute_sql("SELECT id FROM users") == [(7,)]
    with pytest.raises(UnauthorizedSQL):
        execute_sql("SELECT id FROM alternate")


def test_missing_path_is_not_silently_created(isolated_db):
    for operation in (get_schema_text, lambda: execute_sql("SELECT 1")):
        with pytest.raises(DatabaseConfigurationError):
            operation()
    assert not isolated_db.exists()


def test_executor_closes_connections_on_success_and_failure(demo, monkeypatch):
    opened = []
    connect = sqlite3.connect

    def track(*args, **kwargs):
        conn = connect(*args, **kwargs)
        opened.append(conn)
        return conn

    monkeypatch.setattr(sqlite3, "connect", track)
    assert execute_sql("SELECT id FROM users WHERE id < 0") == []
    with pytest.raises(InvalidSQL):
        execute_sql("SELECT missing_column FROM users")
    assert len(opened) == 2
    for conn in opened:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            conn.execute("SELECT 1")
