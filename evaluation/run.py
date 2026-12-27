"""Serial live benchmark. Only the natural-language question goes into the production pipeline."""

import argparse
import json
import os
import platform
import random
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from time import sleep

import requests
import sqlglot

from app import pipeline
from app.config import DEMO_DB, Settings
from app.errors import ApplicationError
from app.observability import RequestMetrics
from development.evaluate import DEMO_HASH, digest, inventory
from evaluation.compare import sql_candidate
from evaluation.truth import (
    MANIFEST, STRATEGIES, check_freeze, fingerprint, isolated_databases, load_cases, verify,
)

ORDER_SEED = 82026
WARMUP = {"model": "phi3", "prompt": "Return the word ready.", "stream": False,
          "options": {"num_predict": 8, "temperature": 0, "seed": 42}}


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save(path, data):
    # Never partially overwrite a completed checkpoint, even on interruption.
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    # Windows readers can briefly hold a handle without delete sharing. Only
    # retry the atomic file replacement, never the measured pipeline call.
    for attempt in range(7):
        try:
            os.replace(temp, path)
            break
        except PermissionError:
            if attempt == 6:
                raise
            sleep(0.05 * (2 ** attempt))


def schedule(cases, strategies, selected):
    ids = [c["id"] for c in cases]
    if set(selected) - set(ids):
        raise ValueError("Unknown case ID")
    random.Random(ORDER_SEED).shuffle(ids)
    return [(key, strategy) for i, key in enumerate(ids) if not selected or key in selected
            for strategy in (strategies if i % 2 == 0 else strategies[::-1])]


def warmup(settings):
    with requests.post(settings.ollama_base_url + "/api/generate", json=WARMUP,
                       timeout=(3, 45), allow_redirects=False) as response:
        response.raise_for_status()
        body = response.json()
        if body.get("done") is not True:
            raise RuntimeError("Warm-up did not complete")
    with requests.get(settings.ollama_base_url + "/api/ps", timeout=(3, 5)) as response:
        response.raise_for_status()
        model = next(m for m in response.json()["models"] if m["name"] == "phi3:latest")
        return {k: model.get(k) for k in ("context_length", "size_vram", "size")}


@contextmanager
def record_candidates(candidates):
    # This single-threaded CLI observes the real generator's return, including SQL
    # that subsequently fails validation. Never substitute a reply or alter a prompt.
    original = pipeline.generate_sql

    def traced(*args, **kwargs):
        text = original(*args, **kwargs)
        candidates.append(text)
        return text

    pipeline.generate_sql = traced
    try:
        yield
    finally:
        pipeline.generate_sql = original


def measure(question, settings, slots):
    candidates = []
    with record_candidates(candidates):
        metrics = RequestMetrics()
        try:
            result = pipeline.run_text_to_sql_pipeline(
                question, settings=settings, metrics=metrics, generation_slots=slots,
            )
        except ApplicationError as exc:
            total = metrics.elapsed_ms()
            data = {"error": exc.code, "message": exc.message, "status": exc.status}
        except Exception:
            total = metrics.elapsed_ms()
            data = {"error": "internal_error", "status": 500}
        else:
            total = metrics.elapsed_ms()
            data = {"sql": result["generated_sql"], "columns": result["columns"],
                    "rows": result["results"], "truncated": result["metadata"]["truncated"], "status": 200}
    return {
        **data, "candidates": candidates, "generated": any(map(sql_candidate, candidates)),
        "validated": metrics.execution_ms is not None, "attempts": metrics.generation_attempts,
        "initial_failure": metrics.initial_failure, "correction_attempted": metrics.correction_attempted,
        "correction_succeeded": metrics.correction_succeeded, "inference_ms": metrics.inference_ms,
        "validation_ms": metrics.validation_ms, "execution_ms": metrics.execution_ms, "total_ms": total,
    }


