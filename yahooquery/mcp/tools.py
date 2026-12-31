"""Bounded, read-only operations on the public async client."""

from __future__ import annotations

import re
from functools import cache
from math import ceil
from typing import Annotated, ClassVar, get_args

from pydantic import BaseModel, Field, StringConstraints

import yahooquery as yq
from yahooquery.async_client import BATCH_SIZE
from yahooquery.async_endpoints import METRIC_BATCH
from yahooquery.constants import Interval, Period
from yahooquery.data import bounds, symbol_names
from yahooquery.discovery import (
    MAX_CLAUSES,
    MAX_DEPTH,
    PAGE_SIZE,
    LookupType,
    ScreenType,
    SortField,
    screen_query,
)
from yahooquery.fields import METRICS, Template
from yahooquery.financials import (
    Frequency,
    Statement,
    financial_metrics,
    frequencies,
    select_metrics,
)
from yahooquery.history import ALL_EVENTS, HistoryEvent, select_events

from .budget import LimitError, check_requests, history_budget
from .models import (
    Bar,
    FinancialTemplate,
    Listing,
    Match,
    Metadata,
    MetricDetails,
    MetricName,
    Observation,
    Output,
    Quote,
)
from .settings import ServerSettings

Symbol = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, max_length=32, pattern=r"^[A-Za-z0-9^][A-Za-z0-9.^=_-]*$"
    ),
]
Metric = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9]{0,99}$")]
Price = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Region = Annotated[str, StringConstraints(pattern=r"^[a-z]{2}$")]
Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
MAX_OFFSET = 1000
Bound = Annotated[str, StringConstraints(max_length=48)] | int
Symbols = Annotated[list[Symbol], Field(min_length=1)]


class Request(BaseModel, extra="forbid", strict=True):
    open_world: ClassVar[bool] = True
    output: ClassVar[type[Output]]
    invalid_input: ClassVar[str] = "Check ticker symbols against lookup_instruments."

    pageable: ClassVar[bool] = False

    def plan(self, settings: ServerSettings) -> None:
        """Reject invalid or excessive queries before network I/O."""

    def columns(self) -> list[str] | None:
        return None

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        raise NotImplementedError

    def project(self, result: yq.Result, meta: Metadata) -> list[dict]:
        coverage = result.coverage
        if coverage is not None:
            meta.requested = list(coverage.requested)
            meta.with_data = list(coverage.with_data)
            meta.failed = list(coverage.failed)
            meta.empty = list(coverage.empty)
        return result.to_records(allow_partial=True)


class Selection(Request):
    identity: ClassVar[tuple[str, ...]]
    fields: list[Label] | None = Field(default=None, min_length=1)

    @classmethod
    @cache
    def choices(cls) -> list[str]:
        row = get_args(cls.output.model_fields["data"].annotation)[0]
        return list(row.model_json_schema(mode="serialization")["properties"])

    def columns(self) -> list[str] | None:
        if self.fields is None:
            return None
        if not set(self.fields) <= set(self.choices()):
            raise LimitError("Unknown field. Check fields in the tool schema.")
        return list(dict.fromkeys((*self.identity, *self.fields)))


class Page(Request):
    limit: int = Field(default=10, ge=1, le=PAGE_SIZE)
    offset: int = Field(default=0, ge=0, le=MAX_OFFSET)

    def project(self, result: yq.Result, meta: Metadata) -> list[dict]:
        rows = super().project(result, meta)
        meta.page_rows = len(rows)
        end = self.offset + self.limit
        if len(rows) == self.limit and end <= MAX_OFFSET:
            meta.next_offset = end
        return rows

    def local_page(self, rows: list[dict], meta: Metadata) -> list[dict]:
        meta.total_rows = len(rows)
        end = self.offset + self.limit
        if end < len(rows):
            meta.next_offset = end
        return rows[self.offset : end]


class Lookup(Page):
    """Find listings by name, ticker or ISIN. Check exchange and currency."""

    output = Output[Listing]
    asset_type: LookupType = "all"
    invalid_input = "Check the ISIN format and check digit."
    query: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]

    @property
    def is_isin(self) -> bool:
        return bool(re.fullmatch("[A-Za-z]{2}[A-Za-z0-9]{9}[0-9]", self.query))

    def project(self, result, meta):
        if self.is_isin:
            return self.local_page(Request.project(self, result, meta), meta)
        return super().project(result, meta)

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        if self.is_isin:
            if self.asset_type != "all":
                raise LimitError("ISIN resolution requires asset_type=all.")
            return await client.resolve_isin(self.query)
        return await client.lookup(
            self.query, asset_type=self.asset_type, limit=self.limit, offset=self.offset
        )


class Quotes(Selection):
    """Get recent regular-market prices and times. Quotes may be delayed."""

    output = Output[Quote]
    identity = ("symbol", "currency", "regularMarketTime", "exchangeDataDelayedBy")

    symbols: Symbols

    def plan(self, settings):
        check_requests(ceil(len(symbol_names(self.symbols)) / BATCH_SIZE), settings)

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.quotes(self.symbols)


