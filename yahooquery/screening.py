"""Offline screener discovery, typed expressions and provider record validation."""

from __future__ import annotations

import csv
import json
import operator
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import get_close_matches
from functools import cache
from pathlib import Path
from typing import Any

from .discovery import MAX_CLAUSES, MAX_DEPTH, MAX_LABEL_LENGTH, ScreenType
from .result import Result
from .transport import ResponseError


class ScreenError(ValueError):
    """An invalid screen that can be corrected before contacting Yahoo."""

    def __init__(self, message: str, **details):
        super().__init__(message)
        self.details = details


@dataclass(frozen=True)
class _Spec:
    asset: str
    name: str
    id: str
    key: str
    category: str
    unit: str
    period: str
    operators: tuple[str, ...]
    sortable: bool
    availability: str
    aliases: str
    provider_sortable: str

    @property
    def kind(self) -> str:
        if self.unit == "unknown":
            return "unknown"
        return "str" if self.unit == "text" else "number"

    def info(self) -> dict:
        return dict(
            field=self.name,
            asset_type=self.asset,
            category=self.category,
            kind=self.kind,
            unit=self.unit,
            period=self.period or None,
            operators=self.operators,
            sortable=self.sortable,
            availability=self.availability,
            aliases=self.aliases,
            example=_example(self),
        )


_EXAMPLES = {
    "region": "us",
    "sector": "Technology",
    "industry": "Semiconductors",
    "gross_expense_ratio_pct": 0.25,
    "fund_family": "Vanguard",
    "category": "Large Blend",
    "primary_sector": "Technology",
    "peer_group": "Technology Hardware",
    "market_cap": 10_000_000_000,
    "volume": 1_000_000,
    "net_expense_ratio_pct": 0.1,
    "trailing_pe": 25,
    "return_on_equity_pct": 20,
}


def _example(spec: _Spec) -> dict | None:
    if not spec.operators:
        return None
    value = _EXAMPLES.get(spec.name, 15 if spec.unit == "percent" else 1)
    if spec.name == "symbol":
        value = {"equity": "AAPL", "etf": "VTI", "mutualfund": "VTSAX"}[spec.asset]
    if spec.name == "exchange":
        value = {"equity": "NMS", "etf": "PCX", "mutualfund": "NAS"}[spec.asset]
    op = spec.operators[0]
    if spec.name in ("trailing_pe", "net_expense_ratio_pct", "gross_expense_ratio_pct"):
        op = "lt"
    return {"field": spec.name, "op": op, "value": value}


@cache
def _catalog() -> dict[str, dict[str, _Spec]]:
    out: dict[str, dict[str, _Spec]] = {}
    with Path(__file__).with_name("screen_fields.csv").open(encoding="utf-8") as source:
        for row in csv.DictReader(source):
            spec: dict[str, Any] = dict(row)
            spec["operators"] = tuple(row["operators"].split())
            spec["sortable"] = row["sortable"] == "1"
            item = _Spec(**spec)
            out.setdefault(item.asset, {})[item.name] = item
    return out


def _fields(asset: str) -> dict[str, _Spec]:
    if asset not in _catalog():
        raise ScreenError("Choose equity, etf or mutualfund.")
    return _catalog()[asset]


def _spec(asset: str, name: str) -> _Spec:
    fields = _fields(asset)
    if not re.fullmatch("[a-zA-Z0-9_]{1,100}", name):
        raise ScreenError("Use the field name from screen_fields().")
    if name not in fields:
        suggestions = get_close_matches(name, fields, n=3)
        raise ScreenError(
            f"Unknown {asset} field {name!r}. Try {suggestions or 'screen_fields()'}.",
            code="unknown_field",
            field=name,
            suggestions=suggestions,
        )
    return fields[name]


_SHORT_TERM = 3  # Match abbreviations such as PE as whole words.


