"""Untrusted Ollama JSON. Only vetted reason codes can produce a public message."""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.errors import ClarificationRequired, InvalidModelOutput, UnsupportedRequest


class GenerationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    outcome: Literal["sql", "clarification_required", "unsupported"]
    value: str = Field(min_length=1)

    @classmethod
    def ollama_format(cls) -> dict:
        # Limit each non-SQL branch to exactly one recognized reason during decoding.
        branches = []
        for outcome, reasons in (
            ("sql", None),
            ("clarification_required", ClarificationRequired.questions),
            ("unsupported", UnsupportedRequest.explanations),
        ):
            branch = cls.model_json_schema()
            branch["properties"]["outcome"] = {"type": "string", "const": outcome}
            if reasons:
                branch["properties"]["value"] = {"type": "string", "enum": list(reasons)}
            branches.append(branch)
        return {"anyOf": branches}

    @model_validator(mode="after")
    def check_outcome(self):
        if self.outcome == "clarification_required" and self.value not in ClarificationRequired.questions:
            raise ValueError("Unknown clarification")
        if self.outcome == "unsupported" and self.value not in UnsupportedRequest.explanations:
            raise ValueError("Unknown unsupported request")
        return self

    def sql_or_raise(self) -> str:
        if self.outcome == "clarification_required":
            raise ClarificationRequired(self.value)
        if self.outcome == "unsupported":
            raise UnsupportedRequest(self.value)
        return self.value


def _unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return obj


def parse_result(text: str) -> GenerationResult:
    try:
        data = json.loads(text, object_pairs_hook=_unique_fields)
        return GenerationResult.model_validate(data)
    except (ValueError, RecursionError, TypeError):
        raise InvalidModelOutput() from None
