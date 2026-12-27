"""Create the demo database once, or validate an existing one without reseeding."""

import sqlite3
import sys
from contextlib import closing
from pathlib import Path

# Keep the original "python data/setup_db.py" entry point working.
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import LEGACY_DB, connect_database, database_path
from data.seed import DEFAULT_SEED, seed_demo

SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def _definitions(conn: sqlite3.Connection) -> dict:
    # Preserve creation order for replay. SQLite supplies its own implicit indexes.
    return {
        (kind, name): sql
        for kind, name, sql in conn.execute(
            "SELECT type, name, sql FROM sqlite_schema "
            "WHERE name NOT GLOB 'sqlite_*' ORDER BY rowid"
        )
    }


def _verify(conn: sqlite3.Connection) -> None:
    if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed")
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Foreign key integrity check failed")
    if not conn.execute("SELECT 1 FROM orders LIMIT 1").fetchone():
        raise ValueError("Demo has no orders. Choose a fresh path to generate the dataset.")
    invalid = conn.execute(
        """
        SELECT o.id FROM orders AS o
        LEFT JOIN order_items AS i ON i.order_id = o.id
        GROUP BY o.id
        HAVING count(i.product_id) = 0 OR o.amount_cents <> sum(i.quantity * i.unit_price_cents)
        LIMIT 1
        """
    ).fetchone()
    if invalid:
        raise ValueError(f"Order {invalid[0]} has no items or an inconsistent amount")


def initialize_database(path: str | Path | None = None, *, seed: int = DEFAULT_SEED) -> bool:
    """Return True on creation and False when an existing demo passes validation."""
    target = database_path(path)
    if target == LEGACY_DB or (target.exists() and LEGACY_DB.exists() and target.samefile(LEGACY_DB)):
        raise ValueError("Refusing to initialize the Phase 2 baseline data/database.db")

    # Parse the trusted DDL in memory. executescript() can implicitly commit a transaction,
    # so replay individual complete statements on the target, including trigger bodies.
    with closing(sqlite3.connect(":memory:")) as template:
        template.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
        expected = _definitions(template)

    with connect_database(target, create=True) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        current = _definitions(conn)
        if current or target.stat().st_size:
            if current != expected:
                raise ValueError(
                    f"Incompatible database schema at {target}. "
                    "Choose a fresh TEXT_TO_SQL_DB_PATH or archive the existing file."
                )
            _verify(conn)
            return False

        for statement in expected.values():
            conn.execute(statement)
        seed_demo(conn, seed)
        _verify(conn)
        return True


if __name__ == "__main__":
    try:
        created = initialize_database()
    except (OSError, sqlite3.Error, ValueError) as exc:
        sys.exit(f"Database setup failed: {exc}")
    print("Demo database created." if created else "Demo database verified. No changes made.")
