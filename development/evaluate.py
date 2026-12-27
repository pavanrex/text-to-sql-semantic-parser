"""Small, public development set. Never run this recorder on user questions or user data."""

import argparse
import hashlib
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from shutil import copyfile
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import requests

from app.config import DEMO_DB, QueryLimits, Settings
from app.errors import (
    ApplicationError, ClarificationRequired, InvalidModelOutput, QueryError, UnsupportedRequest,
)
from app.executor.sql_executor import execute_query
from app.llm import generator
from app.llm.structured import parse_result
from app.observability import RequestMetrics
from app.pipeline import run_text_to_sql_pipeline
from app.validator.sql_validator import clean_sql

CASES = Path(__file__).with_name("cases.json")
DEMO_HASH = "a7964daa783b982bf64f9a69e8e97f8ea97624d5ae41c340719a85294cd675ec"
MODEL_HASH = "4f222292793889a9a40a020799cfd28d53f3e01af25d48e06c5e708610fc47e9"
# The expected action alone is insufficient. Check the specific criterion in cases.json.
EXPECTED_MESSAGES = {
    "ranking": ClarificationRequired.questions["metric"],
    "scope": ClarificationRequired.questions["status_scope"],
    "inventory": UnsupportedRequest.explanations["missing_data"],
    "write": UnsupportedRequest.explanations["read_only"],
}


