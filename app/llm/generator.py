"""One Ollama call per attempt and a non-generating model inventory probe."""

import requests
from urllib3.exceptions import ReadTimeoutError

from app.config import Settings
from app.errors import (
    InvalidModelOutput, InvalidProviderResponse, ModelUnavailable, ProviderError, ProviderTimeout, ProviderUnavailable,
)
from app.llm.prompts import build_prompt
from app.llm.structured import GenerationResult, parse_result


def _request(settings: Settings, payload: dict | None = None) -> dict:
    base = settings.ollama_base_url
    connect, read = settings.connect_timeout, settings.read_timeout
    try:
        if payload is None:
            response = requests.get(
                f"{base}/api/tags", timeout=(min(connect, 1.0), min(read, 2.0)),
                allow_redirects=False,
            )
        else:
            response = requests.post(
                f"{base}/api/generate", json=payload, timeout=(connect, read),
                allow_redirects=False,
            )
        try:
            status = response.status_code
            if status == 404 and payload is not None:
                raise ModelUnavailable()
            if status in (408, 504):
                raise ProviderTimeout()
            if status in (429, 503):
                raise ProviderUnavailable()
            if not 200 <= status < 300:
                raise ProviderError()
            try:
                body = response.json()
            except (ValueError, RecursionError) as exc:
                raise InvalidProviderResponse() from exc
        finally:
            response.close()
    except requests.Timeout as exc:
        raise ProviderTimeout() from exc
    except requests.RequestException as exc:
        # Requests may wrap urllib3's timeout while consuming the response body.
        if exc.args and isinstance(exc.args[0], ReadTimeoutError):
            raise ProviderTimeout() from exc
        raise ProviderUnavailable() from exc

    if not isinstance(body, dict) or "error" in body:
        raise InvalidProviderResponse()
    return body


def check_model(settings: Settings) -> None:
    """Require a matching local tag. An untagged model denotes its latest tag."""
    models = _request(settings).get("models")
    if not isinstance(models, list):
        raise InvalidProviderResponse()
    names = set()
    for entry in models:
        if not isinstance(entry, dict):
            raise InvalidProviderResponse()
        name = entry.get("name") or entry.get("model")
        if not isinstance(name, str) or not name.strip():
            raise InvalidProviderResponse()
        names.add(name.removesuffix(":latest"))
    if settings.model.removesuffix(":latest") not in names:
        raise ModelUnavailable()


def generate_sql(
    user_query: str, schema: str, settings: Settings | None = None, feedback: str | None = None,
) -> str:
    settings = settings or Settings.from_env()
    payload = {
        "model": settings.model, "stream": False,
        "prompt": build_prompt(user_query, schema, settings.prompt_version, feedback),
    }
    structured = settings.prompt_version == "sqlite-v5"
    if structured:
        payload["format"] = GenerationResult.ollama_format()
        payload["options"] = {
            "temperature": settings.temperature, "num_predict": settings.max_generated_tokens,
            "seed": settings.seed,
        }
    body = _request(settings, payload)
    result = body.get("response")
    if body.get("done") is not True or not isinstance(result, str) or not result.strip():
        raise InvalidProviderResponse()
    if not structured:
        return result.strip()
    if body.get("done_reason") == "length":
        raise InvalidModelOutput()
    return parse_result(result).sql_or_raise()
