"""Pipe into the backend container. Checks the built stack without generating SQL."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.config import Settings
from app.database import query_connection
from app.errors import UnauthorizedSQL
from app.executor.sql_executor import execute_query


def check_demo():
    settings = Settings.from_env()
    db = settings.db_path
    assert os.getuid() != 0 and not os.access(db, os.W_OK)
    assert not list(Path('/app').rglob('*.pyc'))
    counts = {"categories": 6, "users": 100, "products": 50, "orders": 500, "order_items": 1745}
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        rows = {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1,2").fetchall() for t in counts}
    assert {k: len(v) for k, v in rows.items()} == counts
    # Compare ordered contents, independent of SQLite's file header and page layout.
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    assert digest == "55f14c391706ed96df0fd7e571ea6ce3751a19430df1195b974cd5da2677eb72"
    print("SQLite", sqlite3.sqlite_version, counts, "logical SHA-256", digest)

    statement = "UPDATE users SET name = name WHERE 0"
    try:
        execute_query(statement, settings=settings)
    except UnauthorizedSQL:
        pass
    else:
        raise AssertionError("SQL policy accepted a write")
    with query_connection(settings.limits, db) as conn:
        try:
            conn.execute(statement)
        except sqlite3.DatabaseError as error:
            assert error.sqlite_errorcode == sqlite3.SQLITE_AUTH
        else:
            raise AssertionError("SQLite authorizer accepted a write")
    print("Policy and independent SQLite authorizer denied the write")
    return counts


def fetch(path, status=200, body=None):
    request = Request("http://frontend:8080" + path, data=body, headers={"Content-Type": "application/json"})
    try:
        response = urlopen(request, timeout=8)
    except HTTPError as error:
        response = error
    with response:
        assert response.status == status, (path, response.status, status)
        return response.read()


def check_proxy(tables, offline):
    index = fetch("/").decode()
    script = re.search(r'src="(/assets/[^"]+\.js)"', index)
    assert script and b"/api" in fetch(script[1])
    assert json.loads(fetch("/api/health")) == {"status": "ok"}
    schema = json.loads(fetch("/api/schema"))
    assert {table["name"] for table in schema["tables"]} == set(tables)
    error = json.loads(fetch("/api/query", 422, b'{"query":" "}'))["error"]
    assert error["code"] == "invalid_request" and error["request_id"]
    ready = json.loads(fetch("/api/ready", 503 if offline else 200))
    assert ready["dependencies"]["database"] == "ok"
    if offline:
        assert ready["status"] == "not_ready" and ready["error"]["code"] == "not_ready"
        assert ready["dependencies"]["ollama"] != "ok"
    else:
        assert ready["status"] == "ready" and ready["dependencies"]["model"] == "available"
    print("Bundle, proxied health, schema, invalid request and readiness passed", ready["dependencies"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Expect the provider to be unreachable")
    args = parser.parse_args()
    check_proxy(check_demo(), args.offline)
