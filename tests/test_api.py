import asyncio
import json
import logging
import re
import threading
from dataclasses import replace
from unittest.mock import Mock

import httpx
import pytest
import requests

from app import pipeline
from app.config import QueryLimits, Settings
from app.main import create_app
from app.models import QueryResponse
from app.observability import logger

ORIGIN = "http://localhost:5173"


@pytest.fixture
def api():
    return create_app()


def client(app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
        headers={"Origin": ORIGIN},
    )


def send(api, method="POST", path="/query", **kwargs):
    async def request():
        async with client(api) as http:
            return await http.request(method, path, **kwargs)

    return asyncio.run(request())


def assert_error(response, status, code):
    assert response.status_code == status
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "X-Request-ID" in response.headers["access-control-expose-headers"]
    error = response.json()["error"]
    assert set(error) == {"code", "message", "request_id"}
    assert error["code"] == code
    assert error["message"]
    assert error["request_id"] == response.headers["x-request-id"]
    assert re.fullmatch("[0-9a-f]{32}", error["request_id"])
    assert "private_marker" not in response.text
    assert "Traceback" not in response.text


@pytest.mark.parametrize("payload", [
    {}, {"query": None}, {"query": 5}, {"query": False}, {"query": []}, {"query": {}},
    {"query": ""}, {"query": " \t\n"}, {"query": "x" * 2001}, {"query": "ok", "extra": 1},
])
def test_request_validation_never_calls_the_provider(api, payload, monkeypatch):
    generate = Mock()
    monkeypatch.setattr(pipeline, "generate_sql", generate)
    assert_error(send(api, json=payload), 422, "invalid_request")
    generate.assert_not_called()


def test_malformed_json_and_framework_errors(api):
    assert_error(send(api, content=b'{"query": private_marker',
                      headers={"Content-Type": "application/json"}), 422, "invalid_request")
    assert_error(send(api, "GET", "/private_marker"), 404, "not_found")
    assert_error(send(api, "GET", "/query"), 405, "method_not_allowed")


@pytest.mark.parametrize(("sql", "columns", "rows"), [
    ("SELECT id AS user_id, name, NULL AS missing, 1.25 AS score FROM users WHERE id=1",
     ["user_id", "name", "missing", "score"], [[1, "Mateo Kim", None, 1.25]]),
    ("SELECT COUNT(*) AS total, MAX(price) FROM products", ["total", "MAX(price)"], [[50, 1099.99]]),
    ("SELECT p.name, c.name FROM products p JOIN categories c ON c.id=p.category_id WHERE p.id=1",
     ["name", "name"], [["Laptop", "Electronics"]]),
    ("SELECT id, name AS customer FROM users WHERE id=-1", ["id", "customer"], []),
])
def test_ordered_columns_typed_rows_and_timings(api, demo, monkeypatch, sql, columns, rows):
    monkeypatch.setattr(pipeline, "generate_sql", lambda *_: sql)
    response = send(api, json={"query": "  test query  "})
    assert response.status_code == 200
    answer = QueryResponse.model_validate(response.json())
    assert answer.columns == columns
    assert answer.results == rows
    assert answer.generated_sql == sql
    assert answer.user_query == "test query"
    meta = answer.metadata
    assert meta.request_id == response.headers["x-request-id"]
    assert meta.row_count == len(rows)
    assert not meta.truncated
    assert 0 <= meta.inference_ms <= meta.total_ms
    assert 0 <= meta.validation_ms <= meta.total_ms
    assert 0 <= meta.execution_ms <= meta.total_ms


def test_health_and_root_are_independent_of_dependencies(api, isolated_db):
    assert send(api, "GET", "/").json() == {"message": "Text-to-SQL API is running"}
    assert send(api, "GET", "/health").json() == {"status": "ok"}
    assert not isolated_db.exists()


def test_readiness_uses_only_inventory_and_checks_both_dependencies(api, isolated_db, monkeypatch):
    get = Mock()
    get.return_value.status_code = 200
    get.return_value.json.return_value = {"models": []}
    monkeypatch.setattr(requests, "get", get)
    response = send(api, "GET", "/ready")
    assert_error(response, 503, "not_ready")
    assert response.json()["dependencies"] == {
        "database": "unavailable", "ollama": "ok", "model": "missing",
    }
    assert not isolated_db.exists()
    get.assert_called_once_with("http://127.0.0.1:11434/api/tags", timeout=(1, 2), allow_redirects=False)
    get.return_value.close.assert_called_once()


