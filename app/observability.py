"""Per-request measurements and a deliberately small set of safe log fields."""

import json
import logging
from contextlib import contextmanager
from dataclasses import dataclass, field
from time import perf_counter
from uuid import uuid4

from app.config import Settings

logger = logging.getLogger("text_to_sql.requests")
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.DEBUG)
logger.propagate = False


@dataclass
class RequestMetrics:
    request_id: str = field(default_factory=lambda: uuid4().hex)
    started: float = field(default_factory=perf_counter)
    inference_ms: float | None = None
    validation_ms: float | None = None
    execution_ms: float | None = None
    row_count: int | None = None
    truncated: bool | None = None
    error_code: str | None = None
    generation_attempts: int = 0
    initial_failure: str | None = None
    correction_succeeded: bool = False

    @property
    def correction_attempted(self) -> bool:
        return self.generation_attempts > 1

    def generation_metadata(self, settings: Settings) -> dict:
        return {
            "model": settings.model,
            "prompt_version": settings.prompt_version,
            "generation_attempts": self.generation_attempts,
            "correction_attempted": self.correction_attempted,
            "correction_succeeded": self.correction_succeeded,
        }

    def elapsed_ms(self) -> float:
        return round((perf_counter() - self.started) * 1000, 3)

    @contextmanager
    def measure(self, field_name: str):
        start = perf_counter()
        try:
            yield
        finally:
            previous = getattr(self, field_name) or 0.0
            setattr(self, field_name, round(previous + (perf_counter() - start) * 1000, 3))

    def log(self, settings: Settings, method: str, route: str, status: int) -> None:
        level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO
        if level < logging.getLevelName(settings.log_level):
            return
        logger.log(level, json.dumps({
            "level": logging.getLevelName(level),
            "request_id": self.request_id,
            "method": method,
            "route": route,
            "status": status,
            **self.generation_metadata(settings),
            "initial_failure": self.initial_failure,
            "inference_ms": self.inference_ms,
            "validation_ms": self.validation_ms,
            "execution_ms": self.execution_ms,
            "total_ms": self.elapsed_ms(),
            "row_count": self.row_count,
            "truncated": self.truncated,
            "error_code": self.error_code,
        }, separators=(",", ":")))
