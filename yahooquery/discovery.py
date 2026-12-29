"""Yahoo screen and visualization queries."""

from __future__ import annotations

from datetime import datetime, timezone

from .constants import VIZ_CONFIG
from .data import Date, Names, epoch
from .transport import ResponseError, mapping, records

PAGE_SIZE = 100
REPORT_FIELDS = (
    "report_date report_type report_title abstract ticker pdf_url provider "
    "snapshot_url sector id industry investment_rating_status investment_rating "
    "target_price_status eps_status"
).split()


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
            day = datetime.fromtimestamp(epoch(bound), timezone.utc).date().isoformat()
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
            rows.append(dict(zip(columns, values)))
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
