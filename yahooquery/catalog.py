"""Inspect accepted names locally. Availability at Yahoo varies by listing."""

from typing import TypedDict

from .constants import MODULES_DICT, SCREENERS
from .discovery import ScreenType, screener_schema
from .fields import FINANCIAL_FIELDS, METRICS, TEMPLATES, Template
from .financials import ALIASES, FIELDS, PERIODS, Frequency, Statement, frequencies
from .quotes import QUOTE_SCHEMA


def financial_metrics(
    statement: Statement = "all",
    *,
    query: str = "",
    frequency: Frequency | None = None,
    template: Template | None = None,
) -> dict[str, str]:
    """Map canonical metric names to Yahoo IDs. Search names, aliases or IDs."""
    if statement == "all":
        fields = FIELDS
    elif statement in FINANCIAL_FIELDS:
        fields = FINANCIAL_FIELDS[statement]
    else:
        raise ValueError(f"Unknown financial statement: {statement}")
    if frequency is not None and frequency not in PERIODS:
        raise ValueError(f"Unknown frequency: {frequency}")
    if template is not None:
        _check_template(template)
    term = "".join(query.split()).casefold()
    aliases = {name for alias, name in ALIASES.items() if term in alias.casefold()}
    return {
        name: fields[name]
        for name in sorted(fields)
        if (frequency is None or frequency in frequencies(name))
        and (template is None or METRICS[name][template])
        and (
            term in name.casefold()
            or term in fields[name].casefold()
            or name in aliases
        )
    }


class MetricInfo(TypedDict):
    name: str
    id: str
    statement: str
    unit: str
    aliases: list[str]
    frequencies: list[str]
    parents: dict[Template, str | None]
    sections: dict[Template, str]


_NAMES = {key.casefold(): name for name, code in FIELDS.items() for key in (name, code)}
_NAMES.update({alias.casefold(): name for alias, name in ALIASES.items()})


def _resolve(metric: str) -> str:
    name = _NAMES.get("".join(metric.split()).casefold())
    if name is None:
        raise ValueError(f"Unknown financial metric: {metric}")
    return name


def _check_template(template: Template) -> None:
    if template not in TEMPLATES:
        raise ValueError(f"Unknown financial template: {template}. Use N, B, I or V.")


def metric_parents(metric: str) -> dict[Template, str | None]:
    """Map each applicable template to its direct parent metric, if any."""
    row = METRICS[_resolve(metric)]
    return {
        code: parent if parent in FIELDS else None
        for code in TEMPLATES
        if (parent := row[code])
    }


def metric_children(metric: str, *, template: Template) -> dict[str, str]:
    """Map direct child names to IDs in one display template. Rows can overlap."""
    _check_template(template)
    parent = _resolve(metric)
    return {
        name: row["yahoo_id"]
        for name, row in METRICS.items()
        if row[template] == parent
    }


def metric_info(metric: str) -> MetricInfo:
    """Describe one exact metric name, alias or Yahoo ID without contacting Yahoo."""
    name = _resolve(metric)
    row = METRICS[name]
    return {
        "name": name,
        "id": row["yahoo_id"],
        "statement": row["statement"],
        "unit": row["unit"],
        "aliases": [alias for alias, target in ALIASES.items() if target == name],
        "frequencies": list(frequencies(name)),
        "parents": metric_parents(name),
        "sections": {
            code: row[code].removeprefix("Section / ")
            for code in TEMPLATES
            if row[code].startswith("Section / ")
        },
    }


def predefined_screeners() -> dict[str, str]:
    """Map known screeners() names to their titles."""
    return {name: SCREENERS[name]["title"] for name in sorted(SCREENERS)}


def screener_fields(asset_type: ScreenType = "equity") -> dict[str, tuple[str, ...]]:
    """Map screen() predicate fields to their supported operators."""
    return {
        name: field.operators for name, field in screener_schema(asset_type).items()
    }


def summary_modules() -> tuple[str, ...]:
    """List the modules requested by summary(modules="*")."""
    return tuple(sorted(MODULES_DICT))


def quote_fields() -> tuple[str, ...]:
    """List core quotes() fields. Yahoo can omit fields or supply others."""
    return tuple(sorted({"symbol", *QUOTE_SCHEMA}))
