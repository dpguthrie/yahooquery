"""Inspect accepted names locally. Availability at Yahoo varies by listing."""

from .constants import MODULES_DICT, SCREENERS
from .discovery import ScreenType, screener_schema
from .fields import FINANCIAL_FIELDS
from .financials import ALIASES, FIELDS, PERIODS, Frequency, Statement, frequencies
from .quotes import QUOTE_SCHEMA


def financial_metrics(
    statement: Statement = "all", *, query: str = "", frequency: Frequency | None = None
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
    term = "".join(query.split()).casefold()
    aliases = {name for alias, name in ALIASES.items() if term in alias.casefold()}
    return {
        name: fields[name]
        for name in sorted(fields)
        if (frequency is None or frequency in frequencies(name))
        and (
            term in name.casefold()
            or term in fields[name].casefold()
            or name in aliases
        )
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
