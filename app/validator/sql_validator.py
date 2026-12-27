"""Validate a conservative SQLite query subset without rewriting the original SQL."""

import re

import sqlglot
from sqlglot import exp
from sqlglot.tokens import TokenType

from app.errors import InvalidSQL, QueryError, QueryLimitExceeded, RepairableSQL, UnauthorizedSQL
from app.sql_policy import ALLOWED_COLUMNS, ALLOWED_FUNCTIONS, QueryLimits

_FENCE = re.compile(r"```(?:sql|sqlite)?[ \t]*\r?\n(.*?)\r?\n[ \t]*```", re.I | re.S)
_QUERIES = (exp.Select, exp.Union, exp.Intersect, exp.Except)
# SQLGlot node keys, pinned to the parser version in requirements.txt. Unknown
# expressions are rejected even when they occur inside a supported SELECT.
_ALLOWED_NODES = frozenset("""
    select union intersect except from join where group having order ordered limit offset
    with cte subquery table tablealias column identifier alias distinct star
    literal null boolean paren tuple var datatype datatypeparam cast collate
    and or not is eq neq lt lte gt gte between in exists like glob escape
    add sub mul div mod neg pos dpipe case if filter
    count sum avg min max groupconcat abs round coalesce nullif
    lower upper length substring strposition trim
    date currenttime currentdate currenttimestamp timetostr tsordstotimestamp attimezone
    window windowspec rownumber rank denserank percentrank cumedist ntile
    lead lag firstvalue lastvalue nthvalue anonymous
""".split())


def _check_tree(node: exp.Expr, ctes: dict[str, bool], depth: int = 0) -> None:
    if depth > 64:
        raise QueryLimitExceeded()
    if node.key not in _ALLOWED_NODES:
        raise UnauthorizedSQL()
    if isinstance(node, exp.In) and node.args.get("field") is not None:
        # SQLite's "x IN table" shorthand is not an explicit list or subquery.
        raise UnauthorizedSQL()
    if isinstance(node, (exp.Table, exp.Column)):
        if node.catalog or node.db.lower() not in ("", "main"):
            raise UnauthorizedSQL()
    if isinstance(node, exp.Table):
        if not isinstance(node.this, exp.Identifier):  # Includes table-valued functions.
            raise UnauthorizedSQL()
        name = node.name.lower()
        if not node.db and name in ctes:
            if not ctes[name]:  # SQLite can recurse without the RECURSIVE keyword.
                raise UnauthorizedSQL()
        elif name not in ALLOWED_COLUMNS:
            raise UnauthorizedSQL()
    if isinstance(node, exp.Anonymous) and node.name.lower() not in ALLOWED_FUNCTIONS:
        raise UnauthorizedSQL()

    # Only earlier siblings and outer CTEs are visible to a CTE body. A qualified
    # main.table always denotes the underlying table, regardless of shadowing.
    block = node.args.get("with_")
    if block is not None:
        if not isinstance(block, exp.With) or block.args.get("recursive"):
            raise UnauthorizedSQL()
        names = [cte.alias.lower() for cte in block.expressions]
        if len(set(names)) != len(names) or not all(names):
            raise InvalidSQL()
        ctes = {**ctes, **dict.fromkeys(names, False)}
        for cte, name in zip(block.expressions, names):
            if not isinstance(cte, exp.CTE) or not isinstance(cte.this, _QUERIES):
                raise UnauthorizedSQL()
            _check_tree(cte, ctes, depth + 1)
            ctes[name] = True

    for child in node.iter_expressions():
        if child is not block:
            _check_tree(child, ctes, depth + 1)


def _parse(sql: str) -> None:
    dialect = sqlglot.Dialect.get_or_raise("sqlite")
    tokens = dialect.tokenize(sql)
    if not tokens or any(t.comments or sql.startswith("```", t.start) for t in tokens):
        raise InvalidSQL()
    if any(token.token_type == TokenType.SEMICOLON for token in tokens[:-1]):
        raise InvalidSQL()
    if tokens[0].token_type not in (TokenType.SELECT, TokenType.WITH):
        if tokens[0].token_type in (TokenType.VAR, TokenType.STRING, TokenType.IDENTIFIER):
            raise InvalidSQL()
        raise UnauthorizedSQL()

    parser = dialect.parser(error_level=sqlglot.ErrorLevel.IMMEDIATE, max_nodes=1024)
    statements = parser.parse(tokens, sql)
    if len(statements) != 1 or statements[0] is None:
        raise InvalidSQL()
    root = statements[0]
    if not isinstance(root, _QUERIES):
        raise UnauthorizedSQL()
    _check_tree(root, {})
    # All sources and operations must pass policy before any syntax error permits repair.
    if any(not node.expressions for node in root.find_all(exp.Select)):
        raise RepairableSQL()
    # A trailing standalone word on a new line can look like an implicit alias.
    # Require AS in that ambiguous position instead of silently accepting prose.
    body = tokens[:-1] if tokens[-1].token_type == TokenType.SEMICOLON else tokens
    if len(body) > 1 and body[-2].token_type != TokenType.ALIAS:
        if "\n" in sql[body[-2].end + 1:body[-1].start]:
            for alias in root.find_all(exp.Alias, exp.TableAlias):
                name = alias.this if isinstance(alias, exp.TableAlias) else alias.args.get("alias")
                if isinstance(name, exp.Identifier) and name.meta.get("start") == body[-1].start:
                    raise InvalidSQL()


def clean_sql(raw_sql: str, *, limits: QueryLimits | None = None) -> str:
    """Accept bare SQL or one complete fence. Never extract just a plausible prefix."""
    limits = limits or QueryLimits.from_env()
    if not isinstance(raw_sql, str) or "\x00" in raw_sql:
        raise InvalidSQL()
    try:
        if len(raw_sql) > limits.max_sql_bytes or len(raw_sql.encode("utf-8")) > limits.max_sql_bytes:
            raise QueryLimitExceeded()
        sql = raw_sql.strip()
        if sql.startswith("```"):
            match = _FENCE.fullmatch(sql)
            if not match:
                raise InvalidSQL()
            sql = match.group(1).strip()
        _parse(sql)
    except QueryError:
        raise
    except (MemoryError, RecursionError) as exc:
        raise QueryLimitExceeded() from exc
    except Exception as exc:  # Fail closed even for unexpected tokenizer/parser failures.
        raise InvalidSQL() from exc
    return sql


def validate_sql(sql: str) -> bool:
    """Compatibility predicate for structural checks. SQLite resolves actual columns."""
    try:
        clean_sql(sql)
    except (InvalidSQL, UnauthorizedSQL, QueryLimitExceeded):
        return False
    return True
