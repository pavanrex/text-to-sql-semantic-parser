"""Cross-layer failures and protection boundaries missing from earlier unit tests."""

import asyncio
import sqlite3
import threading
from dataclasses import replace
from unittest.mock import Mock

import pytest
import requests

from app import pipeline
from app.config import Settings
from app.database import connect_database
from app.errors import DatabaseConfigurationError, InvalidSQL, QueryDeadlineExceeded, QueryLimitExceeded
from app.executor import sql_executor
from app.executor.sql_executor import execute_query
from app.main import create_app
from app.schema.schema_loader import get_schema_text
from app.validator.sql_validator import clean_sql
from data.setup_db import initialize_database
from tests.test_api import assert_error, client, send


@pytest.mark.parametrize("kind", ["damaged", "private_only"])
def test_unusable_database_cannot_reach_inference(kind, isolated_db, monkeypatch):
    if kind == "damaged":
        isolated_db.write_bytes(b"private_marker is not SQLite")
    else:
        with connect_database(create=True) as conn, conn:
            conn.execute("CREATE TABLE users (private_marker TEXT)")
    original = isolated_db.read_bytes()
    app = create_app()
    inventory = Mock(status_code=200, json=Mock(return_value={"models": [{"name": "phi3"}]}))
    monkeypatch.setattr(requests, "get", Mock(return_value=inventory))
    probe = send(app, "GET", "/ready")
    assert_error(probe, 503, "not_ready")
    assert probe.json()["dependencies"] == {
        "database": "unavailable", "ollama": "ok", "model": "available",
    }
    assert_error(send(app, "GET", "/schema"), 503, "database_configuration_error")
    assert_error(send(app, json={"query": "List all users"}), 503, "database_configuration_error")
    with pytest.raises(DatabaseConfigurationError):
        execute_query("SELECT 1")
    assert isolated_db.read_bytes() == original


def test_hidden_foreign_key_targets_never_enter_context():
    with connect_database(create=True) as conn, conn:
        conn.executescript("""
            CREATE TABLE users (id INTEGER PRIMARY KEY, private_marker TEXT UNIQUE);
            CREATE TABLE orders (id INTEGER PRIMARY KEY, user_id TEXT REFERENCES users(private_marker));
        """)
    schema = send(create_app(), "GET", "/schema")
    assert schema.status_code == 200
    assert "private_marker" not in get_schema_text() + schema.text
    assert all(t["foreign_keys"] == [] for t in schema.json()["tables"])


def test_setup_rejects_edited_total_even_with_restored_schema(demo, isolated_db):
    # Simulate a historical import whose triggers were disabled while loading data.
    trigger = demo.execute("SELECT sql FROM sqlite_schema WHERE name='orders_validate_total'").fetchone()[0]
    demo.execute("DROP TRIGGER orders_validate_total")
    demo.execute("UPDATE orders SET amount_cents=amount_cents+1 WHERE id=1")
    demo.execute(trigger)
    demo.commit()
    before = isolated_db.read_bytes()
    with pytest.raises(ValueError, match="inconsistent amount"):
        initialize_database()
    assert isolated_db.read_bytes() == before


def test_reader_cleanup_on_setup_failure(demo, monkeypatch):
    opened = []
    connect = sqlite3.connect

    def failing_reader(*args, **kwargs):
        conn = connect(*args, **kwargs)
        opened.append(conn)
        conn.set_authorizer(lambda *_: sqlite3.SQLITE_DENY)
        return conn

    monkeypatch.setattr(sqlite3, "connect", failing_reader)
    with pytest.raises(DatabaseConfigurationError):
        execute_query("SELECT 1")
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        opened[0].execute("SELECT 1")


def test_zero_rows_still_check_deadline(demo, monkeypatch):
    clock = iter([0, 4])
    monkeypatch.setattr(sql_executor, "monotonic", lambda: next(clock))
    with pytest.raises(QueryDeadlineExceeded):
        execute_query("SELECT id FROM users WHERE id=-1")


def test_nested_expressions_and_ambiguous_cte_names_fail_closed():
    # Left-associative addition reaches the policy's AST depth bound without
    # first exhausting SQLGlot's parser stack on nested parentheses.
    boundary = "SELECT " + " + ".join(["1"] * 64)
    assert clean_sql(boundary) == boundary
    with pytest.raises(QueryLimitExceeded):
        clean_sql(boundary + " + 1")
    with pytest.raises(InvalidSQL):
        clean_sql("WITH labels AS (SELECT 1), LABELS AS (SELECT 2) SELECT * FROM labels")


def test_malformed_inventory_after_matching_tag_is_not_ready(demo, monkeypatch):
    inventory = Mock(status_code=200, json=Mock(return_value={"models": [{"name": "phi3"}, None]}))
    monkeypatch.setattr(requests, "get", Mock(return_value=inventory))
    response = send(create_app(), "GET", "/ready")
    assert_error(response, 503, "not_ready")
    assert response.json()["dependencies"]["ollama"] == "invalid_response"
    inventory.close.assert_called_once()


def test_two_slot_override_rejects_third_and_releases_after_mixed_outcomes(demo, monkeypatch):
    active = [threading.Event(), threading.Event()]
    release = threading.Event()

    def generate(question, *_):
        if question in ("0", "1"):
            active[int(question)].set()
            assert release.wait(10)
        if question == "0":
            raise RuntimeError("private_marker")
        return "SELECT 1"

    monkeypatch.setattr(pipeline, "generate_sql", generate)
    api = create_app(replace(Settings.from_env(), max_concurrent_generations=2))

    async def check():
        async with client(api) as http:
            running = [asyncio.create_task(http.post("/query", json={"query": str(i)})) for i in range(2)]
            try:
                for started in active:
                    assert await asyncio.to_thread(started.wait, 5)
                assert_error(await http.post("/query", json={"query": "third"}), 429, "generation_busy")
            finally:
                release.set()
            first, second = await asyncio.gather(*running)
            assert_error(first, 500, "internal_error")
            assert second.status_code == 200
            assert (await http.post("/query", json={"query": "next"})).status_code == 200

    asyncio.run(check())
