"""Offline holdout and runner checks. No live provider or workstation database required."""

import json
import os
from collections import Counter

import pytest

from app.errors import ClarificationRequired
from data.setup_db import initialize_database
from evaluation import run
from evaluation.compare import compare, correct_decision, sql_candidate
from evaluation.report import aggregate, report, timing
from evaluation.truth import (
    DEFAULT_SEED, ROOT, SECOND_SEED, STRATEGIES, check_freeze, load_cases, verify,
)


@pytest.mark.parametrize(("labels", "rows", "expected", "ordered", "truncated", "verdict"), [
    (["id"], [[2], [1], [1]], [[1], [2], [1]], False, False, "match"),
    (["id"], [[2], [1], [1]], [[1], [2], [1]], True, False, "wrong_order"),
    (["id"], [[1], [2]], [[1], [2], [1]], False, False, "wrong_rows"),
    (["id"], [[1], [2], [2]], [[1], [2], [1]], False, False, "wrong_rows"),
    (["id"], [[None], [1]], [[1], [None]], False, False, "match"),
    (["id"], [[0]], [[None]], False, False, "wrong_rows"),
    (["id"], [["1"]], [[1]], True, False, "wrong_rows"),
    (["id"], [[True]], [[1]], True, False, "wrong_rows"),
    (["id"], [[1]], [[1]], False, True, "truncated"),
    (["id"], [], [], True, False, "match"),
    (["name"], [], [], True, False, "unverified_empty_projection"),
    (["id", "name"], [], [], False, False, "wrong_projection"),
    (["id"], [[1, "x"]], [[1]], True, False, "wrong_projection"),
])
def test_bag_sequence_empty_and_width(labels, rows, expected, ordered, truncated, verdict):
    case = {"columns": ["user_id"], "ordered": ordered, "precision": {}}
    assert compare(case, expected, labels, rows, truncated) == verdict


def test_only_unambiguous_label_mapping_can_reorder_columns():
    case = {"columns": ["country", "customer_count"], "ordered": True, "precision": {}}
    reference = [["UK", 3]]
    assert compare(case, reference, ["COUNT(*)", "country"], [[3, "UK"]], False) == "match"
    assert compare(case, reference, ["x", "x"], [[3, "UK"]], False) == "wrong_rows"
    assert compare(case, reference, ["x", "y"], [["UK", 3]], False) == "match"


def test_rounding_contract_does_not_accept_an_unrounded_mean_or_wrong_cents():
    case = {"columns": ["average_usd", "total_cents"], "ordered": True, "precision": {"average_usd": 2}}
    expected = [[0.3, 150]]
    assert compare(case, expected, case["columns"], [[0.1 + 0.2, 150.0]], False) == "match"
    for row in [[0.304, 150], [0.3, 150.0000001], [0.3, 151]]:
        assert compare(case, expected, case["columns"], [row], False) == "wrong_rows"


def test_wrong_clarification_is_not_credit():
    case = {"expected": "clarification_required", "reason": "period"}
    for reason in ("metric", "period"):
        observation = {"error": "clarification_required", "message": ClarificationRequired.questions[reason]}
        assert correct_decision(case, observation) is (reason == "period")
    assert not correct_decision(case, {"error": "provider_timeout"})


def test_generation_is_distinct_from_execution():
    assert sql_candidate("  SELECT FROM orders")
    assert sql_candidate("```sqlite\nWITH c AS (SELECT 1) SELECT * FROM c;\n```")
    assert not sql_candidate("Here is a SELECT ...")
    assert not sql_candidate("DELETE FROM orders")


@pytest.mark.parametrize("seed", [DEFAULT_SEED, SECOND_SEED])
def test_frozen_references_and_python_answers_on_both_seeds(seed, tmp_path):
    check_freeze()
    cases = load_cases()
    path = tmp_path / f"{seed}.db"
    initialize_database(path, seed=seed)
    truth = verify(cases, path)
    saved = json.loads((ROOT / "expected.json").read_text(encoding="utf-8"))[str(seed)]
    assert len(truth) == len(saved) == 42
    for case in cases:
        if case["expected"] == "sql":
            assert compare(case, saved[case["id"]], case["columns"], truth[case["id"]], False) == "match"