@pytest.mark.parametrize(("body", "ollama", "model"), [
    ({"models": [{"name": "phi3:latest"}]}, "ok", "available"),
    ({"models": [{"model": "phi3"}]}, "ok", "available"),
    ({"models": [{"name": "phi3:other"}]}, "ok", "missing"),
    ({"models": [{}]}, "invalid_response", "unknown"),
    ({"models": "private_marker"}, "invalid_response", "unknown"),
    (requests.ConnectTimeout("private_marker"), "timeout", "unknown"),
    (requests.ConnectionError("private_marker"), "unavailable", "unknown"),
])
def test_ready_never_generates(api, demo, monkeypatch, body, ollama, model):
    get = Mock()
    if isinstance(body, Exception):
        get.side_effect = body
    else:
        get.return_value.status_code = 200
        get.return_value.json.return_value = body
    monkeypatch.setattr(requests, "get", get)
    response = send(api, "GET", "/ready")
    if model == "available":
        assert response.status_code == 200
        assert response.json()["status"] == "ready"
        assert "error" not in response.json()
    else:
        assert_error(response, 503, "not_ready")
    assert response.json()["dependencies"] == {"database": "ok", "ollama": ollama, "model": model}
    get.assert_called_once()


def test_schema_returns_only_approved_metadata(api, demo, isolated_db):
    demo.execute("ALTER TABLE users ADD COLUMN secret TEXT")
    demo.execute("CREATE TABLE private_marker(id INTEGER)")
    demo.commit()
    response = send(api, "GET", "/schema")
    assert response.status_code == 200
    tables = {table["name"]: table for table in response.json()["tables"]}
    assert set(tables) == {"users", "products", "categories", "orders", "order_items"}
    assert tables["order_items"]["primary_key"] == ["order_id", "product_id"]
    assert {"name": "amount", "type": "REAL", "generated": True} in tables["orders"]["columns"]
    assert tables["orders"]["foreign_keys"] == [
        {"column": "user_id", "referenced_table": "users", "referenced_column": "id"}
    ]
    for value in ("sqlite_", "private_marker", "secret", isolated_db.name, "Mateo Kim"):
        assert value not in response.text


def test_legacy_schema_api(api, legacy):
    tables = send(api, "GET", "/schema").json()["tables"]
    assert [table["name"] for table in tables] == ["orders", "products", "users"]


@pytest.mark.parametrize(("failure", "status", "code"), [
    (requests.ConnectionError("private_marker"), 503, "provider_unavailable"),
    (requests.ConnectTimeout("private_marker"), 504, "provider_timeout"),
    (requests.ReadTimeout("private_marker"), 504, "provider_timeout"),
    (404, 503, "model_unavailable"),
    (500, 502, "provider_http_error"),
    (200, 502, "invalid_provider_response"),
])
def test_provider_error_contract(api, demo, monkeypatch, failure, status, code):
    post = Mock()
    if isinstance(failure, Exception):
        post.side_effect = failure
    else:
        post.return_value.status_code = failure
        post.return_value.json.return_value = {"error": "private_marker"}
    monkeypatch.setattr(requests, "post", post)
    assert_error(send(api, json={"query": "private_marker"}), status, code)
    post.assert_called_once()


def test_logs_and_ids_are_request_scoped_and_sanitized(demo, monkeypatch, caplog):
    api = create_app(replace(Settings.from_env(), max_generation_attempts=1))
    replies = Mock(side_effect=[
        "SELECT name FROM users WHERE id=1", "SELECT private_marker FROM users",
        RuntimeError("private_marker provider data"),
    ])
    monkeypatch.setattr(pipeline, "generate_sql", replies)
    logger.addHandler(caplog.handler)
    try:
        responses = [send(api, json={"query": "private_marker question"},
                          headers={"X-Request-ID": "private_marker"}) for _ in range(3)]
        responses.append(send(api, "GET", "/private_marker?token=private_marker"))
    finally:
        logger.removeHandler(caplog.handler)
    assert_error(responses[1], 422, "invalid_sql")
    assert_error(responses[2], 500, "internal_error")
    assert_error(responses[3], 404, "not_found")
    records = [r for r in caplog.records if r.name == logger.name]
    assert [r.levelno for r in records] == [logging.INFO, logging.WARNING, logging.ERROR, logging.WARNING]
    events = [json.loads(r.getMessage()) for r in records]
    assert len({e["request_id"] for e in events}) == 4
    for event, response in zip(events, responses):
        assert event["request_id"] == response.headers["x-request-id"]
        assert event["status"] == response.status_code
        assert event["model"] == "phi3"
        assert event["total_ms"] >= 0
    assert events[0]["row_count"] == 1 and events[0]["truncated"] is False
    assert events[0]["route"] == "/query"
    assert events[0]["execution_ms"] == responses[0].json()["metadata"]["execution_ms"]
    assert events[1]["error_code"] == "invalid_sql"
    assert events[2]["row_count"] is None and events[2]["inference_ms"] is not None
    assert events[2]["validation_ms"] is None and events[2]["execution_ms"] is None
    assert events[3]["route"] == "<unmatched>"
    for secret in ("private_marker", "SELECT", "Mateo Kim", "Traceback", "provider data"):
        assert secret not in json.dumps(events)


