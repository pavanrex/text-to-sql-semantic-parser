import sqlite3
from time import perf_counter

from app.config import Settings
from app.database import metadata_connection
from app.errors import DatabaseConfigurationError
from app.models import Column, ForeignKey, Table
from app.sql_policy import approved_tables


def get_schema(settings: Settings | None = None) -> list[Table]:
    """Use the same approved metadata for the API and the generation prompt."""
    settings = settings or Settings.from_env()
    output = []
    try:
        with metadata_connection(settings.limits, settings.db_path) as conn:
            deadline = perf_counter() + min(settings.limits.timeout_seconds, 1.0)
            conn.set_progress_handler(lambda: perf_counter() >= deadline, 1000)
            tables = approved_tables(conn)
            for table, allowed in sorted(tables.items()):
                columns = []
                keys = []
                for name, kind, pk, hidden in conn.execute(
                    "SELECT name, type, pk, hidden FROM pragma_table_xinfo(?, 'main') ORDER BY cid",
                    (table,),
                ):
                    if name.lower() in allowed:
                        columns.append(Column(name=name, type=kind, generated=hidden in (2, 3)))
                        if pk:
                            keys.append((pk, name))
                links = []
                for child, parent, target in conn.execute(
                    "SELECT [from], [table], [to] FROM pragma_foreign_key_list(?, 'main') "
                    "ORDER BY [from]", (table,),
                ):
                    if child.lower() in allowed and target and target.lower() in tables.get(parent.lower(), ()):
                        links.append(ForeignKey(
                            column=child, referenced_table=parent, referenced_column=target,
                        ))
                output.append(Table(
                    name=table, columns=columns, primary_key=[name for _, name in sorted(keys)],
                    foreign_keys=links,
                ))
    except sqlite3.Error as exc:
        raise DatabaseConfigurationError() from exc
    if not output:
        raise DatabaseConfigurationError()
    return output


def get_schema_text(settings: Settings | None = None) -> str:
    return render_schema(get_schema(settings))


def render_schema(tables: list[Table]) -> str:
    lines = []
    for table in tables:
        fields = [f"{column.name} {column.type}".strip() for column in table.columns]
        if table.primary_key:
            fields.append(f"PK({', '.join(table.primary_key)})")
        for link in table.foreign_keys:
            fields.append(f"FK {link.column} -> {link.referenced_table}.{link.referenced_column}")
        lines.append(f"Table {table.name}({', '.join(fields)})")
    return "\n".join(lines)
