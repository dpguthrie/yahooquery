"""Yahoo screen and visualization queries."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Literal, NamedTuple, get_args

from .constants import VIZ_CONFIG
from .data import Date, Names, epoch, names
from .transport import ResponseError, mapping, records

LookupType = Literal[
    "all",
    "equity",
    "etf",
    "mutualfund",
    "index",
    "future",
    "cryptocurrency",
    "currency",
]
PAGE_SIZE = 100
REPORT_FIELDS = (
    "report_date report_type report_title abstract ticker pdf_url provider "
    "snapshot_url sector id industry investment_rating_status investment_rating "
    "target_price_status eps_status"
).split()


def profile_keys(keys: Names) -> list[str]:
    result = names(keys)
    if not all(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key) for key in result):
        raise ValueError("Use lowercase sector or industry keys")
    return result


def page_rows(items: object, position: object, expected: int, size: int) -> list[dict]:
    if type(position) is not int or position != expected:
        raise ResponseError("Unexpected page offset")
    if not isinstance(items, list) or len(items) > size:
        raise ResponseError("Invalid page rows")
    return records(items)


def check_progress(seen: set, signature: tuple) -> None:
    if signature:
        if signature in seen:
            raise ResponseError("Repeated page")
        seen.add(signature)


def check_page(limit: int, offset: int) -> None:
    if type(limit) is not int or limit < 1 or type(offset) is not int or offset < 0:
        raise ValueError(
            "Use a positive integer limit and a non-negative integer offset"
        )


def _group(operator, clauses):
    if not clauses:
        return {}
    return (
        clauses[0] if len(clauses) == 1 else {"operator": operator, "operands": clauses}
    )


def _query(
    filters: dict[str, Names | None],
    date_field: str,
    start: Date | None,
    end: Date | None,
) -> dict:
    clauses = []
    for key, value in filters.items():
        if value is None:
            continue
        choices = [value] if isinstance(value, str) else list(value)
        if not choices or any(not isinstance(v, str) or not v.strip() for v in choices):
            raise ValueError(f"Invalid {key} filter")
        clauses.append(
            _group("or", [{"operator": "eq", "operands": [key, v]} for v in choices])
        )
    if start is not None and end is not None and epoch(start) >= epoch(end):
        raise ValueError("start must precede end")
    for bound, op in [(start, "gte"), (end, "lt")]:
        if bound is not None:
            day = datetime.fromtimestamp(epoch(bound), UTC).date().isoformat()
            clauses.append({"operator": op, "operands": [date_field, day]})
    return _group("and", clauses)


def documents(page: dict, pos: int) -> list[dict]:
    meta = mapping(page.get("criteriaMeta"), "criteriaMeta")
    if meta.get("offset") != pos:
        raise ResponseError("Unexpected visualization offset")
    if not isinstance(page.get("documents"), list):
        raise ResponseError("Missing visualization documents")
    rows = []
    for document in records(page["documents"]):
        columns = [
            c.get("id") or c.get("label") for c in records(document.get("columns"))
        ]
        if not all(isinstance(c, str) and c for c in columns) or len(
            set(columns)
        ) != len(columns):
            raise ResponseError("Invalid visualization columns")
        if not isinstance(document.get("rows"), list):
            raise ResponseError("Missing visualization rows")
        for values in document["rows"]:
            if not isinstance(values, list) or len(columns) != len(values):
                raise ResponseError("Visualization row width does not match columns")
            rows.append(dict(zip(columns, values, strict=False)))
    return rows


def page_total(page: dict, default: int) -> int:
    total = page.get("total", default)
    if type(total) is not int or total < 0:
        raise ResponseError("Invalid page total")
    return total


def screen_quotes(page: dict, name: str, screen_id: str, start: int) -> list[dict]:
    ids = {str(page.get(key)).lower() for key in ("id", "canonicalName")}
    if screen_id.lower() not in ids and name.lower() not in ids:
        raise ResponseError(f"Wrong screener returned for {name}")
    if page.get("isPremium") is True and page.get("quotes") is None:
        raise ResponseError(f"Yahoo marked {name} as premium and omitted quotes")
    if page.get("start") != start or not isinstance(page.get("quotes"), list):
        raise ResponseError("Invalid screener page")
    quotes = records(page["quotes"])
    if page.get("count") != len(quotes):
        raise ResponseError("Screener count does not match quotes")
    return quotes


def visualization_params(
    kind: str,
    premium: bool,
    filters: dict[str, Names | None],
    start: Date | None,
    end: Date | None,
) -> dict:
    config = VIZ_CONFIG[kind].copy()
    date_field = "report_date" if kind == "report" else "startdatetime"
    if not premium:
        config["isPaywalled"] = False
        if kind == "report":
            config.update(entityIdType="research_reports", includeFields=REPORT_FIELDS)
        elif kind == "trade":
            config["includeFields"] = [*config["includeFields"], "is_active"]
            filters = {**filters, "is_active": "true"}
    config["query"] = _query(filters, date_field, start, end)
    return config


ScreenType = Literal["equity", "etf", "mutualfund"]
SortField = Literal["ticker", "intradayprice", "dayvolume", "intradaymarketcap"]
Market = Literal[
    "US",
    "GB",
    "CA",
    "DE",
    "FR",
    "HK",
    "AU",
    "EUROPE",
    "ASIA",
    "RATES",
    "COMMODITIES",
    "CURRENCIES",
    "CRYPTOCURRENCIES",
]


class ScreenField(NamedTuple):
    kind: str
    unit: str
    operators: tuple[str, ...]


_COMMON = {
    "region": ScreenField("str", "lowercase region code", ("eq",)),
    "intradayprice": ScreenField(
        "number", "listing currency", ("eq", "gt", "gte", "lt", "lte", "between")
    ),
}
_EQUITY = {
    "exchange": ScreenField("str", "exchange code", ("eq",)),
    "sector": ScreenField("str", "sector name", ("eq",)),
    "industry": ScreenField("str", "industry name", ("eq",)),
    "intradaymarketcap": ScreenField("number", "Yahoo listing units", ("gt",)),
    "dayvolume": ScreenField("number", "shares", ("gt",)),
}


def screener_schema(asset_type: ScreenType = "equity") -> dict[str, ScreenField]:
    """List accepted values, units and comparisons for a custom screen."""
    if asset_type not in get_args(ScreenType):
        raise ValueError("Invalid screen asset type")
    return {**_COMMON, **_EQUITY} if asset_type == "equity" else _COMMON.copy()


MAX_LABEL_LENGTH = 100
MAX_DEPTH = 5
MAX_CLAUSES = 50


def screen_query(criteria: tuple, asset_type: ScreenType = "equity") -> dict:
    """Compile a bounded tree of predicates shared by all three screens."""
    fields = screener_schema(asset_type)
    remaining = MAX_CLAUSES

    def clause(node: tuple, depth: int) -> dict:
        nonlocal remaining
        remaining -= 1
        if (
            remaining < 0
            or depth > MAX_DEPTH
            or not isinstance(node, tuple)
            or not node
        ):
            raise ValueError("Invalid or oversized screen criteria")
        if node[0] in ("all", "any"):
            if len(node) in (1, 2) or len(node) - 1 > remaining:
                raise ValueError(
                    "Expected two or more predicates within the clause limit"
                )
            return {
                "operator": "AND" if node[0] == "all" else "OR",
                "operands": [clause(child, depth + 1) for child in node[1:]],
            }
        if len(node) in (3, 4):
            field, op, *values = node
            spec = fields.get(field) if isinstance(field, str) else None
            if not spec or op not in spec.operators:
                raise ValueError("Invalid screen predicate for this asset type")
            if spec.kind == "str":
                value = values[0]
                if (
                    len(values) != 1
                    or not isinstance(value, str)
                    or not 1 <= len(value) <= MAX_LABEL_LENGTH
                    or value.strip() != value
                    or not value.isprintable()
                    or (field == "region" and not re.fullmatch("[a-z]{2}", value))
                    or (
                        field == "exchange"
                        and not re.fullmatch("[A-Z0-9]{1,10}", value)
                    )
                ):
                    raise ValueError(f"Invalid screen value for {field}")
                return {"operator": "EQ", "operands": [field, value]}
            if (
                len(values) == (2 if op == "between" else 1)
                and all(
                    type(v) in (float, int) and 0 <= v < float("inf") for v in values
                )
                and values[0] <= values[-1]
            ):
                return {
                    "operator": "BTWN" if op == "between" else op.upper(),
                    "operands": [field, *values],
                }
        raise ValueError("Invalid screen predicate")

    query = clause(criteria, 1)
    if query["operator"] not in ("AND", "OR"):
        return {"operator": "AND", "operands": [query]}
    return query
