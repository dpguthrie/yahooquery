"""Optional public market and research tools."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

import yahooquery as yq
from yahooquery.async_client import Basis
from yahooquery.constants import Period
from yahooquery.data import symbol_names, unwrap
from yahooquery.discovery import PAGE_SIZE, Market, ScreenType
from yahooquery.history import ALL_EVENTS, HistoryEvent

from . import models
from .budget import history_budget
from .models import (
    AnalystEstimates,
    Article,
    CompanyProfile,
    Earnings,
    Filing,
    KeyStatistics,
    Output,
)
from .requests import (
    ArgumentError,
    Bound,
    Label,
    LocalPage,
    Page,
    Region,
    Request,
    Selection,
    SymbolQuery,
    Symbols,
)

Day = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]


class Profile(SymbolQuery):
    """Company sector, industry, headquarters, employees and business summary."""

    output = Output[CompanyProfile]

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.asset_profile(self.symbols)


class Statistics(SymbolQuery):
    """Beta, valuation ratios, share counts, ownership fractions and fund category."""

    output = Output[KeyStatistics]

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.key_stats(self.symbols)


class EarningsHistory(SymbolQuery):
    """EPS vs estimates. Quarter end, not announcement date. Surprise is a fraction."""

    output = Output[Earnings]
    identity = ("symbol", "quarter", "currency")
    basis: Basis | None = None

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.earning_history(self.symbols, basis=self.basis)


class Estimates(SymbolQuery):
    """Analyst EPS and revenue forecasts by period. Check currencies and endDate."""

    output = Output[AnalystEstimates]
    identity = ("symbol", "period", "endDate")
    basis: Basis | None = None

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.earnings_trend(self.symbols, basis=self.basis)


class Filings(SymbolQuery):
    """Recent SEC filing dates, form types, titles and links. No document text."""

    output = Output[Filing]
    identity = ("symbol", "date", "type")

    def project(self, result, meta):
        rows = super().project(result, meta)
        for row in rows:
            row["documentUrl"] = next(
                (
                    item.get("url")
                    for item in row.get("exhibits") or []
                    if isinstance(item, dict)
                    and item.get("type") == row["type"]
                    and item.get("url")
                ),
                None,
            )
        return rows

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.sec_filings(self.symbols)


class News(SymbolQuery):
    """Related headlines and links. A match may focus on another company."""

    output = Output[Article]
    identity = ("symbol", "providerPublishTime")
    limit: int = Field(default=5, ge=1, le=PAGE_SIZE)

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.news(self.symbols, limit=self.limit)


class Calendar(Page):
    """UTC events from start through exclusive end. Dates may be estimates."""

    output = Output[
        models.EarningsEvent
        | models.SplitEvent
        | models.IpoEvent
        | models.EconomicEvent
    ]
    kind: Literal["earnings", "splits", "ipo", "economic"]
    start: Day
    end: Day
    symbols: Symbols | None = None
    country_code: Annotated[str, StringConstraints(pattern="^[A-Za-z]{2}$")] | None = (
        None
    )
    invalid_input = "Use valid ISO dates in increasing order."

    def plan(self, settings):
        if self.symbols and self.kind != "earnings":
            raise ArgumentError("Only earnings accepts symbols.")
        if self.country_code and self.kind != "economic":
            raise ArgumentError("Only economic accepts country_code.")
        if date.fromisoformat(self.start) >= date.fromisoformat(self.end):
            raise ArgumentError(self.invalid_input)

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.calendar(
            self.kind,
            start=self.start,
            end=self.end,
            symbols=self.symbols,
            country_code=self.country_code,
            limit=self.limit,
            offset=self.offset,
        )


class Ownership(SymbolQuery):
    """Reported institutional or fund positions by holder, not trades."""

    output = Output[models.Owner]
    identity = ("symbol", "organization", "reportDate")
    kind: Literal["institutions", "funds"] = "institutions"

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        if self.kind == "funds":
            return await client.fund_ownership(self.symbols)
        return await client.institution_ownership(self.symbols)


class InsiderTransactions(SymbolQuery):
    """Reported insider transactions. Inspect the text before classifying a trade."""

    output = Output[models.Transaction]
    identity = ("symbol", "filerName", "startDate")

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.insider_transactions(self.symbols)


class FundProfile(SymbolQuery):
    """Fund family, category, legal type, expense ratio and turnover."""

    output = Output[models.Fund]

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.fund_profile(self.symbols)


class FundHoldings(SymbolQuery):
    """Top holdings only. symbol is the fund, sourceSymbol the constituent."""

    output = Output[models.Holding]
    identity = ("symbol", "sourceSymbol", "holdingName")

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.fund_top_holdings(self.symbols)


class Expirations(SymbolQuery):
    """Find available expiration dates before using get_options."""

    output = Output[models.Expiry]
    identity = ("symbol", "expiration")

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.option_expirations(self.symbols)


class Options(SymbolQuery):
    """Calls and puts for one date from get_option_expirations."""

    output = Output[models.Contract]
    identity = (
        "symbol",
        "expiration",
        "contractSymbol",
        "optionType",
        "strike",
        "currency",
    )
    expiration: Day
    invalid_input = "Choose an ISO date from get_option_expirations."

    def plan(self, settings):
        super().plan(settings)
        date.fromisoformat(self.expiration)

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.options(self.symbols, expiration=self.expiration)


class Futures(SymbolQuery):
    """List futures contract symbols. Use quotes separately for prices."""

    output = Output[models.Future]
    identity = ("symbol", "contractSymbol")

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.futures_chain(self.symbols)


class MarketSummary(Selection):
    """Market snapshot for a region or asset group. Changes are in percent."""

    output = Output[models.MarketPrice]
    identity = ("symbol", "currency", "regularMarketTime")
    market: Market | None = None

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.market_summary(market=self.market)

    def project(self, result, meta):
        return unwrap(super().project(result, meta))


class RelatedSymbols(SymbolQuery):
    """Related tickers and Yahoo similarity scores, not analyst ratings."""

    output = Output[models.Related]
    identity = ("symbol", "relatedSymbol")

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.recommendations(self.symbols)

    def project(self, result, meta):
        return [
            {
                "symbol": row["symbol"],
                "relatedSymbol": related["symbol"],
                "score": related.get("score"),
            }
            for row in super().project(result, meta)
            for related in row["recommendedSymbols"]
        ]


class Actions(SymbolQuery):
    """Dividends, splits and capital gains at source times without price rows."""

    output = Output[models.Action]
    identity = ("symbol", "event", "timestamp", "currency")
    period: Period = "1y"
    start: Bound | None = None
    end: Bound | None = None
    events: HistoryEvent | Annotated[list[HistoryEvent], Field(min_length=1)] = Field(
        default_factory=lambda: list(ALL_EVENTS)
    )
    invalid_input = "Check dates and events. End is exclusive."

    def plan(self, settings):
        if (
            self.start is not None or self.end is not None
        ) and "period" in self.model_fields_set:
            raise ArgumentError("Omit period when supplying start or end.")
        history_budget(
            len(symbol_names(self.symbols)),
            self.period,
            "1d",
            self.start,
            self.end,
            settings,
        )

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        series = await client.history(
            self.symbols,
            period=self.period,
            start=self.start,
            end=self.end,
            events=self.events,
        )
        actions = series.actions()
        for key, rows in actions.data.items():
            windows = series.metadata.get(key, [])
            actions.data[key] = [
                dict(row, currency=windows[0].get("currency") if windows else None)
                for row in rows
            ]
        return actions


class Screeners(LocalPage):
    """Search saved screen names and titles offline for screen_instruments."""

    output = Output[models.SavedScreen]
    query: Label | None = None

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        term = (self.query or "").casefold()
        return yq.Result(
            [
                {"name": name, "title": title}
                for name, title in yq.predefined_screeners().items()
                if term in name.casefold() or term in title.casefold()
            ]
        )


class ScreenFields(LocalPage):
    """Find screen_instruments filters, units, operators and examples offline.

    Try query="revenue growth". Percent fields use 15 for 15%. Empty operators
    mean display only. Use legacy=true for positional criteria.
    """

    output = Output[models.Predicate]
    asset_type: ScreenType = "equity"
    query: Label | None = None
    category: Label | None = None
    include_unavailable: bool = False
    legacy: bool = False

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        if self.legacy:
            if self.category or self.query or self.include_unavailable:
                raise ArgumentError("Use legacy alone with asset_type and paging.")
            return yq.Result(
                [
                    dict(field=n, **s._asdict())
                    for n, s in yq.screener_schema(self.asset_type).items()
                ]
            )
        return yq.Result(
            yq.screen_fields(
                self.asset_type,
                query=self.query or "",
                category=self.category,
                include_unavailable=self.include_unavailable,
            )
        )


class ScreenValues(LocalPage):
    """Find known choices offline. Scope industry by sector or exchange by region.

    Examples only. Copy value, not the display label, into a filter.
    """

    output = Output[models.ScreenValue]
    field: Label
    asset_type: ScreenType = "equity"
    sector: Label | None = None
    region: Region | None = None
    query: Label | None = None

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        choices = yq.screen_values(
            self.field,
            asset_type=self.asset_type,
            sector=self.sector,
            region=self.region,
        )
        term = (self.query or "").casefold()
        return yq.Result(
            [
                dict(value=k, label=v)
                for k, v in choices.items()
                if term in (k + " " + v).casefold()
            ]
        )


class FieldLookup(LocalPage):
    open_world = False
    output = Output[models.FieldInfo]

    def discover(self, registry: dict[str, type[Request]]) -> yq.Result:
        rows = []
        for name, tool in registry.items():
            if not issubclass(tool, Selection) or (self.tool and self.tool != name):
                continue
            for key, field in tool.properties().items():
                desc = field.get("description") or field.get("title", key)
                if self.matches(key, desc):
                    rows.append(
                        dict(
                            tool=name,
                            field=key,
                            description=desc,
                            identity=key in tool.identity,
                            nullable=any(
                                x.get("type") == "null" for x in field.get("anyOf", ())
                            ),
                        )
                    )
        return yq.Result(rows)

    tool: Label | None = None

    def matches(self, key: str, description: str) -> bool:
        raise NotImplementedError


class SearchFields(FieldLookup):
    """Search selectable columns on enabled tools offline. Omit query to list."""

    query: Label | None = None

    def matches(self, key, description):
        return (
            not self.query
            or self.query.casefold() in (key + " " + description).casefold()
        )


class GetField(FieldLookup):
    """Inspect an exact selectable field on an enabled tool offline."""

    tool: Label
    field: Label

    def matches(self, key, description):
        return key == self.field
