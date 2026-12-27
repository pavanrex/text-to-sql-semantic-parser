import sqlite3

import pytest

from app.database import query_connection
from app.errors import (
    DatabaseConfigurationError, QueryDeadlineExceeded, QueryLimitExceeded, SQLExecutionError,
)
from app.executor import sql_executor
from app.executor.sql_executor import execute_query, execute_sql
from app.sql_policy import QueryLimits


@pytest.mark.parametrize(("clause", "ids", "truncated"), [
    ("", [1, 2, 3], True),
    ("LIMIT 3", [1, 2, 3], False),
    ("LIMIT 2 OFFSET 3", [4, 5], False),
    ("LIMIT 4 OFFSET 3", [4, 5, 6], True),
    ("LIMIT 99, 4", [100], False),
    ("LIMIT 0", [], False),
    ("LIMIT -1 OFFSET 100", [], False),
])
def test_limit_and_offset_are_preserved(demo, monkeypatch, clause, ids, truncated):
    monkeypatch.setenv("TEXT_TO_SQL_MAX_ROWS", "3")
    sql = f"SELECT id FROM users ORDER BY id {clause}".strip()
    result = execute_query(sql)
    assert result.sql == sql
    assert result.rows == [(i,) for i in ids]
    assert result.truncated is truncated
    assert result.execution_ms >= 0


def test_default_row_limit_applies_to_direct_calls(demo):
    sql = "SELECT id FROM orders ORDER BY id"
    assert execute_sql(sql) == [(i,) for i in range(1, 201)]
    assert execute_query(sql).truncated


def test_result_bytes_are_counted_in_utf8_and_no_partial_row_is_returned(demo, monkeypatch):
    # [["é"]] takes eight bytes in compact UTF-8 JSON.
    monkeypatch.setenv("TEXT_TO_SQL_MAX_RESULT_BYTES", "8")
    result = execute_query("SELECT 'é' FROM users")
    assert result.rows == [("é",)]
    assert result.truncated
    assert not execute_query("SELECT 'é'").truncated
    with pytest.raises(QueryLimitExceeded):
        execute_sql("SELECT 'éé'")


def test_sql_limit_includes_raw_fences_and_utf8_bytes(demo, monkeypatch):
    sql = "SELECT 'é'"
    monkeypatch.setenv("TEXT_TO_SQL_MAX_SQL_BYTES", str(len(sql.encode("utf-8"))))
    assert execute_sql(sql) == [("é",)]
    with pytest.raises(QueryLimitExceeded):
        execute_sql(sql + " ")
    with pytest.raises(QueryLimitExceeded):
        execute_sql("```sql\nSELECT 1\n```")


@pytest.mark.parametrize(("key", "value"), [
    ("MAX_ROWS", "0"), ("MAX_ROWS", "abc"), ("MAX_ROWS", "1001"),
    ("TIMEOUT_SECONDS", "-1"), ("TIMEOUT_SECONDS", "nan"), ("TIMEOUT_SECONDS", "inf"),
    ("MAX_SQL_BYTES", "0"), ("MAX_SQL_BYTES", "1000000"), ("MAX_RESULT_BYTES", "1"),
])
def test_config_limits_fail_closed(monkeypatch, key, value):
    monkeypatch.setenv("TEXT_TO_SQL_" + key, value)
    with pytest.raises(DatabaseConfigurationError):
        execute_query("SELECT 1")


def test_progress_callback_interrupts_before_aggregate_returns_and_closes(demo, monkeypatch):
    # The first call starts the timer. The next progress tick expires the budget.
    ticks = iter([10.0, 14.0])
    monkeypatch.setattr(sql_executor, "monotonic", lambda: next(ticks))
    opened = []
    connect = sqlite3.connect

    def track(*args, **kwargs):
        conn = connect(*args, **kwargs)
        opened.append(conn)
        return conn

    monkeypatch.setattr(sqlite3, "connect", track)
    with pytest.raises(QueryDeadlineExceeded) as error:
        execute_sql("SELECT SUM(a.id * b.id) FROM orders a CROSS JOIN orders b")
    assert isinstance(error.value.__cause__, sqlite3.OperationalError)
    assert "interrupted" in str(error.value.__cause__)
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        opened[0].execute("SELECT 1")


def test_short_query_checks_deadline_during_fetch(demo, monkeypatch):
    ticks = iter([0.0, 0.1, 3.0])
    monkeypatch.setattr(sql_executor, "monotonic", lambda: next(ticks))
    with pytest.raises(QueryDeadlineExceeded):
        execute_sql("SELECT id FROM users LIMIT 2")


@pytest.mark.skipif(not hasattr(sqlite3.Connection, "getlimit"), reason="Requires Python 3.11+")
def test_native_limits_and_large_cells(demo):
    with query_connection(QueryLimits()) as conn:
        assert conn.getlimit(sqlite3.SQLITE_LIMIT_ATTACHED) == 0
        assert conn.getlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH) <= 64
        assert conn.getlimit(sqlite3.SQLITE_LIMIT_COLUMN) <= 64
        assert conn.getlimit(sqlite3.SQLITE_LIMIT_LENGTH) <= 65536
    with pytest.raises(QueryLimitExceeded):
        execute_sql("SELECT group_concat(u.name) FROM users u CROSS JOIN users v")
    with pytest.raises(QueryLimitExceeded):
        execute_sql(" UNION ALL ".join(["SELECT 1"] * 13))


def test_invalid_json_values_are_controlled(demo):
    for sql in ("SELECT 1e999", "SELECT CAST('value' AS BLOB)"):
        with pytest.raises(SQLExecutionError):
            execute_sql(sql)
