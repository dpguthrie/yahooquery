"""Public entry point. A client owns one Yahoo session, never a symbol list."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from functools import partial
from typing import Literal, TypeVar

from curl_cffi import requests

from . import async_endpoints
from ._concurrency import AsyncFetch, AsyncScheduler
from .async_transport import AsyncTransport
from .constants import CORPORATE_EVENTS, MODULES_DICT, Interval, Period
from .data import (
    NEWS_SCHEMA,
    OPTION_SCHEMA,
    Date,
    Names,
    bounds,
    epoch,
    names,
    observation,
    symbol_names,
)
from .discovery import check_page
from .financials import SCHEMA as FINANCIAL_SCHEMA
from .financials import (
    FinancialLayout,
    Frequency,
    Statement,
    financial_metrics,
    financial_observation,
    select_metrics,
)
from .history import (
    ALL_EVENTS,
    BAR_SCHEMA,
    Events,
    HistoryResult,
    select_events,
    windows,
)
from .quotes import QUOTE_SCHEMA, Batch
from .result import Result, WideLayout, keyed_result
from .transport import (
    SessionError,
    YahooError,
    single,
)

T = TypeVar("T")
# Bound URI size and the number of symbols affected by one failed request.
BATCH_SIZE = 100


class AsyncClient:
    """Reusable client. An injected curl_cffi session remains caller-owned.

    workers limits concurrent HTTP requests. timeout applies per attempt.
    retries bounds additional attempts on transient failures. Set it to zero
    to fail immediately. Crumb refresh has a separate one-retry limit.
    """

    def __init__(
        self,
        *,
        country: str = "united states",
        timeout: float = 10,
        workers: int = 4,
        retries: int = 2,
        session: requests.AsyncSession | None = None,
    ) -> None:
        if type(workers) is not int or workers < 1:
            raise ValueError("workers must be positive")
        self._http = AsyncTransport(country, session, timeout, workers, retries)
        self._scheduler = AsyncScheduler(workers)

    async def __aenter__(self) -> AsyncClient:
        return self

    async def __aexit__(self, *args) -> None:
        await self.close()

    async def close(self) -> None:
        self._scheduler.close()
        await self._http.close()

    async def _collect(
        self,
        symbols: Names,
        fetch: AsyncFetch[str, T],
        *,
        key: str = "symbol",
        schema: dict[str, type] | None = None,
        normalize: Callable[[Names], list[str]] = symbol_names,
        wide: WideLayout | None = None,
    ) -> Result[dict[str, T]]:
        keys = normalize(symbols)

        async def request(item: str) -> T | YahooError:
            try:
                return await fetch(item)
            except SessionError:
                raise
            except YahooError as exc:
                return exc

        results = await self._scheduler.collect(keys, request)
        return keyed_result(keys, results, key, schema, wide)

    async def _batch(
        self,
        symbols: Names,
        fetch: AsyncFetch[list[str], Batch],
        *,
        schema: dict[str, type] | None = None,
    ) -> Result[dict[str, dict]]:
        keys = symbol_names(symbols)
        results: dict[str, dict | YahooError] = {}
        for i in range(0, len(keys), BATCH_SIZE):
            group = keys[i : i + BATCH_SIZE]
            try:
                found = await fetch(group)
            except SessionError:
                raise
            except YahooError as exc:
                results.update(dict.fromkeys(group, exc))
            else:
                for symbol in group:
                    if symbol in found:
                        results[symbol] = found[symbol]
        return keyed_result(keys, results, "symbol", schema)

    async def quotes(self, symbols: Names) -> Result[dict[str, dict]]:
        """Fetch current quotes, matching by Yahoo symbol regardless of order."""

        return await self._batch(
            symbols,
            partial(async_endpoints.quotes, self._http),
            schema=QUOTE_SCHEMA,
        )

    async def validate(self, symbols: Names) -> Result[dict[str, dict]]:
        """Validate symbols with a boolean result for each explicit answer."""

        return await self._batch(
            symbols,
            partial(async_endpoints.validate, self._http),
            schema={"valid": bool},
        )

    async def summary(
        self, symbols: Names, modules: Names = "price", *, formatted: bool = False
    ) -> Result[dict]:
        """Return nested modules per symbol. Pass '*' for all known modules.

        formatted=True preserves Yahoo's raw, fmt and longFmt wrappers for display.
        The default unwraps numbers and converts recognized dates to UTC.
        """
        if type(formatted) is not bool:
            raise ValueError("formatted must be a boolean")
        selected = list(MODULES_DICT) if modules == "*" else names(modules)

        return await self._collect(
            symbols,
            lambda symbol: async_endpoints.summary(
                self._http, symbol, selected, formatted
            ),
        )

    async def _module(
        self, symbols: Names, module: str, section: str | None = None
    ) -> Result[dict]:
        section = section or MODULES_DICT[module].get("filter")

        async def fetch(symbol: str):
            modules = await async_endpoints.summary(self._http, symbol, [module], False)
            value = single(modules[module])
            return value.get(section) if section else value

        return await self._collect(symbols, fetch)

    async def price(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "price")

    async def key_stats(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "defaultKeyStatistics")

    async def asset_profile(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "assetProfile")

    async def company_officers(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "assetProfile", "companyOfficers")

    async def calendar_events(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "calendarEvents")

    async def earnings(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "earnings")

    async def earning_history(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "earningsHistory")

    async def earnings_trend(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "earningsTrend", "trend")

    async def esg_scores(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "esgScores")

    async def financial_data(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "financialData")

    async def index_trend(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "indexTrend")

    async def industry_trend(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "industryTrend")

    async def major_holders(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "majorHoldersBreakdown")

    async def page_views(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "pageViews")

    async def quote_type(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "quoteType")

    async def share_purchase_activity(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "netSharePurchaseActivity")

    async def summary_detail(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "summaryDetail")

    async def summary_profile(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "summaryProfile")

    async def fund_ownership(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "fundOwnership")

    async def grading_history(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "upgradeDowngradeHistory")

    async def insider_holders(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "insiderHolders")

    async def insider_transactions(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "insiderTransactions")

    async def institution_ownership(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "institutionOwnership")

    async def recommendation_trend(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "recommendationTrend")

    async def sec_filings(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "secFilings")

    async def fund_performance(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "fundPerformance")

    async def fund_profile(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "fundProfile")

    async def fund_holding_info(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "topHoldings")

    async def fund_top_holdings(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "topHoldings", "holdings")

    async def fund_bond_holdings(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "topHoldings", "bondHoldings")

    async def fund_equity_holdings(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "topHoldings", "equityHoldings")

    async def fund_bond_ratings(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "topHoldings", "bondRatings")

    async def fund_sector_weightings(self, symbols: Names) -> Result[dict]:
        return await self._module(symbols, "topHoldings", "sectorWeightings")

    async def fund_category_holdings(self, symbols: Names) -> Result[dict]:
        result = await self.fund_holding_info(symbols)
        result.data = {
            symbol: {k: v for k, v in holdings.items() if k.endswith("Position")}
            for symbol, holdings in result.data.items()
        }
        return result

    async def history(
        self,
        symbols: Names,
        *,
        period: Period = "ytd",
        interval: Interval = "1d",
        start: Date | None = None,
        end: Date | None = None,
        prepost: bool = False,
        adjust: bool = False,
        events: Events = ALL_EVENTS,
    ) -> HistoryResult:
        """Fetch OHLCV bars with UTC timestamps and exchange-local dates.

        Bounds override period. End is exclusive and naive dates use UTC.
        Select dividends, splits or capitalGains. Pass events=None for prices only.
        Call with_trade_dates() on the result for intraday session labels.
        """
        selected = select_events(events)
        ranges = list(windows(period, interval, start, end))

        async def fetch(symbol: str) -> list[dict]:
            return await async_endpoints.history(
                self._http, symbol, ranges, interval, prepost, adjust, selected
            )

        schema = BAR_SCHEMA.copy()
        for name in ALL_EVENTS:
            if name not in selected:
                del schema[name]
        if adjust:
            del schema["adjclose"]
        result = await self._collect(symbols, fetch, schema=schema)
        return HistoryResult(result, interval)

    async def dividends(
        self, symbols: Names, *, start: Date, end: Date | None = None
    ) -> Result[dict[str, list[dict]]]:
        history = await self.history(symbols, start=start, end=end, events="dividends")
        data = {
            key: [
                {"date": r["date"], "dividends": r["dividends"]}
                for r in rows
                if r.get("dividends") is not None
            ]
            for key, rows in history.data.items()
        }
        return Result(
            data, history.errors, "symbol", {"date": date, "dividends": float}
        )

    async def options(
        self, symbols: Names, *, expiration: Date | None = None
    ) -> Result[dict[str, list[dict]]]:
        """Fetch calls and puts for one expiration date or all available dates."""
        expiry = None if expiration is None else epoch(expiration)
        return await self._collect(
            symbols,
            lambda symbol: async_endpoints.options(self._http, symbol, expiry),
            schema=OPTION_SCHEMA,
        )

    async def financials(
        self,
        symbols: Names,
        statement: Statement = "income_statement",
        *,
        frequency: Frequency | None = None,
        metrics: Names | None = None,
        trailing: bool = False,
        start: Date | None = None,
        end: Date | None = None,
        premium: bool = False,
    ) -> Result[dict[str, list[dict]]]:
        """One row per observation. Custom metric names omit the frequency prefix."""
        fields = financial_metrics(statement, frequency, metrics, trailing)

        def parse(code: str, point: dict) -> dict:
            return financial_observation(code, fields[code], point)

        period = bounds(start, end)
        codes = list(fields)
        return await self._collect(
            symbols,
            lambda symbol: async_endpoints.series(
                self._http, symbol, codes, parse, period, premium
            ),
            schema=FINANCIAL_SCHEMA,
            wide=FinancialLayout(fields),
        )

    async def _statement(
        self, symbols: Names, statement: Statement, **options
    ) -> Result[dict[str, list[dict]]]:
        if options.get("metrics") is not None:
            options["metrics"] = list(select_metrics(options["metrics"], statement))
        return await self.financials(symbols, statement, **options)

    async def income_statement(
        self,
        symbols: Names,
        *,
        frequency: Frequency | None = None,
        metrics: Names | None = None,
        trailing: bool = False,
        start: Date | None = None,
        end: Date | None = None,
        premium: bool = False,
    ) -> Result[dict[str, list[dict]]]:
        """Fetch income statement observations. Defaults to annual."""
        return await self._statement(
            symbols,
            "income_statement",
            frequency=frequency,
            metrics=metrics,
            trailing=trailing,
            start=start,
            end=end,
            premium=premium,
        )

    async def balance_sheet(
        self,
        symbols: Names,
        *,
        frequency: Frequency | None = None,
        metrics: Names | None = None,
        trailing: bool = False,
        start: Date | None = None,
        end: Date | None = None,
        premium: bool = False,
    ) -> Result[dict[str, list[dict]]]:
        """Fetch balance sheet observations. Defaults to annual."""
        return await self._statement(
            symbols,
            "balance_sheet",
            frequency=frequency,
            metrics=metrics,
            trailing=trailing,
            start=start,
            end=end,
            premium=premium,
        )

    async def cash_flow(
        self,
        symbols: Names,
        *,
        frequency: Frequency | None = None,
        metrics: Names | None = None,
        trailing: bool = False,
        start: Date | None = None,
        end: Date | None = None,
        premium: bool = False,
    ) -> Result[dict[str, list[dict]]]:
        """Fetch cash flow observations. Defaults to annual."""
        return await self._statement(
            symbols,
            "cash_flow",
            frequency=frequency,
            metrics=metrics,
            trailing=trailing,
            start=start,
            end=end,
            premium=premium,
        )

    async def valuation_measures(
        self,
        symbols: Names,
        *,
        frequency: Frequency | None = None,
        metrics: Names | None = None,
        trailing: bool = False,
        start: Date | None = None,
        end: Date | None = None,
        premium: bool = False,
    ) -> Result[dict[str, list[dict]]]:
        """Fetch valuation observations. Defaults to quarterly."""
        return await self._statement(
            symbols,
            "valuation",
            frequency=frequency,
            metrics=metrics,
            trailing=trailing,
            start=start,
            end=end,
            premium=premium,
        )

    async def corporate_events(
        self,
        symbols: Names,
        *,
        guidance_only: bool = False,
        start: Date | None = None,
        end: Date | None = None,
        premium: bool = False,
    ) -> Result[dict[str, list[dict]]]:
        types = ["sigdev_corporate_guidance"] if guidance_only else CORPORATE_EVENTS
        period = bounds(start, end)
        return await self._collect(
            symbols,
            lambda symbol: async_endpoints.series(
                self._http, symbol, types, observation, period, premium
            ),
            schema={"metric": str, "sourceDate": date},
        )

    async def screeners(
        self, screens: Names, *, limit: int = 25, offset: int = 0
    ) -> Result[dict[str, list[dict]]]:
        """Fetch up to limit matches per named screen or UUID."""
        check_page(limit, offset)
        return await self._collect(
            screens,
            lambda name: async_endpoints.screen(self._http, name, limit, offset),
            key="screen",
            normalize=names,
            schema={"rank": int, "symbol": str},
        )

    async def reports(
        self,
        *,
        report_type: Names | None = None,
        sector: Names | None = None,
        investment_rating: Names | None = None,
        start: Date | None = None,
        end: Date | None = None,
        limit: int = 25,
        offset: int = 0,
        premium: bool = False,
    ) -> Result[list[dict]]:
        """Public report listings or a subscriber query with premium=True."""
        filters = {
            "report_type": report_type,
            "sector": sector,
            "investment_rating": investment_rating,
        }
        return Result(
            await async_endpoints.visualization(
                self._http,
                "report",
                limit=limit,
                offset=offset,
                filters=filters,
                start=start,
                end=end,
                premium=premium,
            ),
            _schema={
                "id": str,
                "report_date": str,
                "report_title": str,
                "ticker": object,
            },
        )

    async def trade_ideas(
        self,
        *,
        term: Names | None = None,
        sector: Names | None = None,
        trend: Names | None = None,
        start: Date | None = None,
        end: Date | None = None,
        limit: int = 25,
        offset: int = 0,
        premium: bool = False,
    ) -> Result[list[dict]]:
        """Public active ideas or a subscriber query with premium=True."""
        filters = {"term": term, "sector": sector, "trend": trend}
        return Result(
            await async_endpoints.visualization(
                self._http,
                "trade",
                limit=limit,
                offset=offset,
                filters=filters,
                start=start,
                end=end,
                premium=premium,
            ),
            _schema={
                "id": str,
                "startdatetime": str,
                "ticker": str,
                "trade_idea_title": str,
            },
        )

    async def calendar(
        self,
        kind: Literal["earnings", "splits", "ipo"],
        *,
        start: Date,
        end: Date,
        limit: int = 100,
        offset: int = 0,
    ) -> Result[list[dict]]:
        """Market events for earnings, splits or IPOs."""
        if kind not in {"earnings", "splits", "ipo"}:
            raise ValueError("Expected earnings, splits or ipo")
        return Result(
            await async_endpoints.visualization(
                self._http,
                kind,
                limit=limit,
                offset=offset,
                filters={
                    "region": self._http.locale["region"].lower(),
                    "eventtype": ["EAD", "ERA"],
                }
                if kind == "earnings"
                else {},
                start=start,
                end=end,
                premium=False,
            ),
            _schema={"ticker": str, "startdatetime": str, "companyshortname": str},
        )

    async def search(
        self, query: str, *, quotes_count: int = 10, news_count: int = 10
    ) -> Result[dict]:
        """Use a section such as 'quotes' or 'news' for tabular output."""
        if not query.strip() or any(
            type(count) is not int or count < 0 for count in (quotes_count, news_count)
        ):
            raise ValueError("Enter a search term and non-negative counts")
        return Result(
            await async_endpoints.search(self._http, query, quotes_count, news_count),
            _sections={
                "quotes": {"symbol": str, "quoteType": str, "exchange": str},
                "news": NEWS_SCHEMA,
            },
        )

    async def news(
        self, symbols: Names, *, limit: int = 25, start: Date | None = None
    ) -> Result[dict[str, list[dict]]]:
        """Recent search articles per symbol, optionally filtered locally by time."""
        check_page(limit, 0)
        cutoff = epoch(start) if start is not None else None

        return await self._collect(
            symbols,
            lambda symbol: async_endpoints.news(self._http, symbol, limit, cutoff),
            schema=NEWS_SCHEMA,
        )

    async def currencies(self) -> Result[list[dict]]:
        return Result(
            await async_endpoints.currencies(self._http),
            _schema={"symbol": str, "shortName": str, "longName": str},
        )

    async def market_summary(self) -> Result[list[dict]]:
        return Result(
            await async_endpoints.market_summary(self._http),
            _schema={"symbol": str, "exchange": str, "regularMarketPrice": object},
        )

    async def trending(self) -> Result[list[dict]]:
        return Result(
            await async_endpoints.trending(self._http), _schema={"symbol": str}
        )

    async def exchanges(self) -> Result[list[dict]]:
        """Read Yahoo's exchange and suffix table."""
        return Result(
            await async_endpoints.exchanges(self._http), _schema={"Suffix": str}
        )

    async def recommendations(self, symbols: Names) -> Result[dict[str, dict]]:
        return await self._collect(
            symbols, partial(async_endpoints.recommendations, self._http)
        )

    async def insights(
        self, symbols: Names, *, reports_count: int = 10, premium: bool = False
    ) -> Result[dict[str, dict]]:
        if type(reports_count) is not int or reports_count < 0:
            raise ValueError("reports_count must be non-negative")
        return await self._collect(
            symbols,
            lambda symbol: async_endpoints.insights(
                self._http, symbol, reports_count, premium
            ),
        )

    async def report(self, report_id: str) -> Result:
        return Result(await async_endpoints.report(self._http, report_id))

    async def trade_idea(self, idea_id: str) -> Result:
        return Result(await async_endpoints.trade_idea(self._http, idea_id))

    async def company_360(self, symbols: Names) -> Result[dict]:
        return await self._collect(
            symbols, partial(async_endpoints.company_360, self._http)
        )

    async def technical_events(self, symbols: Names) -> Result[dict]:
        return await self._collect(
            symbols, partial(async_endpoints.technical_events, self._http)
        )

    async def portal(self, symbols: Names) -> Result[dict]:
        return await self._collect(symbols, partial(async_endpoints.portal, self._http))

    async def fair_value(self, symbols: Names) -> Result[dict]:
        return await self._collect(
            symbols, partial(async_endpoints.fair_value, self._http)
        )

    async def value_analyzer(
        self, symbols: Names, *, drilldown: bool = False
    ) -> Result[dict]:
        return await self._collect(
            symbols,
            lambda symbol: async_endpoints.value_analyzer(
                self._http, symbol, drilldown
            ),
        )
