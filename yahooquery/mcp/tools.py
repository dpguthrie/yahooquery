"""Bounded, read-only operations on the public async client."""

from __future__ import annotations

import re
from collections.abc import Mapping
from math import ceil
from typing import Annotated

from pydantic import Field, StringConstraints

import yahooquery as yq
from yahooquery.async_client import BATCH_SIZE
from yahooquery.async_endpoints import METRIC_BATCH
from yahooquery.constants import Interval, Period
from yahooquery.data import bounds, symbol_names
from yahooquery.discovery import (
    MAX_CLAUSES,
    MAX_DEPTH,
    LookupType,
    ScreenType,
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

from . import models, research
from .budget import LimitError, check_requests, history_budget
from .models import (
    Bar,
    FinancialTemplate,
    Listing,
    Match,
    MetricDetails,
    MetricName,
    Observation,
    Output,
    Quote,
)
from .requests import (
    ArgumentError,
    Bound,
    Label,
    LocalPage,
    Metric,
    Page,
    Price,
    Region,
    Request,
    Selection,
    Symbols,
)
from .requests import (
    Symbol as Symbol,  # noqa: PLC0414 - public extension annotation
)
from .settings import ServerSettings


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

    output = Output[models.QuoteDetails]
    identity = ("symbol", "currency", "regularMarketTime", "exchangeDataDelayedBy")

    symbols: Symbols

    def plan(self, settings):
        check_requests(ceil(len(symbol_names(self.symbols)) / BATCH_SIZE), settings)

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.quotes(self.symbols)

    def columns(self):
        return super().columns() or [
            field.alias for field in Quote.model_fields.values()
        ]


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
    events: HistoryEvent | list[HistoryEvent] | None = Field(
        default=None,
        description="Enable events before selecting their fields.",
    )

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
        missing = excluded.intersection(selected or ())
        if missing:
            raise ArgumentError(
                f"Add {', '.join(sorted(missing))} to events to select these fields."
            )
        if self.adjust:
            if selected and "adjclose" in selected:
                raise ArgumentError(
                    "Use close with adjust=true or adjclose with adjust=false."
                )
            excluded.add("adjclose")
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


class SearchMetrics(LocalPage):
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
            "Optional statement layout. N normal, B bank, "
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


MAX_SUGGESTIONS = 5


def metric_error(name: str, statement: Statement = "all") -> ArgumentError:
    matches = list(yq.financial_metrics(statement, query=name))
    tip = "Use an exact metric name such as TotalAssets."
    if matches and len(matches) <= MAX_SUGGESTIONS:
        tip = "Possible matches: " + ", ".join(matches)
    label = f" {name}" if name.isalnum() else ""
    return ArgumentError(f"Unknown metric{label}. {tip}")


class GetMetric(Request):
    """Inspect metric units, parents and children offline. Excludes reported values."""

    open_world = False
    output = Output[MetricDetails]
    metric: Label = Field(description="Exact metric name, alias or Yahoo ID.")

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        try:
            info = yq.metric_info(self.metric)
        except ValueError as exc:
            raise metric_error(self.metric) from exc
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
        "Check metric names and frequency. Try TotalRevenue with annual frequency."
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
            "TotalRevenue, BasicEPS or TotalAssets."
        ),
    )
    frequency: Frequency = "annual"

    def plan(self, settings):
        if not self.metrics and not self.statement:
            raise LimitError("Provide metrics or a statement.")
        if self.metrics:
            if len(self.metrics) > settings.max_metrics:
                raise LimitError("Too many metrics. Reduce the selection.")
            for metric in self.metrics:
                try:
                    select_metrics([metric], self.statement or "all")
                except ValueError as exc:
                    raise metric_error(metric, self.statement or "all") from exc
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
        rows = super().project(result, meta)
        if not self.fields or "reportedValue" in self.fields:
            blanks = sum(row.get("reportedValue") is None for row in rows)
            if blanks:
                meta.warning = (
                    f"{blanks} rows lack reportedValue. Check restatedValue separately."
                )
        return rows


def criterion(node: list, depth: int = 1) -> tuple:
    if depth > MAX_DEPTH or len(node) > MAX_CLAUSES:
        raise ValueError("Oversized criteria")
    return tuple(
        criterion(item, depth + 1) if isinstance(item, list) else item for item in node
    )


