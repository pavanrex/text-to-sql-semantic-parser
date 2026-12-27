"""Conservative business checks. SQLite authorization remains the security boundary."""

import re

from app.errors import ClarificationRequired, UnsupportedRequest

_CHANGE = re.compile(
    r"^(?:(?:can|could|would) you |please )*(?:update|delete|insert|modify|change|"
    r"remove|drop|alter|truncate|create table|set the status)\b"
)
_INVENTORY = re.compile(
    r"\b(?:inventory|in stock|stock (?:levels?|quantity|quantities|on hand|remaining)|"
    r"(?:available|current|remaining) stock|units? on hand)\b"
)
_FINANCIAL = re.compile(r"\b(?:revenue|sales|spending|spent|spend)\b")
_SCOPE = re.compile(r"\b(?:gross|delivered|cancelled|refunded|pending|shipped|all (?:order )?statuses|"
                    r"all orders|by status|each status)\b")
_RANKING = re.compile(r"\b(?:best|worst|top|bottom)\s+(?:\d+\s+)?(?:products?|customers?|users?|categories)\b")
_MEASURE = re.compile(r"\b(?:by|based on|according to|quantity|units?|count|number|price|value|amount|orders?)\b")


def check_intent(question: str, *, has_status: bool) -> None:
    # Leave quoted names such as 'Inventory' out of these high-confidence rules.
    words = " ".join(re.sub(r"""(?:'[^']*'|"[^"]*")""", " ", question.lower()).split())
    if _CHANGE.search(words):
        raise UnsupportedRequest("read_only")
    if _INVENTORY.search(words):
        raise UnsupportedRequest("missing_data")
    if has_status and _FINANCIAL.search(words) and not _SCOPE.search(question.lower()):
        raise ClarificationRequired("status_scope")
    if _RANKING.search(words) and not (_MEASURE.search(words) or _FINANCIAL.search(words)):
        raise ClarificationRequired("metric")
