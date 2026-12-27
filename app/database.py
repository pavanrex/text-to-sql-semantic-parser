"""SQLite paths and connection lifetime shared by the application and demo setup."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from app.config import DEMO_DB, LEGACY_DB, PROJECT_ROOT, QueryLimits, database_path
from app.errors import DatabaseConfigurationError
from app.sql_policy import approved_tables, make_authorizer


@contextmanager
def connect_database(path: str | Path | None = None, *, create: bool = False):
    """Trusted setup and fixture writes only. Never pass model SQL to this connection."""
    target = database_path(path)
    if not create and not target.is_file():
        raise FileNotFoundError(
            f"Database not found: {target}. Run python -m data.setup_db "
            "or check TEXT_TO_SQL_DB_PATH."
        )

    # SQLite normally creates an empty database on a typo. Only setup may create one.
    mode = "rwc" if create else "rw"
    conn = sqlite3.connect(f"{target.as_uri()}?mode={mode}", uri=True)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn
    finally:
        conn.close()


def _configure_reader(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA query_only = ON")
    conn.execute("PRAGMA trusted_schema = OFF")
    conn.execute("PRAGMA foreign_keys = ON")
    if conn.execute("PRAGMA query_only").fetchone() != (1,):
        raise DatabaseConfigurationError()
    if hasattr(conn, "enable_load_extension"):
        conn.enable_load_extension(False)
    if hasattr(conn, "setconfig"):
        for option, value in (
            ("SQLITE_DBCONFIG_DEFENSIVE", True),
            ("SQLITE_DBCONFIG_DQS_DML", False),
            ("SQLITE_DBCONFIG_ENABLE_VIEW", False),
            ("SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION", False),
        ):
            if hasattr(sqlite3, option):
                conn.setconfig(getattr(sqlite3, option), value)


@contextmanager
def metadata_connection(limits: QueryLimits, path: Path | None = None):
    """Read-only connections for trusted introspection, before installing the authorizer."""
    try:
        path = database_path(path)
        if not path.is_file():
            raise DatabaseConfigurationError()
        conn = sqlite3.connect(
            f"{path.as_uri()}?mode=ro", uri=True, cached_statements=0,
            timeout=min(0.25, limits.timeout_seconds),
        )
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        raise DatabaseConfigurationError() from exc
    try:
        try:
            _configure_reader(conn)
            # Inspect and query the same schema snapshot.
            conn.execute("BEGIN")
        except sqlite3.Error as exc:
            raise DatabaseConfigurationError() from exc
        yield conn
    finally:
        conn.close()


@contextmanager
def query_connection(limits: QueryLimits, path: Path | None = None):
    """Yield a fresh connection only after SQLite's independent policy is active."""
    with metadata_connection(limits, path) as conn:
        try:
            tables = approved_tables(conn)
            if not tables:
                raise DatabaseConfigurationError()
            if hasattr(conn, "setlimit"):  # Python 3.11+
                for category, ceiling in (
                    (sqlite3.SQLITE_LIMIT_ATTACHED, 0),
                    (sqlite3.SQLITE_LIMIT_SQL_LENGTH, limits.max_sql_bytes),
                    (sqlite3.SQLITE_LIMIT_LENGTH, 65536),
                    (sqlite3.SQLITE_LIMIT_COLUMN, 64),
                    (sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 64),
                    (sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 12),
                    (sqlite3.SQLITE_LIMIT_VDBE_OP, 25000),
                    (sqlite3.SQLITE_LIMIT_FUNCTION_ARG, 16),
                    (sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, 512),
                    (sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 0),
                ):
                    conn.setlimit(category, min(ceiling, conn.getlimit(category)))
            conn.set_authorizer(make_authorizer(tables))
        except sqlite3.Error as exc:
            raise DatabaseConfigurationError() from exc
        yield conn
