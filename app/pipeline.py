from threading import BoundedSemaphore

from app.config import Settings
from app.errors import (
    DatabaseConfigurationError, GenerationBusy, InvalidColumn, InvalidProviderResponse,
    ModelUnavailable, ProviderError, ProviderTimeout, RepairableSQL,
)
from app.executor.sql_executor import execute_query
from app.llm.generator import check_model, generate_sql
from app.llm.intent import check_intent
from app.llm.prompts import schema_context
from app.models import Dependencies
from app.observability import RequestMetrics
from app.schema.schema_loader import get_schema


def check_dependencies(settings: Settings) -> Dependencies:
    """Probe both dependencies, even when the first one fails."""
    try:
        get_schema(settings)
        database = "ok"
    except DatabaseConfigurationError:
        database = "unavailable"

    try:
        check_model(settings)
        ollama, model = "ok", "available"
    except ModelUnavailable:
        ollama, model = "ok", "missing"
    except ProviderTimeout:
        ollama, model = "timeout", "unknown"
    except InvalidProviderResponse:
        ollama, model = "invalid_response", "unknown"
    except ProviderError:
        ollama, model = "unavailable", "unknown"
    return Dependencies(database=database, ollama=ollama, model=model)


def run_text_to_sql_pipeline(
    user_query: str, *, settings: Settings | None = None, metrics: RequestMetrics | None = None,
    generation_slots: BoundedSemaphore | None = None,
):
    settings = settings or Settings.from_env()
    metrics = metrics or RequestMetrics()
    tables = get_schema(settings)
    if settings.prompt_version == "sqlite-v5":
        has_status = any(t.name == "orders" and any(c.name == "status" for c in t.columns) for t in tables)
        check_intent(user_query, has_status=has_status)
    schema = schema_context(tables, settings.prompt_version)
    if generation_slots is not None and not generation_slots.acquire(blocking=False):
        raise GenerationBusy()
    try:
        metrics.generation_attempts = 1
        with metrics.measure("inference_ms"):
            raw_sql = generate_sql(user_query, schema, settings)
        try:
            result = execute_query(raw_sql, settings=settings, metrics=metrics)
        except RepairableSQL as failure:
            if settings.prompt_version == "baseline-v1" or settings.max_generation_attempts == 1:
                raise
            metrics.initial_failure = "invalid_column" if isinstance(failure, InvalidColumn) else "invalid_syntax"
            metrics.generation_attempts += 1
            with metrics.measure("inference_ms"):
                corrected = generate_sql(user_query, schema, settings, failure.hint)
            result = execute_query(corrected, settings=settings, metrics=metrics)
            metrics.correction_succeeded = True
    finally:
        if generation_slots is not None:
            generation_slots.release()

    metrics.row_count = len(result.rows)
    metrics.truncated = result.truncated
    return {
        "user_query": user_query,
        "generated_sql": result.sql,
        "columns": result.columns,
        "results": result.rows,
        "metadata": {
            "request_id": metrics.request_id,
            **metrics.generation_metadata(settings),
            "row_count": metrics.row_count,
            "truncated": metrics.truncated,
            "inference_ms": metrics.inference_ms,
            "validation_ms": metrics.validation_ms,
            "execution_ms": result.execution_ms,
            "total_ms": metrics.elapsed_ms(),
        },
    }