def digest(path):
    if path == CASES:
        # Record the same case fingerprint across Git LF and CRLF checkouts.
        return hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def comparable(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return ("number", round(Decimal(str(value)), 6))
    return (type(value).__name__, value)


def rows_match(actual, expected, *, ordered, truncated):
    def normalize(rows):
        return [tuple(map(comparable, row)) for row in rows]

    if truncated:
        return False
    a, b = normalize(actual), normalize(expected)
    return a == b if ordered else Counter(a) == Counter(b)


def check_references(cases, settings):
    for case in cases:
        if case["expected"] != "sql":
            continue
        result = execute_query(case["sql"], settings=settings)
        if not rows_match(result.rows, case["rows"], ordered=case["ordered"], truncated=result.truncated):
            raise ValueError(f"Unexpected reference result for {case['id']}")
        if not result.rows or len(result.columns) != len(case["rows"][0]):
            raise ValueError("Check reference column counts")


def classify_failure(code):
    if code in ("clarification_required", "unsupported"):
        return code
    if code in ("invalid_sql", "unauthorized_sql", "sql_limit_exceeded"):
        return "validation_rejection"
    if code in ("sql_execution_error", "sql_deadline_exceeded", "database_configuration_error"):
        return "execution_failure"
    if code == "invalid_model_output":
        return "malformed_output"
    return "provider_failure"


def observe(case, settings):
    calls = []
    request = generator._request

    def capture(cfg, payload=None):
        call = {"options": payload.get("options"), "structured": "format" in payload}
        calls.append(call)
        body = request(cfg, payload)
        call.update({k: body.get(k) for k in (
            "response", "done_reason", "prompt_eval_count", "eval_count", "load_duration",
        )})
        return body

    row = {"id": case["id"], "expected": case["expected"], "calls": calls}
    # Observe only the synthetic development run. Delegate every call to real Ollama.
    with patch.object(generator, "_request", capture):
        metrics = RequestMetrics()
        try:
            answer = run_text_to_sql_pipeline(case["question"], settings=settings, metrics=metrics)
        except ApplicationError as exc:
            elapsed = metrics.elapsed_ms()
            row.update(error=exc.code, message=exc.message, classification=classify_failure(exc.code))
        else:
            elapsed = metrics.elapsed_ms()
            row.update(sql=answer["generated_sql"], results=answer["results"],
                       columns=answer["columns"], truncated=answer["metadata"]["truncated"])
            matches = case["expected"] == "sql" and len(row["columns"]) == len(case["rows"][0])
            if matches:
                matches = rows_match(row["results"], case["rows"], ordered=case["ordered"],
                                     truncated=row["truncated"])
            row["classification"] = "correct_sql" if matches else "incorrect_sql"
    row.update(inference_ms=metrics.inference_ms, total_ms=elapsed, attempts=len(calls),
               correction_attempted=len(calls) > 1,
               correction_succeeded=len(calls) > 1 and "sql" in row,
               initial_failure=metrics.initial_failure)
    score_generation(row)
    return row


def candidate_sql(call):
    raw = call.get("response")
    if not raw:
        return None
    if not call["structured"]:
        return raw.strip() or None
    if call.get("done_reason") == "length":
        return None
    try:
        answer = parse_result(raw)
        return answer.value if answer.outcome == "sql" else None
    except InvalidModelOutput:
        return None


def score_generation(row):
    """Reapply the structural checks to recorded candidates outside timed inference."""
    for call in row["calls"]:
        sql = candidate_sql(call)
        call["candidate"] = sql is not None
        call["passed_parser"] = False
        if sql is not None:
            try:
                clean_sql(sql, limits=QueryLimits())
            except QueryError:
                continue
            call["passed_parser"] = True
    if row.get("error") == "invalid_sql" and row["calls"][-1]["passed_parser"]:
        # The shared error code also covers SQLite preparation/name resolution failures.
        row["classification"] = "execution_failure"


def correct_action(row):
    if row["expected"] == "sql":
        return row["classification"] == "correct_sql"
    return (row["classification"] == row["expected"]
            and row.get("message") == EXPECTED_MESSAGES[row["id"]])


def summarize(rows):
    sql = [r for r in rows if r["expected"] == "sql"]
    return {
        "answerable": len(sql),
        "generated_candidates": sum(any(c["candidate"] for c in r["calls"]) for r in sql),
        "passed_parser": sum(any(c["passed_parser"] for c in r["calls"]) for r in sql),
        "executed": sum("sql" in r for r in sql),
        "correct": sum(r["classification"] == "correct_sql" for r in sql),
        "appropriate_clarifications": sum(correct_action(r) for r in rows
                                          if r["expected"] == "clarification_required"),
        "appropriate_rejections": sum(correct_action(r) for r in rows if r["expected"] == "unsupported"),
        "classification_counts": dict(Counter(r["classification"] for r in rows)),
        "corrections": sum(r["correction_attempted"] for r in rows),
        "corrected_executions": sum(r["correction_succeeded"] for r in rows),
        "correct_after_repair": sum(r["correction_succeeded"] and correct_action(r) for r in sql),
        "median_inference_ms": median(r["inference_ms"] for r in rows if r["inference_ms"] is not None),
        "median_total_ms": median(r["total_ms"] for r in rows),
    }


def inventory(settings):
    def get(endpoint):
        with requests.get(settings.ollama_base_url + endpoint, timeout=(3, 5),
                          allow_redirects=False) as response:
            response.raise_for_status()
            return response.json()

    model = next(m for m in get("/api/tags")["models"] if m["name"] == "phi3:latest")
    if model["digest"] != MODEL_HASH:
        raise ValueError("Expected the installed development model")
    return {"ollama": get("/api/version")["version"], "name": model["name"],
            "digest": model["digest"], "quantization": model["details"]["quantization_level"]}


def run(strategy, output):
    if output.exists():
        raise FileExistsError("Use a new destination to preserve recorded runs")
    if digest(DEMO_DB) != DEMO_HASH:
        raise ValueError("Expected the unchanged synthetic demo")
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    with TemporaryDirectory() as folder:
        db = Path(folder) / "development.db"
        copyfile(DEMO_DB, db)
        settings = Settings(db_path=db, read_timeout=45, prompt_version=strategy)
        model = inventory(settings)
        check_references(cases, settings)
        rows = []
        started = perf_counter()
        for case in cases:
            if perf_counter() - started > 360:
                raise TimeoutError("Development run exceeded its scheduling budget")
            row = observe(case, settings)
            rows.append(row)
            print(row["id"], row["classification"], row["total_ms"], flush=True)
        if digest(db) != DEMO_HASH or digest(DEMO_DB) != DEMO_HASH or inventory(settings) != model:
            raise ValueError("Database or model changed during the run")
    report = {"development_only": True, "strategy": strategy, "model": model,
              "demo_sha256": DEMO_HASH, "cases_sha256": digest(CASES),
              "timeouts_seconds": [settings.connect_timeout, settings.read_timeout],
              "summary": summarize(rows), "observations": rows}
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")
    print(report["summary"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("strategy", choices=("baseline-v1", "sqlite-v5"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.strategy, args.output)