def screen_fields(
    asset_type: ScreenType = "equity",
    *,
    query: str = "",
    category: str | None = None,
    include_unavailable: bool = False,
) -> list[dict]:
    """Search expression fields, periods and aliases locally."""
    terms = re.findall(r"[a-z0-9]+", query.lower().replace("/", ""))
    result = []
    for spec in _fields(asset_type).values():
        if category and spec.category != category:
            continue
        if not include_unavailable and spec.availability != "public":
            continue
        text = " ".join((spec.name, spec.aliases, spec.category, spec.period))
        words = re.findall(r"[a-z0-9]+", text.lower())
        if query.casefold() == spec.id.casefold() or all(
            term in words or (len(term) > _SHORT_TERM and term in text)
            for term in terms
        ):
            result.append(spec.info())
    if query:
        key = query.lower().replace(" ", "_")
        result.sort(key=lambda row: (row["field"] != key, key not in row["field"]))
    return result


@cache
def _options() -> dict:
    return json.loads(
        Path(__file__).with_name("screen_values.json").read_text(encoding="utf-8")
    )


def screen_values(
    field: str,
    *,
    asset_type: ScreenType = "equity",
    sector: str | None = None,
    region: str | None = None,
) -> dict[str, str]:
    """Known choices and labels, not an exhaustive validation list."""
    spec = _spec(asset_type, field)
    if spec.kind != "str" or not spec.operators:
        raise ScreenError("Choose a categorical filter.")
    if (sector and field != "industry") or (region and field != "exchange"):
        raise ScreenError("Use sector with industry or region with exchange.")
    opts = _options()
    if field == "region":
        return opts["region"].copy()
    if field == "exchange":
        markets = (
            {"us": {"NAS": "Nasdaq"}}
            if asset_type == "mutualfund"
            else opts["exchange"]
        )
        return markets.get(region or "us", {}).copy()
    groups = opts["industry"]
    if field == "industry":
        return {
            i: i for s, items in groups.items() if sector in (None, s) for i in items
        }
    if field in ("sector", "primary_sector"):
        values = groups
    elif field == "fund_family":
        values = opts[field][asset_type]
    else:
        values = opts.get(field, [])
    return {s: s for s in values}


@dataclass(frozen=True, eq=False)
class Column:
    asset: ScreenType
    name: str

    def info(self) -> dict:
        return _spec(self.asset, self.name).info()

    def __eq__(self, value: object) -> Expression:  # type: ignore[override]
        return _predicate(self.asset, self.name, "eq", value)

    def __ne__(self, value: object) -> Any:
        raise ScreenError("Use a supported comparison from field.info().")

    def __bool__(self):
        raise ScreenError("Compare a screen field to a value.")


class Choice(Column):
    def values(
        self, *, sector: str | None = None, region: str | None = None
    ) -> dict[str, str]:
        return screen_values(
            self.name, asset_type=self.asset, sector=sector, region=region
        )

    def is_in(self, values: Sequence[str]) -> Expression:
        return _predicate(self.asset, self.name, "in", values)


class Number(Column):
    def __gt__(self, value: float) -> Expression:
        return _predicate(self.asset, self.name, "gt", value)

    def __lt__(self, value: float) -> Expression:
        return _predicate(self.asset, self.name, "lt", value)

    def between(self, low: float, high: float) -> Expression:
        return _predicate(self.asset, self.name, "between", [low, high])


@dataclass(frozen=True, eq=False)
class Expression:
    asset: ScreenType
    op: str
    args: tuple

    def __or__(self, other: Expression) -> Expression:
        return _group("any", (self, other))

    def __and__(self, other: Expression) -> Expression:
        return _group("all", (self, other))

    def __bool__(self):
        raise ScreenError("Use & or | with parentheses, or between() for ranges.")

    def as_dict(self) -> dict:
        if self.op in ("all", "any"):
            return {self.op: [x.as_dict() for x in self.args]}
        name, *values = self.args
        return {
            "field": name,
            "op": self.op,
            "value": values if self.op == "between" else values[0],
        }


def _group(op: str, terms: tuple[Expression, ...]) -> Expression:
    if not 1 <= len(terms) <= MAX_CLAUSES or not all(
        isinstance(x, Expression) for x in terms
    ):
        raise ScreenError(
            "Pass one or more screen expressions within the clause limit."
        )
    if any(t.asset != terms[0].asset for t in terms):
        raise ScreenError("A screen must use a single asset type.")
    return terms[0] if len(terms) == 1 else Expression(terms[0].asset, op, terms)


