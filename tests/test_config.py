from dataclasses import FrozenInstanceError
from pathlib import Path
from traceback import format_exception

import pytest

from app.config import DEMO_DB, PROJECT_ROOT, QueryLimits, Settings
from app.errors import DatabaseConfigurationError


def test_documented_settings_match_defaults():
    example = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
    values = dict(line.split("=", 1) for line in example.splitlines() if line and not line.startswith("#"))
    settings = Settings.from_env({})
    assert Settings.from_env(values) == settings == Settings()
    assert settings.db_path == DEMO_DB
    assert settings.limits == QueryLimits()
    assert settings.model == "phi3"
    assert settings.max_question_length == 2000
    assert settings.max_concurrent_generations == 1
    with pytest.raises(FrozenInstanceError):
        settings.model = "changed"


def test_environment_overrides_are_typed_and_isolated(tmp_path):
    env = {
        "TEXT_TO_SQL_DB_PATH": str(tmp_path / "different.db"),
        "TEXT_TO_SQL_OLLAMA_BASE_URL": "http://localhost:1337/",
        "TEXT_TO_SQL_OLLAMA_MODEL": "phi3:latest",
        "TEXT_TO_SQL_CONNECT_TIMEOUT_SECONDS": "0.5",
        "TEXT_TO_SQL_READ_TIMEOUT_SECONDS": "4.5",
        "TEXT_TO_SQL_MAX_ROWS": "5",
        "TEXT_TO_SQL_MAX_SQL_BYTES": "2500",
        "TEXT_TO_SQL_MAX_RESULT_BYTES": "300",
        "TEXT_TO_SQL_TIMEOUT_SECONDS": "1.25",
        "TEXT_TO_SQL_MAX_QUESTION_LENGTH": "8",
        "TEXT_TO_SQL_MAX_CONCURRENT_GENERATIONS": "2",
        "TEXT_TO_SQL_CORS_ORIGINS": "http://localhost:4000, https://example.test",
        "TEXT_TO_SQL_LOG_LEVEL": "warning",
    }
    settings = Settings.from_env(env)
    assert settings.db_path == Path(env["TEXT_TO_SQL_DB_PATH"])
    assert (settings.ollama_base_url, settings.model) == ("http://localhost:1337", "phi3:latest")
    assert (settings.connect_timeout, settings.read_timeout) == (0.5, 4.5)
    assert settings.limits == QueryLimits(5, 1.25, 2500, 300)
    assert (settings.max_question_length, settings.max_concurrent_generations) == (8, 2)
    assert settings.cors_origins == ("http://localhost:4000", "https://example.test")
    assert settings.log_level == "WARNING"
    assert Settings.from_env({}).db_path == DEMO_DB
    assert Settings.from_env({"TEXT_TO_SQL_DB_PATH": "data/demo.db"}).db_path == DEMO_DB


@pytest.mark.parametrize(("key", "value"), [
    ("DB_PATH", ""), ("OLLAMA_BASE_URL", "file:///tmp"), ("OLLAMA_BASE_URL", "http://"),
    ("OLLAMA_BASE_URL", "http://account:private_marker@localhost"),
    ("OLLAMA_BASE_URL", "http://localhost:123/path"), ("OLLAMA_BASE_URL", "https://host?key=private_marker"),
    ("OLLAMA_BASE_URL", "http://localhost:99999"), ("OLLAMA_MODEL", "  "),
    ("OLLAMA_MODEL", "bad\nname"), ("CONNECT_TIMEOUT_SECONDS", "0"),
    ("CONNECT_TIMEOUT_SECONDS", "NaN"), ("READ_TIMEOUT_SECONDS", "inf"),
    ("READ_TIMEOUT_SECONDS", "abc"), ("READ_TIMEOUT_SECONDS", "601"),
    ("MAX_CONCURRENT_GENERATIONS", "0"), ("MAX_CONCURRENT_GENERATIONS", "17"),
    ("MAX_QUESTION_LENGTH", "-3"), ("MAX_QUESTION_LENGTH", "3.1"),
    ("MAX_ROWS", "private_marker"), ("OLLAMA_BASE_URL", "http://localhost:private_marker"),
    ("CORS_ORIGINS", "*"), ("CORS_ORIGINS", "http://localhost:5173/path"),
    ("CORS_ORIGINS", "https://allowed.test,"), ("LOG_LEVEL", "invalid"),
    ("TIMEOUT_SECONDS", "0"), ("MAX_ROWS", "5000"),
])
def test_invalid_configuration_is_rejected_without_echoing_input(key, value):
    with pytest.raises(DatabaseConfigurationError) as exc:
        Settings.from_env({"TEXT_TO_SQL_" + key: value})
    assert "private_marker" not in "".join(format_exception(exc.value))