class History(Selection):
    """Get bars. Omit period when passing dates. End is exclusive."""

    output = Output[Bar]
    identity = ("symbol", "date", "timestamp", "currency")
    invalid_input = (
        "Check date order, interval and range. Minute windows support up to 30 days."
    )
    symbols: Symbols
    period: Period = "5d"
    interval: Interval = "1d"
    start: Bound | None = None
    end: Bound | None = None
    prepost: bool = False
    adjust: bool = False
    events: HistoryEvent | list[HistoryEvent] | None = None

    def plan(self, settings):
        if (
            self.start is not None or self.end is not None
        ) and "period" in self.model_fields_set:
            raise LimitError("Omit period when supplying start or end.")
        history_budget(
            len(symbol_names(self.symbols)),
            self.period,
            self.interval,
            self.start,
            self.end,
            settings,
        )

    def columns(self):
        selected = super().columns()
        excluded = set[str](ALL_EVENTS).difference(select_events(self.events))
        if self.adjust:
            excluded.add("adjclose")
        if selected and excluded.intersection(selected):
            raise LimitError(
                "Enable selected events or remove adjclose with adjust=true."
            )
        return selected or [name for name in self.choices() if name not in excluded]

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.history(
            self.symbols,
            period=self.period,
            interval=self.interval,
            start=self.start,
            end=self.end,
            prepost=self.prepost,
            adjust=self.adjust,
            events=self.events,
        )

    def project(self, result, meta):
        rows = super().project(result, meta)
        meta.start, meta.end = self.start, self.end
        if self.start is None and self.end is None:
            meta.period = self.period
        meta.interval, meta.adjust = self.interval, self.adjust
        meta.timezones = {
            key: windows[0]["exchangeTimezoneName"]
            for key, windows in result.metadata.items()
            if windows and windows[0].get("exchangeTimezoneName")
        }
        for row in rows:
            windows = result.metadata.get(row["symbol"], [])
            row["currency"] = windows[0].get("currency") if windows else None
        return rows


class FinancialTemplates(Request):
    """Get Yahoo's layout per symbol. Other metrics may exist outside this layout."""

    output = Output[FinancialTemplate]

    def plan(self, settings):
        check_requests(len(symbol_names(self.symbols)), settings)

    symbols: Symbols

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.financial_templates(self.symbols)


class SearchMetrics(Page):
    """Find metrics offline. Supply a query or a statement, template or frequency."""

    open_world = False
    output = Output[MetricName]
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=10, ge=1, le=len(METRICS))
    query: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    statement: Statement = "all"
    frequency: Frequency | None = None
    template: Template | None = Field(
        default=None,
        description=(
            "Optional display filter from get_financial_templates. N normal, B bank, "
            "I insurance, V investment company. Omit to search all metrics."
        ),
    )

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        if not (
            self.query or self.template or self.frequency or self.statement != "all"
        ):
            raise LimitError(
                "Enter a query or narrow by statement, frequency or template."
            )
        matches = yq.financial_metrics(
            self.statement,
            query=self.query,
            frequency=self.frequency,
            template=self.template,
        )
        rows = [
            {
                "metric": name,
                "statement": METRICS[name]["statement"],
                "yahooId": code,
                "frequencies": frequencies(name),
            }
            for name, code in matches.items()
        ]
        return yq.Result(rows)

    def project(self, result, meta):
        meta.source = "yahooquery"
        return self.local_page(result.data, meta)


class GetMetric(Request):
    """Inspect units, parents and children offline. Use get_financials for values."""

    open_world = False
    output = Output[MetricDetails]
    invalid_input = "Use an exact name, alias or ID from search_financial_metrics."
    metric: Label = Field(description="Exact metric name, alias or Yahoo ID.")

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        info = yq.metric_info(self.metric)
        row = {
            **info,
            "metric": info["name"],
            "yahooId": info["id"],
            "children": {
                code: list(yq.metric_children(info["name"], template=code))
                for code in info["parents"]
            },
        }
        return yq.Result([row])

    def project(self, result, meta):
        meta.source = "yahooquery"
        return super().project(result, meta)