def _valid(spec: _Spec, v: object) -> bool:
    if spec.kind == "number":
        return (
            isinstance(v, float | int)
            and not isinstance(v, bool)
            and -float("inf") < v < float("inf")
        )
    if (
        not isinstance(v, str)
        or not 1 <= len(v) <= MAX_LABEL_LENGTH
        or v.strip() != v
        or not v.isprintable()
    ):
        return False
    if spec.name == "region":
        return bool(re.fullmatch("[a-z]{2}", v))
    if spec.name == "exchange":
        return bool(re.fullmatch("[A-Z0-9]{1,10}", v))
    return True


def _predicate(asset: ScreenType, name: str, op: str, value: object) -> Expression:
    spec = _spec(asset, name)
    if op not in spec.operators:
        raise ScreenError(
            f"{name} supports {', '.join(spec.operators) or 'no filters'} "
            f"({spec.availability}).",
            code="unsupported_operator",
            field=name,
            operators=spec.operators,
            example=_example(spec),
        )
    if op == "in" and isinstance(value, list | tuple) and len(value) < MAX_CLAUSES:
        return _group("any", tuple(_predicate(asset, name, "eq", v) for v in value))
    values = (
        tuple(value)
        if op == "between" and isinstance(value, list | tuple)
        else (value,)
    )
    if (
        op == "in"
        or len(values) != (2 if op == "between" else 1)
        or not all(_valid(spec, v) for v in values)
        or (op == "between" and values[0] > values[1])
    ):
        raise ScreenError(
            f"Invalid {name}. Expected {spec.kind} ({spec.unit}). Check bounds.",
            code="invalid_value",
            field=name,
            unit=spec.unit,
            example=_example(spec),
        )
    return Expression(asset, op, (name, *values))


def _parse(asset: ScreenType, node: dict, depth: int = 1) -> Expression:
    if depth > MAX_DEPTH or not isinstance(node, dict):
        raise ScreenError("Expected a filter object within five levels.")
    for op in ("all", "any"):
        if set(node) == {op}:
            items = node[op]
            if not isinstance(items, list) or not 1 < len(items) <= MAX_CLAUSES:
                raise ScreenError("Groups require 2 to 50 filters.")
            return _group(op, tuple(_parse(asset, item, depth + 1) for item in items))
    if (
        set(node) != {"field", "op", "value"}
        or not isinstance(node["field"], str)
        or not isinstance(node["op"], str)
    ):
        raise ScreenError("Use field, op and value, or an all/any group.")
    return _predicate(asset, node["field"], node["op"], node["value"])


def _walk(node: Expression, depth: int = 1):
    if depth > MAX_DEPTH:
        raise ScreenError("Use at most five levels of screen conditions.")
    yield node
    if node.op in ("all", "any"):
        for child in node.args:
            yield from _walk(child, depth + 1)


def _compile(node: Expression) -> dict:
    if node.op in ("all", "any"):
        return {
            "operator": "AND" if node.op == "all" else "OR",
            "operands": [_compile(child) for child in node.args],
        }
    name, *values = node.args
    return {
        "operator": "BTWN" if node.op == "between" else node.op.upper(),
        "operands": [_spec(node.asset, name).id, *values],
    }


def _failures(node: Expression, row: dict) -> list[str]:
    if node.op in ("all", "any"):
        children = [_failures(child, row) for child in node.args]
        if node.op == "any" and [] in children:
            return []
        return [name for group in children for name in group]
    name, *values = node.args
    actual = row.get(name)
    if actual is None:
        return [name]
    if node.op == "between":
        ok = values[0] <= actual <= values[1]
    else:
        ok = {"eq": operator.eq, "gt": operator.gt, "lt": operator.lt}[node.op](
            actual, values[0]
        )
    return [] if ok else [name]


