"""Public FastAPI contracts. Schema descriptions are also used to build the model context."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, StringConstraints


def query_request_model(max_length: int) -> type[BaseModel]:
    """Bind the runtime question length to validation and the OpenAPI schema."""
    class QueryRequest(BaseModel):
        model_config = ConfigDict(extra="forbid")
        query: Annotated[
            str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=max_length)
        ] = Field(examples=["How many users are there?"])

    return QueryRequest


SqlValue = StrictStr | StrictInt | StrictFloat | None


class QueryMetadata(BaseModel):
    request_id: str
    model: str
    prompt_version: Literal["baseline-v1", "sqlite-v5"]
    generation_attempts: int = Field(ge=1, le=2)
    correction_attempted: bool
    correction_succeeded: bool = Field(description="A second attempt executed successfully. Accuracy is unknown.")
    row_count: int = Field(ge=0)
    truncated: bool
    inference_ms: float = Field(ge=0)
    validation_ms: float = Field(ge=0)
    execution_ms: float = Field(ge=0)
    total_ms: float = Field(ge=0, description="Server time through result assembly, in milliseconds.")


class QueryResponse(BaseModel):
    user_query: str
    generated_sql: str
    columns: list[str] = Field(description="Ordered SQLite output labels, including aliases and duplicates.")
    results: list[list[SqlValue]]
    metadata: QueryMetadata


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class RootResponse(BaseModel):
    message: str


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class Dependencies(BaseModel):
    database: Literal["ok", "unavailable"]
    ollama: Literal["ok", "unavailable", "timeout", "invalid_response"]
    model: Literal["available", "missing", "unknown"]


class Readiness(BaseModel):
    status: Literal["ready", "not_ready"]
    dependencies: Dependencies
    error: ErrorDetail | None = None


class Column(BaseModel):
    name: str
    type: str
    generated: bool


class ForeignKey(BaseModel):
    column: str
    referenced_table: str
    referenced_column: str


class Table(BaseModel):
    name: str
    columns: list[Column]
    primary_key: list[str]
    foreign_keys: list[ForeignKey]


class SchemaResponse(BaseModel):
    tables: list[Table]
