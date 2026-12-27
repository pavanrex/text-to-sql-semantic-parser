from unittest.mock import Mock

import pytest
import requests
from urllib3.exceptions import ReadTimeoutError

from app.config import Settings
from app.errors import (
    InvalidProviderResponse, ModelUnavailable, ProviderError, ProviderTimeout, ProviderUnavailable,
)
from app.llm import generator
from app.schema.schema_loader import get_schema_text


def test_generator_sends_schema_and_question_without_live_inference(demo, monkeypatch):
    schema = get_schema_text()
    query = "Show all users from USA"
    sql = "SELECT * FROM users WHERE country = 'USA';"
    post = Mock()
    post.return_value.status_code = 200
    post.return_value.json.return_value = {"response": f"  {sql}  ", "done": True}
    monkeypatch.setattr(generator.requests, "post", post)

    assert generator.generate_sql(query, schema, Settings(prompt_version="baseline-v1")) == sql
    post.assert_called_once()
    payload = post.call_args.kwargs["json"]
    assert payload["model"] == "phi3"
    assert schema in payload["prompt"]
    assert query in payload["prompt"]
    assert post.call_args.kwargs["timeout"] == (3, 90)
    post.return_value.close.assert_called_once()


def test_custom_provider_one_attempt(monkeypatch):
    settings = Settings(ollama_base_url="http://localhost:1234", model="phi3:latest",
                        connect_timeout=0.5, read_timeout=4, prompt_version="baseline-v1")
    post = Mock()
    post.return_value.status_code = 200
    post.return_value.json.return_value = {"response": "SELECT 1", "done": True}
    monkeypatch.setattr(requests, "post", post)
    assert generator.generate_sql("question", "schema", settings) == "SELECT 1"
    post.assert_called_once()
    assert post.call_args.args == ("http://localhost:1234/api/generate",)
    options = post.call_args.kwargs
    assert options["allow_redirects"] is False
    assert options["timeout"] == (0.5, 4)
    assert options["json"]["model"] == "phi3:latest"
    assert options["json"]["stream"] is False
    post.return_value.close.assert_called_once()


@pytest.mark.parametrize(("failure", "error"), [
    (requests.ConnectionError("refused"), ProviderUnavailable),
    (requests.ConnectTimeout("late"), ProviderTimeout),
    (requests.ReadTimeout("late"), ProviderTimeout),
    (requests.ConnectionError(ReadTimeoutError(None, None, "late")), ProviderTimeout),
    (requests.RequestException("failed"), ProviderUnavailable),
])
def test_connection_errors_do_not_retry(monkeypatch, failure, error):
    post = Mock(side_effect=failure)
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(error):
        generator.generate_sql("question", "schema")
    post.assert_called_once()


@pytest.mark.parametrize(("status", "error"), [
    (301, ProviderError), (400, ProviderError), (404, ModelUnavailable),
    (408, ProviderTimeout), (429, ProviderUnavailable), (500, ProviderError),
    (503, ProviderUnavailable), (504, ProviderTimeout),
])
def test_http_failures_close_without_using_error_bodies(monkeypatch, status, error):
    post = Mock()
    post.return_value.status_code = status
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(error) as caught:
        generator.generate_sql("question", "schema")
    assert type(caught.value) is error
    post.assert_called_once()
    post.return_value.json.assert_not_called()
    post.return_value.close.assert_called_once()


@pytest.mark.parametrize("body", [
    None, [], {}, {"response": "SELECT 1"}, {"done": True}, {"response": "", "done": True},
    {"response": "   ", "done": True}, {"response": 42, "done": True},
    {"response": "SELECT 1", "done": False}, {"response": "SELECT 1", "done": 1},
    {"error": "private_marker", "done": True, "response": "SELECT 1"},
    ValueError("private_marker"),
])
def test_bad_json_or_incomplete_response_is_sanitized_and_closed(monkeypatch, body):
    post = Mock()
    post.return_value.status_code = 200
    if isinstance(body, Exception):
        post.return_value.json.side_effect = body
    else:
        post.return_value.json.return_value = body
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(InvalidProviderResponse) as caught:
        generator.generate_sql("question", "schema")
    assert "private_marker" not in str(caught.value)
    post.return_value.close.assert_called_once()
    post.assert_called_once()