class Screen(Page, Selection):
    """Use a saved screen alone or filter and sort a custom screen.

    Use get_screen_fields for filters and select. Check verified before using
    a symbol. Percent thresholds use 15 for 15%.
    """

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
    saved: Label | None = None
    sort_by: Label = "ticker"
    filters: list[dict] | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_CLAUSES,
        description=(
            "AND of {field,op,value}, e.g. "
            '{"field":"trailing_pe","op":"lt","value":25}. '
            'Nest {"any":[...]} or {"all":[...]}. Use arrays for in or between.'
        ),
    )
    select: list[Label] | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_CLAUSES,
        description="Additional screen values with filters. Omit fields.",
    )
    descending: bool = True

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        if self.saved:
            if self.model_fields_set - {"saved", "limit", "offset", "fields"}:
                raise ArgumentError(
                    "Use saved without custom filters or sort settings."
                )
            if self.saved not in yq.predefined_screeners():
                raise ArgumentError("Choose an exact saved name from search_screeners.")
            return await client.screeners(
                [self.saved], limit=self.limit, offset=self.offset
            )
        if self.filters is not None:
            if self.model_fields_set - {
                "filters",
                "asset_type",
                "select",
                "sort_by",
                "descending",
                "limit",
                "offset",
            }:
                raise ArgumentError(
                    "Use filters with select, without flat filters, fields or criteria."
                )
            screen = yq.Screen.from_filters(self.filters, asset_type=self.asset_type)
            return await client.screen(
                screen,
                sort_by=self.sort_by,
                fields=self.select,
                descending=self.descending,
                limit=self.limit,
                offset=self.offset,
            )
        if self.select is not None:
            raise ArgumentError("Use select with filters.")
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

    def ranking_field(self):
        return {
            "dayvolume": "regularMarketVolume",
            "intradaymarketcap": "marketCap",
        }.get(self.sort_by)

    def columns(self):
        if self.filters is not None:
            return ["rank", "symbol", "values", "verified", "unverified"]
        columns = super().columns()
        key = self.ranking_field()
        if columns and key and key not in columns:
            columns.append(key)
        return columns

    def project(self, result, meta):
        rows = super().project(result, meta)
        if isinstance(result, yq.ScreenResult):
            meta.provider_total = result.total
            if result.has_more is False:
                meta.next_offset = None
            if result.unverified:
                meta.warning = (
                    "Some rows could not be verified. Check unverified fields."
                )
            return [
                {
                    "symbol": r["symbol"],
                    "rank": r["rank"],
                    "values": {
                        k: v for k, v in r.items() if k not in ("symbol", "rank")
                    },
                    "verified": r["symbol"] not in result.unverified,
                    "unverified": result.unverified.get(r["symbol"], []),
                }
                for r in rows
            ]
        key = self.ranking_field()
        thresholds = {
            "regularMarketVolume": self.volume_gt,
            "marketCap": self.market_cap_gt,
        }
        selected = []
        skipped = {}
        for row in rows:
            failed = [
                field
                for field, minimum in thresholds.items()
                if (field == key and row.get(field) is None)
                or (minimum is not None and (row.get(field) or 0) <= minimum)
            ]
            if failed:
                skipped[row["symbol"]] = failed
            else:
                selected.append(row)
        if skipped:
            meta.skipped = skipped
            meta.warning = (
                f"Skipped {len(rows) - len(selected)} unverifiable screen rows. "
                "Ranks and offsets use the original page."
            )
        return selected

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


TOOLSETS: dict[str, dict[str, type[Request]]] = {
    "core": {
        "lookup_instruments": Lookup,
        "get_quotes": Quotes,
        "get_price_history": History,
    },
    "financials": {
        "get_financial_templates": FinancialTemplates,
        "search_financial_metrics": SearchMetrics,
        "get_financial_metric": GetMetric,
        "get_financials": Financials,
    },
    "screening": {
        "screen_instruments": Screen,
        "get_screen_fields": research.ScreenFields,
        "get_screen_values": research.ScreenValues,
    },
    "research": {
        "get_company_profile": research.Profile,
        "get_key_statistics": research.Statistics,
        "get_earnings_history": research.EarningsHistory,
        "get_analyst_estimates": research.Estimates,
        "get_sec_filings": research.Filings,
        "get_news": research.News,
        "get_calendar": research.Calendar,
    },
    "ownership": {
        "get_ownership": research.Ownership,
        "get_insider_transactions": research.InsiderTransactions,
    },
    "funds": {
        "get_fund_profile": research.FundProfile,
        "get_fund_holdings": research.FundHoldings,
    },
    "derivatives": {
        "get_option_expirations": research.Expirations,
        "get_options": research.Options,
        "get_futures_chain": research.Futures,
    },
    "markets": {
        "get_market_summary": research.MarketSummary,
        "get_related_symbols": research.RelatedSymbols,
        "get_corporate_actions": research.Actions,
    },
    "discovery": {
        "search_screeners": research.Screeners,
        "get_screen_fields": research.ScreenFields,
        "get_screen_values": research.ScreenValues,
        "search_fields": research.SearchFields,
        "get_field": research.GetField,
    },
}
DEFAULT_TOOLSETS = ("core", "financials", "screening")
# Keep launchers extending the original TOOLS mapping on their existing surface.
TOOLS = {
    name: tool for group in DEFAULT_TOOLSETS for name, tool in TOOLSETS[group].items()
}
ALL_TOOLS = {name: tool for group in TOOLSETS.values() for name, tool in group.items()}


def select_tools(
    settings: ServerSettings, tools: Mapping[str, type[Request]] | None
) -> dict[str, type[Request]]:
    """Filter the active registry by name, preserving its order and replacements."""
    available = ALL_TOOLS if tools is None else tools
    groups = settings.toolsets or ()
    names = set(settings.tools or ())
    if not groups and not names:
        if tools is not None:
            return dict(tools)
        groups = ("default",)

    unknown = names.difference(available)
    if unknown:
        raise ValueError(f"Unknown MCP tools: {', '.join(sorted(unknown))}")
    for group in groups:
        if group == "all":
            names.update(available)
        elif group == "default":
            names.update(TOOLS)
        elif group in TOOLSETS:
            names.update(TOOLSETS[group])
        else:
            raise ValueError(f"Unknown MCP toolset: {group}")
    selected = {name: tool for name, tool in available.items() if name in names}
    if not selected:
        raise ValueError("No tools match the selected MCP toolsets")
    return selected