class Financials(Selection):
    """Supply metrics or a statement. Select reportedValue or restatedValue."""

    output = Output[Observation]
    invalid_input = (
        "Check names with search_financial_metrics and verify frequency. "
        "Try TotalRevenue with annual frequency."
    )
    symbols: Symbols
    identity = ("symbol", "metric", "asOfDate", "periodType", "currencyCode")
    statement: Statement | None = None
    start: Bound | None = None
    end: Bound | None = None
    trailing: bool = False
    metrics: list[Metric] | None = Field(
        default=None,
        min_length=1,
        description=(
            "Metric names without frequency prefixes, e.g. "
            "TotalRevenue, BasicEPS or TotalAssets. Use search_financial_metrics."
        ),
    )
    frequency: Frequency = "annual"

    def plan(self, settings):
        if not self.metrics and not self.statement:
            raise LimitError("Provide metrics or a statement.")
        if self.metrics:
            if len(self.metrics) > settings.max_metrics:
                raise LimitError("Too many metrics. Reduce the selection.")
            select_metrics(self.metrics, self.statement or "all")
        bounds(self.start, self.end)
        codes, _ = financial_metrics(
            self.statement or "all", self.frequency, self.metrics, self.trailing
        )
        check_requests(
            ceil(len(codes) / METRIC_BATCH) * len(symbol_names(self.symbols)), settings
        )

    def columns(self):
        columns = super().columns()
        if columns and not {"reportedValue", "restatedValue"}.intersection(columns):
            raise LimitError("Select reportedValue or restatedValue.")
        return columns

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.financials(
            self.symbols,
            statement=self.statement or "all",
            metrics=self.metrics,
            frequency=self.frequency,
            start=self.start,
            end=self.end,
            trailing=self.trailing,
        )

    def project(self, result, meta):
        if isinstance(result, yq.FinancialResult):
            meta.unsupported = result.unsupported
            meta.missing = result.missing
        return super().project(result, meta)


def criterion(node: list, depth: int = 1) -> tuple:
    if depth > MAX_DEPTH or len(node) > MAX_CLAUSES:
        raise ValueError("Oversized criteria")
    return tuple(
        criterion(item, depth + 1) if isinstance(item, list) else item for item in node
    )


class Screen(Page, Selection):
    """Use regions and flat filters or nested criteria. Rank stays in each row."""

    output = Output[Match]
    identity = ("rank", "symbol", "exchange", "currency", "exchangeDataDelayedBy")
    criteria: list | None = Field(
        default=None,
        max_length=MAX_CLAUSES,
        description=(
            "Nested JSON arrays, e.g. ['all', ['region','eq','us'], "
            "['dayvolume','gt',100]]. Omit flat filters."
        ),
    )
    invalid_input = (
        "Check min_price and max_price. Only equities support exchange, "
        "sector, industry, market_cap_gt and volume_gt."
    )
    regions: list[Region] | None = Field(
        default=None,
        min_length=1,
        max_length=5,
        description="Lowercase two-letter regions, e.g. us, ca.",
    )
    asset_type: ScreenType = "equity"
    min_price: Price | None = None
    max_price: Price | None = None
    exchange: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{1,10}$")] | None = (
        None
    )
    sector: Label | None = None
    industry: Label | None = None
    market_cap_gt: Price | None = Field(
        default=None,
        description="Exclusive minimum in Yahoo listing units. Check scale.",
    )
    volume_gt: Price | None = Field(
        default=None, description="Strict lower bound in shares."
    )
    sort_by: SortField = "ticker"
    descending: bool = True

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        query = self.query()
        screen_query(query, self.asset_type)
        return await client.screen(
            query,
            asset_type=self.asset_type,
            sort_by=self.sort_by,
            descending=self.descending,
            limit=self.limit,
            offset=self.offset,
        )

    def query(self) -> tuple:
        if self.criteria is not None:
            if any(
                value is not None
                for value in (
                    self.regions,
                    self.min_price,
                    self.max_price,
                    self.exchange,
                    self.sector,
                    self.industry,
                    self.market_cap_gt,
                    self.volume_gt,
                )
            ):
                raise LimitError("Choose criteria or flat filters, not both.")
            return criterion(self.criteria)
        if not self.regions:
            raise LimitError("Supply regions or nested criteria.")
        regions = [("region", "eq", region) for region in self.regions]
        criteria = regions[0] if len(regions) == 1 else ("any", *regions)
        price: tuple | None
        if self.min_price is not None and self.max_price is not None:
            price = ("intradayprice", "between", self.min_price, self.max_price)
        elif self.min_price is not None:
            price = ("intradayprice", "gte", self.min_price)
        elif self.max_price is not None:
            price = ("intradayprice", "lte", self.max_price)
        else:
            price = None
        filters: list[tuple] = [criteria]
        if price:
            filters.append(price)
        for field, op, value in (
            ("exchange", "eq", self.exchange),
            ("sector", "eq", self.sector),
            ("industry", "eq", self.industry),
            ("intradaymarketcap", "gt", self.market_cap_gt),
            ("dayvolume", "gt", self.volume_gt),
        ):
            if value is not None:
                filters.append((field, op, value))
        return ("all", *filters) if len(filters) > 1 else criteria


TOOLS: dict[str, type[Request]] = {
    "lookup_instruments": Lookup,
    "get_quotes": Quotes,
    "get_price_history": History,
    "get_financial_templates": FinancialTemplates,
    "search_financial_metrics": SearchMetrics,
    "get_financial_metric": GetMetric,
    "get_financials": Financials,
    "screen_instruments": Screen,
}