@dataclass(frozen=True, init=False)
class Screen:
    """Reusable criteria shared by Client, AsyncClient and MCP."""

    expression: Expression
    fields: tuple[str, ...]

    def __init__(self, *conditions: Expression):
        root = _group("all", conditions)
        names: dict[str, None] = {}
        for index, node in enumerate(_walk(root)):
            if index >= MAX_CLAUSES:
                raise ScreenError("At most 50 clauses including groups are supported.")
            if node.op not in ("all", "any"):
                names[node.args[0]] = None
        object.__setattr__(self, "expression", root)
        object.__setattr__(self, "fields", tuple(names))

    @property
    def asset_type(self) -> ScreenType:
        return self.expression.asset

    @classmethod
    def from_filters(
        cls, filters: list[dict], *, asset_type: ScreenType = "equity"
    ) -> Screen:
        """Build a screen from JSON-compatible objects with implicit AND."""
        if not isinstance(filters, list) or not 1 <= len(filters) <= MAX_CLAUSES:
            raise ScreenError("Supply 1 to 50 filter objects.")
        return cls(*(_parse(asset_type, item) for item in filters))

    def explain(self) -> dict:
        """Return normalized filters and units without network I/O."""
        return {
            "asset_type": self.asset_type,
            "filters": [self.expression.as_dict()],
            "units": {n: _spec(self.asset_type, n).unit for n in self.fields},
        }

    def _column(self, item: Column | str) -> _Spec:
        if isinstance(item, Column):
            if item.asset != self.asset_type:
                raise ScreenError("A screen must use a single asset type.")
            item = item.name
        if not isinstance(item, str):
            raise ScreenError("Use a column or field name.")
        spec = _spec(self.asset_type, item)
        if spec.availability != "public":
            raise ScreenError(f"{item} is {spec.availability} and unavailable.")
        return spec

    def _plan(
        self,
        sort_by: Column | str,
        fields: Sequence[Column | str] | None,
        descending: bool,
    ) -> Plan:
        sort = self._column(
            "symbol" if isinstance(sort_by, str) and sort_by == "ticker" else sort_by
        )
        if not sort.sortable:
            raise ScreenError(
                f"{sort.name} is not sortable.", code="invalid_sort", field=sort.name
            )
        if fields is not None and (
            not isinstance(fields, tuple | list) or len(fields) > MAX_CLAUSES
        ):
            raise ScreenError("Select up to 50 columns as a list or tuple.")
        names = dict.fromkeys(
            (
                "symbol",
                *self.fields,
                sort.name,
                *(self._column(item).name for item in fields or ()),
            )
        )
        columns = tuple(self._column(name) for name in names)
        query = _compile(self.expression)
        if self.expression.op not in ("all", "any"):
            query = {"operator": "AND", "operands": [query]}
        payload = dict(
            quoteType=self.asset_type.upper(),
            sortField=sort.id,
            sortType="DESC" if descending else "ASC",
            query=query,
            includeFields=[s.id for s in columns],
        )
        return Plan(payload, columns, self.expression, sort.name)


@dataclass
class ScreenResult(Result[list[dict]]):
    """A provider page with stable ranks and explicit verification outcomes."""

    total: int | None = None
    offset: int = 0
    unverified: dict[str, list[str]] = field(default_factory=dict)

    @property
    def symbols(self) -> list[str]:
        return [r["symbol"] for r in self.data]

    @property
    def verified_symbols(self) -> list[str]:
        return [s for s in self.symbols if s not in self.unverified]

    @property
    def has_more(self) -> bool | None:
        return None if self.total is None else self.offset + len(self.data) < self.total


@dataclass(frozen=True)
class Plan:
    payload: dict
    columns: tuple[_Spec, ...]
    expression: Expression
    sort: str

    def result(self, rows: list[dict], total: int | None, offset: int) -> ScreenResult:
        schema: dict[str, type] = {
            "rank": int,
            **{s.name: str if s.kind == "str" else float for s in self.columns},
        }
        result = ScreenResult([], total=total, offset=offset, _schema=schema)
        seen = set()
        for rank, item in enumerate(rows, offset + 1):
            row: dict = {"rank": rank}
            for spec in self.columns:
                value = item.get(spec.key)
                if value is not None and not _valid(spec, value):
                    raise ResponseError(f"Unexpected screen value for {spec.name}")
                row[spec.name] = value
            symbol = row["symbol"]
            if not symbol or symbol in seen:
                raise ResponseError("Missing or duplicate ticker in screen")
            seen.add(symbol)
            failed = _failures(self.expression, row)
            if row[self.sort] is None:
                failed.append(self.sort)
            if failed:
                result.unverified[symbol] = list(dict.fromkeys(failed))
            result.data.append(row)
        return result
