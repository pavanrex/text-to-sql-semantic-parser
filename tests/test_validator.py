import pytest
import sqlglot

from app.errors import InvalidSQL, QueryError, UnauthorizedSQL
from app.validator.sql_validator import clean_sql, validate_sql


def test_clean_and_validate_select():
    sql = "SELECT * FROM users WHERE country = 'USA';"
    cleaned = clean_sql(f"```sql\n{sql}\n```")
    assert cleaned == sql
    assert validate_sql(cleaned)


@pytest.mark.parametrize("label", ["sql", "SQL", "sqlite", ""])
def test_single_fence_preserves_quoted_values_and_identifiers(label):
    sql = """SELECT 'Don''t update; -- /* */ ```sql' AS "drop", [name], `country` FROM users;"""
    assert clean_sql(f" \r\n```{label}\r\n{sql}\r\n```\r\n") == sql
    assert clean_sql(sql) == sql


@pytest.mark.parametrize("value", [
    "", "   ", None, "SELECT", "SELECT FROM users", "SELECT 'unfinished",
    "SELECT 1\0", "SELECT 1; SELECT 2", "SELECT 1;;", ";SELECT 1",
    "SELECT 1; DELETE FROM users", "SELECT 1; unrelated explanation",
    "Here is the SQL:\nSELECT * FROM users;", "SELECT id FROM users\nThanks",
    "SELECT 1 /* explanation */", "SELECT 1 -- explanation",
    "```sql\nSELECT 1", "SELECT 1\n```", "```text\nSELECT 1\n```",
    "```sql\nSELECT 1\n```\n```sql\nSELECT 2\n```",
    "```sql\nSELECT 1;\n```\nDone!", "SELECT 1 UNION ALL SELECT 2; SELECT 3",
])
def test_rejects_malformed_or_extra_output(value):
    with pytest.raises(QueryError):
        clean_sql(value)
    assert not validate_sql(value)


@pytest.mark.parametrize("sql", [
    "INSERT INTO users(id) VALUES(7)", "UPDATE users SET name='new'", "DELETE FROM orders",
    "REPLACE INTO categories VALUES(1,'tools')", "CREATE TABLE other(id INTEGER)",
    "CREATE TEMP TABLE other(id)", "ALTER TABLE products RENAME TO other", "DROP TABLE users",
    "PRAGMA table_info(users)", "ATTACH DATABASE ':memory:' AS extra", "DETACH DATABASE extra",
    "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT demo", "VACUUM", "EXPLAIN SELECT 1",
    "WITH a AS (SELECT 1) DELETE FROM users",
    "WITH a AS (DELETE FROM users RETURNING id) SELECT * FROM a",
    "SELECT * FROM sqlite_master", "SELECT * FROM main.sqlite_schema",
    "SELECT * FROM temp.users", "SELECT * FROM extra.orders", "SELECT extra.users.id FROM users",
    "SELECT * FROM pragma_table_info('users')", "SELECT * FROM json_each('[1,2]')",
    "SELECT * FROM users WHERE id IN forbidden",
    "SELECT (SELECT name FROM other)", "SELECT id FROM users UNION SELECT id FROM other",
    "WITH a AS (SELECT * FROM private) SELECT 1",
    "WITH a AS (SELECT * FROM users) SELECT * FROM main.a",
    "WITH users AS (SELECT * FROM users) SELECT * FROM users",
    "WITH RECURSIVE a AS (SELECT 1) SELECT * FROM a",
    "WITH counter(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM counter) SELECT n FROM counter",
    "SELECT sqlite_version()", "SELECT load_extension('disabled')",
    "SELECT (SELECT randomblob(10))", "SELECT 1 WHERE EXISTS(SELECT other_func())",
])
def test_rejects_unauthorized_operations_at_any_depth(sql):
    with pytest.raises(UnauthorizedSQL):
        clean_sql(sql)
    assert not validate_sql(sql)


def test_parser_failure_cannot_pass_through(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("parser detail")

    monkeypatch.setattr(sqlglot.Dialect, "tokenize", fail)
    with pytest.raises(InvalidSQL, match="Expected one valid"):
        clean_sql("SELECT 1")