def protocol(settings, model):
    config = asdict(settings)
    for key in ("db_path", "prompt_version", "max_generation_attempts", "temperature", "seed",
                "max_generated_tokens"):
        config.pop(key)
    return {
        "freeze_sha256": fingerprint(MANIFEST), "model": model, "settings": config,
        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        "sqlglot": sqlglot.__version__, "os": platform.system(), "architecture": platform.machine(),
        "logical_cpus": os.cpu_count(), "order_seed": ORDER_SEED, "warmup": WARMUP,
        "strategies": {
            STRATEGIES[0]: {"format": "text", "options": None, "attempt_limit": 1},
            STRATEGIES[1]: {"format": "json_schema", "attempt_limit": settings.max_generation_attempts,
                            "options": {"temperature": settings.temperature, "seed": settings.seed,
                                        "num_predict": settings.max_generated_tokens}},
        },
    }


def read_rows(folder, strategy):
    path = folder / (strategy + ".json")
    rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate measurement")
    return rows


def run(folder, strategies, selected, resume):
    check_freeze()
    cases = load_cases()
    plan = schedule(cases, strategies, selected)
    questions = {c["id"]: c["question"] for c in cases}
    info = folder / "protocol.json"
    if info.exists() != resume:
        raise ValueError("Use --resume for an existing run or a fresh output directory for a new run")
    if not resume and folder.exists() and any(folder.iterdir()):
        raise FileExistsError("Choose an empty output directory")
    folder.mkdir(parents=True, exist_ok=True)
    records = {s: read_rows(folder, s) for s in STRATEGIES}
    recorded = {(row["id"], s) for s in STRATEGIES for row in records[s]}
    pending = [pair for pair in plan if pair not in recorded]
    if not pending:
        print("Selection already recorded. No inference.")
        return
    with TemporaryDirectory() as temp:
        primary, alternate = isolated_databases(Path(temp))
        for path in (primary, alternate):
            verify(cases, path)
        configs = {s: Settings(db_path=primary, prompt_version=s, read_timeout=45) for s in STRATEGIES}
        settings = configs[STRATEGIES[1]]
        model = inventory(settings)
        spec = json.loads(json.dumps(protocol(settings, model)))
        log = json.loads(info.read_text(encoding="utf-8")) if resume else {"protocol": spec, "sessions": []}
        if spec != log["protocol"]:
            raise ValueError("Refusing to mix protocols on resume")
        session = {"started_utc": timestamp(), "selected": selected or "all", "strategies": strategies,
                   "runtime": warmup(settings)}
        log["sessions"].append(session)
        save(info, log)
        slots = BoundedSemaphore(settings.max_concurrent_generations)
        for index, (key, strategy) in enumerate(pending, 1):
            check_freeze()
            rows = records[strategy]
            dest = folder / (strategy + ".json")
            # A crash during inference leaves an explicit interrupted observation.
            # Resume skips it to avoid giving any question a second draw.
            row = {"id": key, "sequence": len(recorded) + index, "started_utc": timestamp(),
                   "error": "interrupted"}
            rows.append(row)
            save(dest, rows)
            print(f"[{index}/{len(pending)}] {key} {strategy}", end=" ", flush=True)
            result = measure(questions[key], configs[strategy], slots)
            row.pop("error")
            row.update(result)
            save(dest, rows)
            print(row.get("error", "executed"), row["total_ms"], "ms", flush=True)
            if digest(primary) != DEMO_HASH:
                raise ValueError("Database copy changed")
        if digest(DEMO_DB) != DEMO_HASH or inventory(settings) != model:
            raise ValueError("Database or provider changed")
        check_freeze()
        session["finished_utc"] = timestamp()
        save(info, log)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--strategy", choices=(*STRATEGIES, "both"), default="both")
    parser.add_argument("--ids", nargs="+", default=[])
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    run(args.output, STRATEGIES if args.strategy == "both" else (args.strategy,), args.ids, args.resume)
