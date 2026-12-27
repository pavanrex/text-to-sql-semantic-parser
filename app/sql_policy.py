"""Shared SQL policy for the parser, schema discovery and SQLite authorizer."""

import sqlite3

from app.config import QueryLimits as QueryLimits  # Preserve the Phase 4 import path.


ALLOWED_COLUMNS = {
    "users": {"id", "name", "country", "email"},
    "categories": {"id", "name"},
    "products": {"id", "name", "category_id", "price_cents", "price"},
    "orders": {"id", "user_id", "date", "status", "amount_cents", "amount"},
    "order_items": {"order_id", "product_id", "quantity", "unit_price_cents", "unit_price"},
}

# These are SQLite runtime names. SQLGlot normalizes several to different AST nodes.
ALLOWED_FUNCTIONS = frozenset("""
    avg count group_concat max min sum total
    abs round coalesce ifnull nullif iif
    lower upper length substr substring instr trim ltrim rtrim like glob
    date time datetime strftime julianday unixepoch current_date current_time current_timestamp
    row_number rank dense_rank percent_rank cume_dist ntile lag lead first_value last_value nth_value
""".split())


def approved_tables(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """Intersect the static policy with actual ordinary tables in this main database."""
    approved = {}
    for schema, name, kind, *_ in conn.execute("PRAGMA main.table_list"):
        table = name.lower()
        if schema == "main" and kind == "table" and table in ALLOWED_COLUMNS:
            columns = {
                column.lower() for column, in conn.execute(
                    "SELECT name FROM pragma_table_xinfo(?, 'main') WHERE hidden IN (0, 2, 3)",
                    (name,),
                )
            }
            allowed = columns & ALLOWED_COLUMNS[table]
            if allowed:
                approved[table] = allowed
    return approved


def make_authorizer(tables: dict[str, set[str]]):
    def authorize(action, arg1, arg2, database, source):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and arg2 and arg2.lower() in ALLOWED_FUNCTIONS:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ and arg1:
            columns = tables.get(arg1.lower())
            if columns:
                # SQLite can omit the schema for the empty-column read used by COUNT(*).
                if arg2 == "" and database in ("main", None):
                    return sqlite3.SQLITE_OK
                if database == "main" and arg2 and arg2.lower() in columns:
                    return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    return authorize
