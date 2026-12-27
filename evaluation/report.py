"""Reproduce scoring and exports from checkpoints. No model or network access."""

import argparse
import csv
import io
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from app.config import Settings
from app.errors import QueryError
from app.executor.sql_executor import execute_query
from app.validator.sql_validator import clean_sql
from data.setup_db import initialize_database
from evaluation.compare import compare, correct_decision, sql_candidate
from evaluation.run import read_rows
from evaluation.truth import (
    DEFAULT_SEED, MANIFEST, ROOT, SECOND_SEED, STRATEGIES, check_freeze, fingerprint, load_cases, verify,
)


def failure_stage(raw):
    code = raw["error"]
    if code in {"clarification_required", "unsupported"}:
        return code
    if code in {"missing", "interrupted", "internal_error", "invalid_model_output"}:
        return code
    if code in {"sql_deadline_exceeded", "sql_limit_exceeded"}:
        return "resource_limit"
    if code == "invalid_sql":
        try:
            clean_sql(raw["candidates"][-1], limits=Settings().limits)
        except QueryError:
            return "validation_failure"
        return "execution_failure"  # SQLite preparation and name resolution
    if code == "unauthorized_sql":
        return "validation_failure"
    if code in {"sql_execution_error", "database_configuration_error"}:
        return "execution_failure"
    return "provider_failure"


def validate_observation(raw, strategy):
    if raw.get("error") in {"missing", "interrupted"}:
        return
    if (raw["attempts"] > (1 if strategy == STRATEGIES[0] else 2)
            or raw["attempts"] < len(raw["candidates"])
            or raw["generated"] != any(map(sql_candidate, raw["candidates"]))
            or raw["validated"] != (raw["execution_ms"] is not None)
            or raw["correction_attempted"] != (raw["attempts"] == 2)
            or raw["correction_succeeded"] != ("sql" in raw and raw["attempts"] == 2)
            or ("sql" in raw) == ("error" in raw)
            or ("sql" in raw) != (raw["status"] == 200)
            or ("sql" in raw and not (raw["generated"] and raw["validated"]))):
        raise ValueError(f"Inconsistent observation for {strategy} {raw['id']}")


def replay(case, raw, expected, settings, primary):
    try:
        result = execute_query(raw["sql"], settings=settings)
    except QueryError as exc:
        if primary:
            raise
        return exc.code
    if primary and (raw["columns"] != result.columns or raw["truncated"] != result.truncated
                    or [list(r) for r in result.rows] != raw["rows"]):
        raise ValueError(f"Saved SQL and rows disagree for {case['id']}")
    if case["expected"] != "sql":
        return "unexpected_sql"
    return compare(case, expected, result.columns, result.rows, result.truncated)


def score(case, strategy, raw, databases, answers, review):
    validate_observation(raw, strategy)
    key = case["id"]
    expected = case["expected"]
    alternate = None
    if "sql" in raw and expected == "sql":
        stage = replay(case, raw, answers[0][key], databases[0], True)
        alternate = replay(case, raw, answers[1][key], databases[1], False)
        correct = stage == "match"
    elif "sql" in raw:
        stage = replay(case, raw, None, databases[0], True)
        correct = False
    else:
        stage = failure_stage(raw)
        correct = correct_decision(case, raw)
        if not correct and stage in {"clarification_required", "unsupported"}:
            stage = "incorrect_decision"
    # Manual review is bound to the exact stored SQL. It can remove false
    # positives but can never turn any failed result into a correct answer.
    if review.get("veto"):
        if not correct or review["sql"] != raw.get("sql"):
            raise ValueError(f"Invalid semantic override: {strategy}/{key}")
        correct, stage = False, "semantic_mismatch"
    return {
        "id": key, "category": case["category"], "expected": expected, "strategy": strategy,
        "stage": stage, "correct": correct, "alternate": alternate,
        "failure": "" if correct else review.get("category", stage),
        "note": review.get("note", ""), "executed": "sql" in raw,
        **{k: raw.get(k) for k in (
            "error", "attempts", "initial_failure", "generated", "validated", "correction_attempted",
            "correction_succeeded", "inference_ms", "validation_ms", "execution_ms", "total_ms",
        )},
    }


def rate(rows, predicate):
    n = sum(bool(predicate(r)) for r in rows)
    return {"count": n, "denominator": len(rows),
            "percent": round(100 * n / len(rows), 2) if rows else None}


def timing(rows, field="total_ms"):
    values = sorted(r[field] for r in rows if r[field] is not None)
    return {
        "n": len(values), "median_ms": round(median(values), 3) if values else None,
        "p95_ms": values[math.ceil(len(values) * 0.95) - 1] if len(values) >= 20 else None,
    }


