"""Render the parameterized .sql files shipped in `mimic_mortality/sql/`.

Templates use Jinja2 syntax (`{{ obs_hours }}`, `{% for %}`), the same convention used by dbt,
so a template can be read, diffed and pasted into the BigQuery console almost as plain SQL.
Undefined parameters raise an error instead of silently rendering as empty strings.
"""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

SQL_DIR = Path(__file__).parent / "sql"

_env = Environment(
    loader=FileSystemLoader(str(SQL_DIR)),
    undefined=StrictUndefined,
    keep_trailing_newline=True,
)


def render_sql(template: str, **params) -> str:
    """Render `sql/<template>` with the given parameters.

    Example:
        render_sql("cohort/cohort_labeled.sql", **cfg.template_params(), filters=[...])
    """
    return _env.get_template(template).render(**params)


def list_templates() -> list[str]:
    return sorted(str(p.relative_to(SQL_DIR)) for p in SQL_DIR.rglob("*.sql"))