def test_app_settings_are_isolated_and_openapi_matches(demo, monkeypatch, tmp_path):
    settings = Settings.from_env()
    one = create_app(replace(settings, max_question_length=3, limits=QueryLimits(max_rows=1)))
    two = create_app(replace(settings, cors_origins=("https://example.test",)))
    monkeypatch.setenv("TEXT_TO_SQL_DB_PATH", str(tmp_path / "absent.db"))
    monkeypatch.setattr(pipeline, "generate_sql", lambda *_: "SELECT id FROM users ORDER BY id")
    assert_error(send(one, json={"query": "longer"}), 422, "invalid_request")
    assert send(one, json={"query": "abc"}).json()["results"] == [[1]]
    response = send(two, json={"query": "longer"})
    assert len(response.json()["results"]) == 100
    assert "access-control-allow-origin" not in response.headers
    for app, length in ((one, 3), (two, 2000)):
        spec = send(app, "GET", "/openapi.json").json()
        assert set(spec["paths"]) == {"/", "/health", "/ready", "/schema", "/query"}
        field = spec["components"]["schemas"]["QueryRequest"]["properties"]["query"]
        assert field["maxLength"] == length
        responses = spec["paths"]["/query"]["post"]["responses"]
        assert "example" in responses["200"]["content"]["application/json"]
        assert "invalid_request" in responses["422"]["content"]["application/json"]["examples"]
        assert "provider_timeout" in responses["504"]["content"]["application/json"]["examples"]
        not_ready = spec["paths"]["/ready"]["get"]["responses"]["503"]
        assert not_ready["content"]["application/json"]["example"]["error"]["code"] == "not_ready"
        assert send(app, "GET", "/docs").status_code == 200


def test_log_level_and_documentation_routes_are_scoped_to_app(api, caplog):
    quiet = create_app(replace(Settings.from_env(), log_level="WARNING"))
    logger.addHandler(caplog.handler)
    try:
        for path in ("/docs", "/openapi.json"):
            assert send(api, "GET", path + "?private_marker").status_code == 200
            assert send(quiet, "GET", path).status_code == 200
        assert_error(send(quiet, "GET", "/docs/private_marker"), 404, "not_found")
    finally:
        logger.removeHandler(caplog.handler)
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == logger.name]
    assert [event["route"] for event in events] == ["/docs", "/openapi.json", "<unmatched>"]
    assert "private_marker" not in json.dumps(events)


def test_generation_slot_recovers_after_timeout(api, demo, monkeypatch):
    post = Mock(side_effect=[
        requests.ReadTimeout("private_marker"),
        Mock(status_code=200, json=Mock(return_value={
            "response": '{"outcome":"sql","value":"SELECT 1"}', "done": True,
        })),
    ])
    monkeypatch.setattr(requests, "post", post)
    assert_error(send(api, json={"query": "first"}), 504, "provider_timeout")
    response = send(api, json={"query": "next"})
    assert response.status_code == 200
    assert response.json()["results"] == [[1]]
    assert post.call_count == 2


def test_generation_concurrency_does_not_block_loop_and_releases_slot(api, demo, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    loop_thread = threading.get_ident()

    def generate(*_):
        assert threading.get_ident() != loop_thread
        entered.set()
        assert release.wait(timeout=5)
        return "SELECT 1"

    monkeypatch.setattr(pipeline, "generate_sql", generate)

    async def run():
        async with client(api) as http:
            first = asyncio.create_task(http.post("/query", json={"query": "first"}))
            try:
                assert await asyncio.to_thread(entered.wait, 3)
                assert (await http.get("/health")).status_code == 200
                other = await http.post("/query", json={"query": "second"})
                assert_error(other, 429, "generation_busy")
            finally:
                release.set()
            assert (await first).status_code == 200
            assert (await http.post("/query", json={"query": "third"})).status_code == 200

    asyncio.run(run())