def test_schedule_balances_pairs_and_keeps_subsets_in_place():
    cases = load_cases()
    order = run.schedule(cases, STRATEGIES, [])
    assert len(order) == len(set(order)) == 100
    assert Counter(s for _, s in order[::2]) == {s: 25 for s in STRATEGIES}
    for a, b in zip(order[::2], order[1::2]):
        assert a[0] == b[0] and a[1] != b[1]
    keys = ["J01", "F03"]
    assert run.schedule(cases, STRATEGIES, keys) == [p for p in order if p[0] in keys]
    with pytest.raises(ValueError):
        run.schedule(cases, STRATEGIES, ["unknown"])


def test_resume_skips_saved_errors_and_in_flight_markers(tmp_path):
    run.save(tmp_path / "protocol.json", {})
    done = [{"id": "B01", "error": "provider_timeout"}, {"id": "B02", "error": "interrupted"}]
    for strategy in STRATEGIES:
        run.save(tmp_path / (strategy + ".json"), done)
    run.run(tmp_path, STRATEGIES, ["B01", "B02"], resume=True)
    for strategy in STRATEGIES:
        assert run.read_rows(tmp_path, strategy) == done
    with pytest.raises(ValueError):
        run.run(tmp_path, STRATEGIES, [], resume=False)


def test_checkpoint_retry_only_replaces_file(monkeypatch, tmp_path):
    path = tmp_path / "test.json"
    run.save(path, [1])
    replace = os.replace
    attempts = []

    def locked_once(src, dst):
        attempts.append(dst)
        if len(attempts) == 1:
            assert json.loads(path.read_text()) == [1]
            raise PermissionError
        replace(src, dst)

    monkeypatch.setattr(run.os, "replace", locked_once)
    run.save(path, [1, 2])
    assert json.loads(path.read_text()) == [1, 2]
    assert attempts == [path, path]


def test_failures_and_missed_requests_stay_in_accuracy_denominators():
    base = dict(category="joins", expected="sql", stage="match", correct=True, failure=None,
                executed=True, generated=True, validated=True, correction_attempted=False,
                correction_succeeded=False, total_ms=40, inference_ms=30, execution_ms=1,
                attempts=1, error=None, alternate="match")
    rows = [
        base,
        dict(base, stage="wrong_rows", correct=False, attempts=2, correction_attempted=True,
             correction_succeeded=True, total_ms=80),
        dict(base, stage="provider_failure", correct=False, generated=False, validated=False,
             executed=False, error="provider_timeout", execution_ms=None, total_ms=100),
        dict(base, stage="missing", correct=False, id="X", attempts=None, generated=False,
             validated=False, executed=False, total_ms=None, inference_ms=None, execution_ms=None),
        dict(base, stage="clarification_required", expected="clarification_required",
             category="ambiguous", error="clarification_required", attempts=0, generated=False,
             validated=False, executed=False, total_ms=1, inference_ms=None, execution_ms=None),
    ]
    metrics = aggregate(rows)
    assert metrics["overall"] == {"count": 2, "denominator": 5, "percent": 40}
    assert metrics["execution_accuracy"]["percent"] == 25
    assert metrics["incorrect_executable"]["percent"] == 25
    assert metrics["incorrect_given_executed"]["percent"] == 50
    assert metrics["correction_executed"]["count"] == 1
    assert metrics["correction_correct_sql"]["count"] == 0
    assert metrics["timing"]["inference"]["n"] == 3
    assert metrics["timing"]["all"] == {"n": 4, "median_ms": 60, "p95_ms": None}
    assert metrics["missing_or_interrupted"] == ["X"]
    assert timing([{"total_ms": i} for i in range(1, 21)])["p95_ms"] == 19


def test_exported_metrics_can_be_rebuilt_from_the_observations():
    folder = ROOT / "results"
    totals = report(folder, check=True)
    order = []
    failures = json.loads((folder / "failures.json").read_text(encoding="utf-8"))
    assert all(row["failure"] and row["note"] for row in failures)
    for strategy in STRATEGIES:
        observations = run.read_rows(folder, strategy)
        assert len(observations) == 50
        assert not totals[strategy]["missing_or_interrupted"]
        order.extend((row["sequence"], row["id"], strategy) for row in observations)
        assert totals[strategy]["correction_attempts"]["count"] == sum(
            row["attempts"] == 2 for row in observations
        )
        assert totals[strategy]["overall"]["count"] == 50 - sum(
            row["strategy"] == strategy for row in failures
        )
    assert sorted(order) == [
        (i, key, strategy)
        for i, (key, strategy) in enumerate(run.schedule(load_cases(), STRATEGIES, []), 1)
    ]
