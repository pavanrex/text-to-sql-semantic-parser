"""The single validation and execution path for untrusted SQL."""

import json
import sqlite3
from dataclasses import dataclass
from time import perf_counter as monotonic

from app.config import Settings
from app.database import query_connection
from app.errors import (
    InvalidColumn, InvalidSQL, QueryDeadlineExceeded, QueryLimitExceeded, RepairableSQL,
    SQLExecutionError, UnauthorizedSQL,
)
from app.observability import RequestMetrics
from app.validator.sql_validator import clean_sql


@dataclass(frozen=True)
class QueryResult:
    sql: str
    columns: list[str]
    rows: list[tuple]
    truncated: bool
    execution_ms: float


def _translate_error(exc: sqlite3.Error):
    name = getattr(exc, "sqlite_errorname", "")
    detail = str(exc).lower()  # Some SQLite authorization failures use generic SQLITE_ERROR.
    if name == "SQLITE_INTERRUPT" or detail == "interrupted":
        return QueryDeadlineExceeded()
    if name == "SQLITE_AUTH" or "not authorized" in detail or "prohibited" in detail:
        return UnauthorizedSQL()
    if name == "SQLITE_TOOBIG" or "too large" in detail or "too many" in detail:
        return QueryLimitExceeded()
    if detail.startswith(("no such column", "ambiguous column")):
        return InvalidColumn()
    if detail.startswith(("incomplete input", "near ", "misuse of", "wrong number", "unrecognized token")):
        return RepairableSQL()
    if isinstance(exc, sqlite3.ProgrammingError) or detail.startswith(("no such table", "no such function")):
        return InvalidSQL()
    return SQLExecutionError()


def execute_query(
    raw_sql: str, *, settings: Settings | None = None, metrics: RequestMetrics | None = None,
) -> QueryResult:
    settings = settings or Settings.from_env()
    limits = settings.limits
    metrics = metrics or RequestMetrics()
    with metrics.measure("validation_ms"):
        sql = clean_sql(raw_sql, limits=limits)
    with query_connection(limits, settings.db_path) as conn, metrics.measure("execution_ms"):
        deadline = monotonic() + limits.timeout_seconds

        def expired():
            return monotonic() >= deadline

        conn.set_progress_handler(expired, 1000)
        rows = []
        truncated = False
        size = 2  # JSON array brackets
        try:
            cursor = conn.execute(sql)
            columns = [description[0] for description in cursor.description]
            # At most one lookahead row. Leave user LIMIT, OFFSET and ordering intact.
            for row in cursor:
                if expired():
                    raise QueryDeadlineExceeded()
                if len(rows) == limits.max_rows:
                    truncated = True
                    break
                encoded = json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                size += len(encoded.encode("utf-8")) + (1 if rows else 0)
                if size > limits.max_result_bytes:
                    if not rows:
                        raise QueryLimitExceeded()
                    truncated = True
                    break
                rows.append(row)
            if expired():
                raise QueryDeadlineExceeded()
        except sqlite3.Error as exc:
            raise _translate_error(exc) from exc
        except MemoryError as exc:  # SQLite's VDBE instruction ceiling reports SQLITE_NOMEM.
            raise QueryLimitExceeded() from exc
        except (TypeError, ValueError, OverflowError) as exc:
            # Do not send binary values, non-finite numbers or invalid Unicode to FastAPI.
            raise SQLExecutionError() from exc
    return QueryResult(sql, columns, rows, truncated, metrics.execution_ms)


def execute_sql(sql: str) -> list[tuple]:
    """Preserve the original row-list interface for direct Python callers."""
    return execute_query(sql).rows
