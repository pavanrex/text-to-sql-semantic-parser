"""Scoring rules fixed before inference. Exact text, positional projections and row bags."""

import re
from collections import Counter
from decimal import Decimal

from app.errors import ClarificationRequired, UnsupportedRequest

# Remap only when the complete projection identifies one unambiguous permutation.
ALIASES = {
    "order_id": {"id"}, "user_id": {"id", "customer_id"}, "product_id": {"id"},
    "category_name": {"name"}, "product_name": {"name"}, "customer_name": {"name"},
    "order_count": {"count(*)", "count", "num_orders"},
    "customer_count": {"count(*)", "count", "num_customers"},
    "product_count": {"count(*)", "count", "num_products"},
}


def projection(columns, labels):
    if len(columns) != len(labels):
        return None
    names = [label.casefold() for label in labels]
    if len(set(names)) == len(names):
        indexes = []
        for column in columns:
            matches = [i for i, label in enumerate(names)
                       if label == column or label in ALIASES.get(column, set())]
            if len(matches) != 1:
                break
            indexes.append(matches[0])
        if len(set(indexes)) == len(columns):
            return indexes
    return list(range(len(columns)))


def cell(value, precision=None):
    if type(value) in (int, float):
        number = Decimal(str(value))
        # The question explicitly asks for rounded output. Do not round a model's
        # unrounded calculation into a match. Allow only sub-millionth noise.
        if precision is not None and number.is_finite() and abs(number) < 10**18:
            rounded = round(number, precision)
            if abs(rounded - number) <= Decimal("0.000001"):
                number = rounded
        return ("number", number)
    return (type(value).__name__, value)


def compare(case, reference, labels, rows, truncated):
    if truncated:
        return "truncated"
    columns = case["columns"]
    indexes = projection(columns, labels)
    if indexes is None or any(len(row) != len(columns) for row in rows):
        return "wrong_projection"
    if not reference and not rows:
        # Empty answers are audited by inspecting the SELECT and predicate too.
        if any(labels[i].casefold() not in {name, *ALIASES.get(name, ())}
               for name, i in zip(columns, indexes)):
            return "unverified_empty_projection"
        return "match"

    def normalize(values, positions):
        return [tuple(cell(row[i], case["precision"].get(name))
                      for name, i in zip(columns, positions)) for row in values]

    actual = normalize(rows, indexes)
    expected = normalize(reference, range(len(columns)))
    if Counter(actual) != Counter(expected):
        return "wrong_rows"
    if case["ordered"] and actual != expected:
        return "wrong_order"
    return "match"


def correct_decision(case, observation):
    kind = case["expected"]
    if kind == "sql" or kind != observation.get("error"):
        return False
    messages = (ClarificationRequired.questions if kind == "clarification_required"
                else UnsupportedRequest.explanations)
    return observation["message"] == messages[case["reason"]]


def sql_candidate(text):
    # A SQL-shaped candidate can still fail the application parser or policy.
    return bool(re.match(r"\s*(?:\x60{3}(?:sql|sqlite)?\s+)?(?:SELECT|WITH)\b", text, re.I))
