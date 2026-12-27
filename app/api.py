"""REST routes and OpenAPI contracts. Blocking routes use FastAPI's worker pool."""

from threading import BoundedSemaphore

from fastapi import APIRouter, Request, Response

from app.config import Settings
from app.errors import (
    ClarificationRequired, InvalidModelOutput, UnsupportedRequest,
    DatabaseConfigurationError, GenerationBusy, InternalError, InvalidProviderResponse,
    InvalidRequest, InvalidSQL, ModelUnavailable, NotReady, ProviderError, ProviderTimeout,
    ProviderUnavailable, QueryDeadlineExceeded, QueryLimitExceeded, SQLExecutionError,
    UnauthorizedSQL,
)
from app.models import (
    ErrorDetail, ErrorResponse, HealthResponse, QueryResponse, Readiness, RootResponse,
    SchemaResponse, query_request_model,
)
from app.pipeline import check_dependencies, run_text_to_sql_pipeline
from app.schema.schema_loader import get_schema

EXAMPLE_ID = "3e15d29b5a954055a594a9ab875fbe5a"
READY_EXAMPLE = {
    "status": "ready",
    "dependencies": {"database": "ok", "ollama": "ok", "model": "available"},
}
NOT_READY_EXAMPLE = {
    "status": "not_ready",
    "dependencies": {"database": "ok", "ollama": "timeout", "model": "unknown"},
    "error": {"code": NotReady.code, "message": NotReady.message, "request_id": EXAMPLE_ID},
}
QUERY_EXAMPLE = {
    "user_query": "How many users are there?",
    "generated_sql": "SELECT COUNT(*) FROM users",
    "columns": ["COUNT(*)"],
    "results": [[100]],
    "metadata": {
        "request_id": EXAMPLE_ID, "row_count": 1, "truncated": False,
        "model": "phi3", "prompt_version": "sqlite-v5", "generation_attempts": 1,
        "correction_attempted": False, "correction_succeeded": False,
        "inference_ms": 1589.736, "validation_ms": 10.154,
        "execution_ms": 0.052, "total_ms": 1603.168,
    },
}


def error_responses(*errors):
    """Group distinct error examples that share an HTTP status."""
    responses = {}
    for error in errors:
        entry = responses.setdefault(error.status, {
            "model": ErrorResponse,
            "content": {"application/json": {"examples": {}}},
        })
        entry["content"]["application/json"]["examples"][error.code] = {
            "value": {"error": {"code": error.code, "message": error.message, "request_id": EXAMPLE_ID}}
        }
    return responses


def build_router(settings: Settings) -> APIRouter:
    router = APIRouter(responses=error_responses(InternalError))
    slots = BoundedSemaphore(settings.max_concurrent_generations)
    QueryRequest = query_request_model(settings.max_question_length)

    @router.get("/", response_model=RootResponse, summary="Identify the API")
    async def root():
        return {"message": "Text-to-SQL API is running"}

    @router.get("/health", response_model=HealthResponse, summary="Check process liveness")
    async def health():
        """Respond without opening SQLite or contacting Ollama."""
        return HealthResponse()

    @router.get(
        "/ready", response_model=Readiness, response_model_exclude_none=True,
        responses={
            200: {"content": {"application/json": {"example": READY_EXAMPLE}}},
            503: {
                "model": Readiness,
                "description": NotReady.message,
                "content": {"application/json": {"example": NOT_READY_EXAMPLE}},
            },
        },
        summary="Check database, Ollama and model availability",
    )
    def ready(request: Request, response: Response):
        """Inspect approved database metadata and the model inventory without inference."""
        dependencies = check_dependencies(settings)
        if dependencies.database == "ok" and dependencies.model == "available":
            return Readiness(status="ready", dependencies=dependencies)
        metrics = request.state.metrics
        response.status_code = NotReady.status
        metrics.error_code = NotReady.code
        return Readiness(
            status="not_ready", dependencies=dependencies,
            error=ErrorDetail(code=NotReady.code, message=NotReady.message, request_id=metrics.request_id),
        )

    @router.get(
        "/schema", response_model=SchemaResponse, responses=error_responses(DatabaseConfigurationError),
        summary="List approved tables and columns",
    )
    def schema():
        """Return keys, types and generated-column flags from the active database."""
        return SchemaResponse(tables=get_schema(settings))

    @router.post(
        "/query", response_model=QueryResponse, summary="Answer a question using local inference",
        responses={
            200: {"content": {"application/json": {"example": QUERY_EXAMPLE}}},
            **error_responses(
                SQLExecutionError, UnauthorizedSQL, QueryLimitExceeded, InvalidRequest, InvalidSQL,
                GenerationBusy, ProviderError, InvalidProviderResponse, ProviderUnavailable,
                ModelUnavailable, DatabaseConfigurationError, ProviderTimeout, QueryDeadlineExceeded,
                ClarificationRequired, UnsupportedRequest, InvalidModelOutput,
            ),
        },
    )
    def query_database(payload: QueryRequest, request: Request):
        """Run protected SQL with at most one repair. A 422 can ask for clarification or report
        an unsupported request. Rows follow the columns array."""
        return run_text_to_sql_pipeline(
            payload.query, settings=settings, metrics=request.state.metrics, generation_slots=slots,
        )

    return router
