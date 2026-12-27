import asyncio

import httpx
import pytest

from app import pipeline
from app.executor import sql_executor
from app.main import create_app


def submit(question):
    app = create_app()

    async def post():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/query", json={"query": question}, headers={"Origin": "http://localhost:5173"}
            )

    return asyncio.run(post())


def test_legacy_pipeline(legacy, monkeypatch):
    sql = "SELECT * FROM users WHERE country = 'USA' ORDER BY id;"
    monkeypatch.setattr(pipeline, "generate_sql", lambda query, schema, settings: sql)
    result = pipeline.run_text_to_sql_pipeline("Show all users from USA")
    assert result["results"] == [(1, "Alice", "USA"), (3, "Charlie", "USA")]


def test_demo_api_uses_schema_and_returns_sql_and_rows(demo, monkeypatch):
    question = "Which products have never appeared in an order?"
    sql = (
        "SELECT p.name FROM products p LEFT JOIN order_items i ON i.product_id = p.id "
        "WHERE i.order_id IS NULL ORDER BY p.id;"
    )

    def controlled_response(query, schema, settings):
        assert query == question
        assert "FK product_id -> products.id" in schema
        return f"```sql\n{sql}\n```"

    monkeypatch.setattr(pipeline, "generate_sql", controlled_response)

    response = submit(question)
    assert response.status_code == 200
    body = response.json()
    metadata = body.pop("metadata")
    assert metadata["row_count"] == 3
    assert metadata["truncated"] is False
    assert metadata["execution_ms"] >= 0
    assert body == {
        "user_query": question,
        "generated_sql": sql,
        "columns": ["name"],
        "results": [["Pocket Projector"], ["Weekly Planner"], ["Bath Salts"]],
    }


@pytest.mark.parametrize(("sql", "status", "code"), [
    ("SELECT FROM users", 422, "invalid_sql"),
    ("Here is some SQL: SELECT 1", 422, "invalid_sql"),
    ("SELECT 1; SELECT 2", 422, "invalid_sql"),
    ("SELECT private_marker FROM users", 422, "invalid_sql"),
    ("DELETE FROM orders", 403, "unauthorized_sql"),
    ("SELECT name FROM sqlite_master", 403, "unauthorized_sql"),
    ("SELECT load_extension('private_marker')", 403, "unauthorized_sql"),
    ("SELECT abs(-9223372036854775808)", 400, "sql_execution_error"),
    ("SELECT '" + "x" * 16384 + "'", 413, "sql_limit_exceeded"),
])
def test_api_has_sanitized_errors(demo, isolated_db, monkeypatch, sql, status, code):
    monkeypatch.setattr(pipeline, "generate_sql", lambda *_: sql)
    response = submit("private_marker")
    assert response.status_code == status
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert set(response.json()) == {"error"}
    error = response.json()["error"]
    assert error["code"] == code
    assert error["message"]
    for text in ("private_marker", sql, isolated_db.name, "sqlite3", "Traceback"):
        assert text not in response.text


def test_api_missing_database_never_calls_generator(isolated_db, monkeypatch):
    monkeypatch.setattr(pipeline, "generate_sql", lambda *_: pytest.fail("unexpected model call"))
    response = submit("Any question")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_configuration_error"
    assert isolated_db.name not in response.text
    assert not isolated_db.exists()


def test_api_deadline_is_a_controlled_error(demo, monkeypatch):
    monkeypatch.setattr(pipeline, "generate_sql", lambda *_: "SELECT 1")
    clock = iter([0.0, 4.0])
    monkeypatch.setattr(sql_executor, "monotonic", lambda: next(clock))
    response = submit("deadline")
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "sql_deadline_exceeded"


def test_api_reports_truncation(demo, monkeypatch):
    monkeypatch.setenv("TEXT_TO_SQL_MAX_ROWS", "2")
    monkeypatch.setattr(pipeline, "generate_sql", lambda *_: "SELECT id FROM users ORDER BY id")
    response = submit("show users")
    assert response.status_code == 200
    assert response.json()["results"] == [[1], [2]]
    assert response.json()["metadata"]["row_count"] == 2
    assert response.json()["metadata"]["truncated"] is True