def aggregate(rows):
    answerable = [r for r in rows if r["expected"] == "sql"]
    ambiguous = [r for r in rows if r["expected"] == "clarification_required"]
    unsupported = [r for r in rows if r["expected"] == "unsupported"]
    executed = [r for r in answerable if r["executed"]]
    corrected = [r for r in rows if r["correction_attempted"]]
    decisions = [r for r in rows if r["error"] in {"unsupported", "clarification_required"}]
    correct = lambda r: r["correct"]
    wrong_decision = lambda r: r["stage"] == "incorrect_decision"
    return {
        "n": len(rows),
        "missing_or_interrupted": [r["id"] for r in rows if r["stage"] in ("missing", "interrupted")],
        "generation": rate(answerable, lambda r: r["generated"]),
        "validation": rate(answerable, lambda r: r["validated"]),
        "execution": rate(answerable, lambda r: r["executed"]),
        "execution_accuracy": rate(answerable, correct),
        "incorrect_executable": rate(answerable, lambda r: r["executed"] and not r["correct"]),
        "incorrect_given_executed": rate(executed, lambda r: not r["correct"]),
        "ambiguity": rate(ambiguous, correct),
        "unsupported": rate(unsupported, correct),
        "incorrect_decisions": rate(rows, wrong_decision),
        "incorrect_decisions_given_decision": rate(decisions, wrong_decision),
        "incorrect_decisions_on_non_sql": rate(ambiguous + unsupported, wrong_decision),
        "declined_answerable": rate(answerable, wrong_decision),
        "overall": rate(rows, correct),
        "correction_attempts": rate(rows, lambda r: r["correction_attempted"]),
        "correction_executed": rate(corrected, lambda r: r["correction_succeeded"]),
        "correction_correct_sql": rate(corrected, lambda r: r["correction_succeeded"] and r["correct"]),
        "without_inference": rate(rows, lambda r: r["attempts"] == 0),
        "provider_calls": sum(r["attempts"] or 0 for r in rows),
        "stages": dict(Counter(r["stage"] for r in rows)),
        "terminal_failures": {
            stage: {
                "all": rate(rows, lambda r: r["stage"] == stage),
                "answerable": rate(answerable, lambda r: r["stage"] == stage),
            }
            for stage in ("validation_failure", "execution_failure", "provider_failure",
                          "invalid_model_output", "resource_limit")
        },
        "failure_categories": dict(Counter(r["failure"] for r in rows if not r["correct"])),
        "category_accuracy": {
            cat: rate([r for r in rows if r["category"] == cat], correct)
            for cat in sorted({r["category"] for r in rows})
        },
        "timing": {
            "all": timing(rows), "inference": timing(rows, "inference_ms"),
            "answerable": timing(answerable), "answerable_inference": timing(answerable, "inference_ms"),
            "sql_execution": timing(rows, "execution_ms"),
            "successful_sql": timing(executed), "successful_sql_execution": timing(executed, "execution_ms"),
            "successful_sql_inference": timing(executed, "inference_ms"),
            "correct_outcomes": timing([r for r in rows if r["correct"]]),
            "corrected": timing(corrected),
            "one_call": timing([r for r in rows if r["attempts"] == 1]),
        },
        "alternate_matches": rate(executed, lambda r: r["alternate"] == "match"),
        "alternate_matches_given_primary_match": rate(
            [r for r in executed if r["stage"] in ("match", "semantic_mismatch")],
            lambda r: r["alternate"] == "match"),
    }


def paired_table(cases, comparison):
    lookup = {(r["strategy"], r["id"]): r for r in comparison}
    for case in cases:
        item = {k: case[k] for k in ("id", "category", "difficulty", "question", "expected")}
        for strategy in STRATEGIES:
            scored = lookup[strategy, case["id"]]
            item.update({f"{strategy}_{k}": v for k, v in scored.items()
                         if k not in ("strategy", "id", "category", "expected")})
        yield item


def report(folder, check=False):
    check_freeze()
    protocol = json.loads((folder / "protocol.json").read_text(encoding="utf-8"))
    if protocol["protocol"]["freeze_sha256"] != fingerprint(MANIFEST):
        raise ValueError("Protocol uses another freeze")
    cases = load_cases()
    review_path = folder / "review.json"
    review = json.loads(review_path.read_text(encoding="utf-8")) if review_path.exists() else {}
    comparison = []
    metrics = {}
    with TemporaryDirectory() as temp:
        databases, answers = [], []
        for seed in (DEFAULT_SEED, SECOND_SEED):
            db = Path(temp) / f"{seed}.db"
            initialize_database(db, seed=seed)
            answers.append(verify(cases, db))
            databases.append(Settings(db_path=db))
        for strategy in STRATEGIES:
            lookup = {r["id"]: r for r in read_rows(folder, strategy)}
            if set(lookup) - {c["id"] for c in cases}:
                raise ValueError("Unrecognized observation ID")
            group = []
            for case in cases:
                key = case["id"]
                raw = lookup.get(key, {"id": key, "error": "missing"})
                item = score(case, strategy, raw, databases, answers, review.get(strategy, {}).get(key, {}))
                group.append(item)
            comparison.extend(group)
            metrics[strategy] = aggregate(group)

    baseline, improved = (metrics[s] for s in STRATEGIES)
    metrics["change_pp"] = {
        key: round(100 * (improved[key]["count"] - baseline[key]["count"]) / baseline[key]["denominator"], 2)
        for key in ("execution_accuracy", "overall")
    }
    paired = list(paired_table(cases, comparison))
    metrics["paired_answerable"] = dict(Counter(
        "both" if a and b else "baseline_only" if a else "improved_only" if b else "neither"
        for row in paired if row["expected"] == "sql"
        for a, b in [(row["baseline-v1_correct"], row["sqlite-v5_correct"])]
    ))
    comparison.sort(key=lambda r: (r["id"], r["strategy"]))
    failures = [item for item in comparison if not item["correct"]]
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(paired[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(paired)
    exports = {"comparison.csv": stream.getvalue()}
    for name, data in (("metrics", metrics), ("failures", failures)):
        exports[name + ".json"] = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    for name, text in exports.items():
        path = folder / name
        if check:
            if path.read_text(encoding="utf-8") != text:
                raise ValueError(f"Export disagrees with observations: {name}")
        else:
            path.write_text(text, encoding="utf-8", newline="\n")
    return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "results")
    parser.add_argument("--check", action="store_true", help="Verify the exports without rewriting them")
    args = parser.parse_args()
    totals = report(args.output, args.check)
    for version in STRATEGIES:
        s = totals[version]
        print(version, "execution accuracy", s["execution_accuracy"], "overall", s["overall"])
        print("Missing or interrupted:", s["missing_or_interrupted"])
    print("Change in percentage points:", totals["change_pp"])
