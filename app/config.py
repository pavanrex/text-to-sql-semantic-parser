"""Validated settings. Server instances take one immutable snapshot at creation."""

import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from app.errors import DatabaseConfigurationError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEMO_DB = PROJECT_ROOT / "data" / "demo.db"
LEGACY_DB = PROJECT_ROOT / "data" / "database.db"


def database_path(path: str | Path | None = None) -> Path:
    """Resolve relative paths from the project root, including for standalone setup."""
    if path is None:
        path = os.environ.get("TEXT_TO_SQL_DB_PATH") or DEMO_DB
    return (PROJECT_ROOT / Path(path).expanduser()).resolve()


@dataclass(frozen=True)
class QueryLimits:
    max_rows: int = 200
    timeout_seconds: float = 3.0
    max_sql_bytes: int = 16_384
    max_result_bytes: int = 512 * 1024

    def __post_init__(self):
        for value, low, high in (
            (self.max_rows, 1, 1000),
            (self.max_sql_bytes, 1, 65536),
            (self.max_result_bytes, 2, 2 * 1024 * 1024),
        ):
            if type(value) is not int or not low <= value <= high:
                raise DatabaseConfigurationError()
        seconds = self.timeout_seconds
        if type(seconds) not in (int, float) or not 0.01 <= seconds <= 30 or not math.isfinite(seconds):
            raise DatabaseConfigurationError()

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None):
        env = os.environ if env is None else env
        try:
            return cls(
                max_rows=int(env.get("TEXT_TO_SQL_MAX_ROWS", cls.max_rows)),
                timeout_seconds=float(env.get("TEXT_TO_SQL_TIMEOUT_SECONDS", cls.timeout_seconds)),
                max_sql_bytes=int(env.get("TEXT_TO_SQL_MAX_SQL_BYTES", cls.max_sql_bytes)),
                max_result_bytes=int(env.get("TEXT_TO_SQL_MAX_RESULT_BYTES", cls.max_result_bytes)),
            )
        except (ValueError, OverflowError):
            raise DatabaseConfigurationError() from None


def _origin(value: str) -> str:
    """Require a plain HTTP(S) origin without credentials, paths, queries or fragments."""
    try:
        url = urlsplit(value)
        if (
            url.scheme not in ("http", "https") or not url.hostname
            or url.username is not None or url.password is not None
            or url.path not in ("", "/") or url.port == 0 or url.netloc.endswith(":")
            or re.search(r"[\s\\?#*]", value)
        ):
            raise DatabaseConfigurationError()
        return f"{url.scheme}://{url.netloc}"
    except (TypeError, ValueError):
        raise DatabaseConfigurationError() from None


@dataclass(frozen=True)
class Settings:
    db_path: Path = DEMO_DB
    ollama_base_url: str = "http://127.0.0.1:11434"
    model: str = "phi3"
    prompt_version: str = "sqlite-v5"
    temperature: float = 0.0
    max_generated_tokens: int = 256
    seed: int = 42
    max_generation_attempts: int = 2
    connect_timeout: float = 3.0
    read_timeout: float = 90.0
    max_question_length: int = 2000
    max_concurrent_generations: int = 1
    cors_origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")
    log_level: str = "INFO"
    limits: QueryLimits = QueryLimits()

    def __post_init__(self):
        if not self.cors_origins or not isinstance(self.cors_origins, tuple):
            raise DatabaseConfigurationError()
        if not isinstance(self.model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,127}", self.model):
            raise DatabaseConfigurationError()
        if self.prompt_version not in ("baseline-v1", "sqlite-v5"):
            raise DatabaseConfigurationError()
        if type(self.temperature) not in (int, float) or not 0 <= self.temperature <= 1:
            raise DatabaseConfigurationError()
        for value, low, high in (
            (self.max_generated_tokens, 32, 1024), (self.seed, 0, 2**31 - 1),
            (self.max_generation_attempts, 1, 2),
        ):
            if type(value) is not int or not low <= value <= high:
                raise DatabaseConfigurationError()
        for value, high in ((self.connect_timeout, 30), (self.read_timeout, 600)):
            if type(value) not in (int, float) or not 0.01 <= value <= high:
                raise DatabaseConfigurationError()
        for value, high in ((self.max_question_length, 16000), (self.max_concurrent_generations, 16)):
            if type(value) is not int or not 1 <= value <= high:
                raise DatabaseConfigurationError()
        if self.log_level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            raise DatabaseConfigurationError()
        if not isinstance(self.limits, QueryLimits) or not self.db_path:
            raise DatabaseConfigurationError()
        try:
            object.__setattr__(self, "db_path", database_path(self.db_path))
            object.__setattr__(self, "ollama_base_url", _origin(self.ollama_base_url))
            object.__setattr__(self, "cors_origins", tuple(_origin(o) for o in self.cors_origins))
        except (TypeError, ValueError, OSError, RuntimeError):
            raise DatabaseConfigurationError() from None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None):
        env = os.environ if env is None else env
        origins = env.get("TEXT_TO_SQL_CORS_ORIGINS", ",".join(cls.cors_origins))
        try:
            return cls(
                db_path=env.get("TEXT_TO_SQL_DB_PATH", DEMO_DB),
                ollama_base_url=env.get("TEXT_TO_SQL_OLLAMA_BASE_URL", cls.ollama_base_url),
                model=env.get("TEXT_TO_SQL_OLLAMA_MODEL", cls.model),
                prompt_version=env.get("TEXT_TO_SQL_PROMPT_VERSION", cls.prompt_version),
                temperature=float(env.get("TEXT_TO_SQL_TEMPERATURE", cls.temperature)),
                max_generated_tokens=int(env.get("TEXT_TO_SQL_MAX_GENERATED_TOKENS", cls.max_generated_tokens)),
                seed=int(env.get("TEXT_TO_SQL_SEED", cls.seed)),
                max_generation_attempts=int(env.get(
                    "TEXT_TO_SQL_MAX_GENERATION_ATTEMPTS", cls.max_generation_attempts
                )),
                connect_timeout=float(env.get("TEXT_TO_SQL_CONNECT_TIMEOUT_SECONDS", cls.connect_timeout)),
                read_timeout=float(env.get("TEXT_TO_SQL_READ_TIMEOUT_SECONDS", cls.read_timeout)),
                max_question_length=int(env.get("TEXT_TO_SQL_MAX_QUESTION_LENGTH", cls.max_question_length)),
                max_concurrent_generations=int(env.get(
                    "TEXT_TO_SQL_MAX_CONCURRENT_GENERATIONS", cls.max_concurrent_generations
                )),
                cors_origins=tuple(origin.strip() for origin in origins.split(",")),
                log_level=env.get("TEXT_TO_SQL_LOG_LEVEL", cls.log_level).upper(),
                limits=QueryLimits.from_env(env),
            )
        except (TypeError, ValueError, OverflowError):
            raise DatabaseConfigurationError() from None
