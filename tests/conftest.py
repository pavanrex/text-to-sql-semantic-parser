import os

import pytest
import requests

from app.database import connect_database
from data.setup_db import initialize_database


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """No test should accidentally reach a configured database or live Ollama."""
    path = tmp_path / "demo.db"
    for key in list(os.environ):
        if key.startswith("TEXT_TO_SQL_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("TEXT_TO_SQL_DB_PATH", str(path))

    def no_network(*args, **kwargs):
        pytest.fail("Unexpected network request during offline tests")

    monkeypatch.setattr(requests.Session, "request", no_network)
    return path


@pytest.fixture
def demo(isolated_db):
    assert initialize_database()
    with connect_database() as conn:
        yield conn


@pytest.fixture
def legacy(isolated_db):
    # Reproduce the old column layout in a temporary file, even on a clean checkout.
    with connect_database(create=True) as conn:
        conn.executescript("""
            CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, country TEXT);
            CREATE TABLE orders (id INTEGER PRIMARY KEY, user_id INTEGER, amount REAL, date TEXT);
            CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT, price REAL);
            INSERT INTO users VALUES (1, 'Alice', 'USA'), (2, 'Bob', 'India'), (3, 'Charlie', 'USA');
            INSERT INTO orders VALUES (1, 1, 100.50, '2024-01-01');
        """)
    return isolated_db
