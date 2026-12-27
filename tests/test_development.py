"""Published development fixtures are intentionally separate from any held-out questions."""

import json

import pytest

from app.config import Settings
from app.executor.sql_executor import execute_query
from data.seed import CATALOG
from development.evaluate import (
    CASES, DEMO_HASH, MODEL_HASH, check_references, digest, rows_match, score_generation, summarize,
)
from tests.test_reference_queries import independent_answers


@pytest.mark.parametrize(("actual", "expected", "ordered", "truncated", "matches"), [
    ([[1], [2], [1]], [[1], [1], [2]], False, False, True),
    ([[1], [2], [1]], [[1], [1], [2]], True, False, False),
    ([[1], [1]], [[1]], False, False, False),
    ([[None, "x"]], [[None, "x"]], True, False, True),
    ([[0]], [[None]], False, False, False),
    ([[1]], [["1"]], False, False, False),
    ([[0.1 + 0.2]], [[0.3]], False, False, True),
    ([[100.01]], [[100]], True, False, False),
    ([[1]], [[1]], True, True, False),
    ([], [], False, False, True),
])
def test_comparison(actual, expected, ordered, truncated, matches):
    assert rows_match(actual, expected, ordered=ordered, truncated=truncated) is matches


def test_development_references_against_base_rows(demo):
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    check_references(cases, Settings.from_env())
    answers = independent_answers(demo)
    answers["Q03"] = [(name, cents / 100) for name, cents in answers["Q03"]]
    answers["laptop"] = [(name, cat) for cat, items in CATALOG.items() for name, _ in items
                         if name == "Laptop"]
    answers["count"] = [(len(list(demo.execute("SELECT id FROM users"))),)]
    assert len({case["id"] for case in cases}) == len(cases)
    for case in cases:
        if case["expected"] == "sql":
            assert rows_match(execute_query(case["sql"]).rows, answers[case["id"]],
                              ordered=case["ordered"], truncated=False)


@pytest.mark.parametrize("name", ["baseline", "structured", "constrained", "sql_first", "improved"])
def test_saved_run_and_reference_comparisons(name, demo):
    report = json.loads(CASES.with_name(name + ".json").read_text(encoding="utf-8"))
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    rows = report["observations"]
    assert report["development_only"]
    assert report["demo_sha256"] == DEMO_HASH and report["model"]["digest"] == MODEL_HASH
    assert report["cases_sha256"] == digest(CASES)
    assert [r["id"] for r in rows] == [c["id"] for c in cases]
    assert report["summary"] == summarize(rows)
    for case, row in zip(cases, rows):
        rescored = json.loads(json.dumps(row))
        score_generation(rescored)
        assert rescored == row
        assert case["expected"] == row["expected"]
        assert row["attempts"] == len(row["calls"]) <= 2
        assert row["correction_attempted"] == (row["attempts"] == 2)
        assert row["correction_succeeded"] == (row["attempts"] == 2 and "sql" in row)
        if "sql" not in row:
            assert "error" in row
            continue
        replay = execute_query(row["sql"])
        assert replay.columns == row["columns"]
        assert rows_match(replay.rows, row["results"], ordered=case.get("ordered", False), truncated=False)
        assert replay.truncated == row["truncated"]
        matches = case["expected"] == "sql" and rows_match(
            row["results"], case["rows"], ordered=case["ordered"], truncated=replay.truncated,
        )
        assert row["classification"] == ("correct_sql" if matches else "incorrect_sql")
