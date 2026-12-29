# Generated from async_client.py by make sync-client. Edit the source.
"""Public entry point. A client owns one Yahoo session, never a symbol list."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from functools import partial
from typing import Literal, TypeVar

from curl_cffi import requests

from . import endpoints
from ._concurrency import Fetch, Scheduler
from ._sync_transport import Transport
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


class Client:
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
        session: requests.Session | None = None,
    ) -> None:
        if type(workers) is not int or workers < 1:
            raise ValueError("workers must be positive")
        self._http = Transport(country, session, timeout, workers, retries)
        self._scheduler = Scheduler(workers)

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def close(self) -> None:
        self._scheduler.close()
        self._http.close()

    def _collect(
        self,
        symbols: Names,
        fetch: Fetch[str, T],
        *,
        key: str = "symbol",
        schema: dict[str, type] | None = None,
        normalize: Callable[[Names], list[str]] = symbol_names,
        wide: WideLayout | None = None,
    ) -> Result[dict[str, T]]:
        keys = normalize(symbols)

        def request(item: str) -> T | YahooError:
            try:
                return fetch(item)
            except SessionError:
                raise
            except YahooError as exc:
                return exc

        results = self._scheduler.collect(keys, request)
        return keyed_result(keys, results, key, schema, wide)

    def _batch(
        self,
        symbols: Names,
        fetch: Fetch[list[str], Batch],
        *,
        schema: dict[str, type] | None = None,
    ) -> Result[dict[str, dict]]:
        keys = symbol_names(symbols)
        results: dict[str, dict | YahooError] = {}
        for i in range(0, len(keys), BATCH_SIZE):
            group = keys[i : i + BATCH_SIZE]
            try:
                found = fetch(group)
            except SessionError:
                raise
            except YahooError as exc:
                results.update(dict.fromkeys(group, exc))
            else:
                for symbol in group:
                    if symbol in found:
                        results[symbol] = found[symbol]
        return keyed_result(keys, results, "symbol", schema)

    def quotes(self, symbols: Names) -> Result[dict[str, dict]]:
        """Fetch current quotes, matching by Yahoo symbol regardless of order."""

        return self._batch(
            symbols,
            partial(endpoints.quotes, self._http),
            schema=QUOTE_SCHEMA,
        )

    def validate(self, symbols: Names) -> Result[dict[str, dict]]:
        """Validate symbols with a boolean result for each explicit answer."""

        return self._batch(
            symbols,
            partial(endpoints.validate, self._http),
            schema={"valid": bool},
        )

    def summary(
        self, symbols: Names, modules: Names = "price", *, formatted: bool = False
    ) -> Result[dict]:
        """Return nested modules per symbol. Pass '*' for all known modules.

        formatted=True preserves Yahoo's raw, fmt and longFmt wrappers for display.
        The default unwraps numbers and converts recognized dates to UTC.
        """
        if type(formatted) is not bool:
            raise ValueError("formatted must be a boolean")
        selected = list(MODULES_DICT) if modules == "*" else names(modules)

        return self._collect(
            symbols,
            lambda symbol: endpoints.summary(self._http, symbol, selected, formatted),
        )

    def _module(
        self, symbols: Names, module: str, section: str | None = None
    ) -> Result[dict]:
        section = section or MODULES_DICT[module].get("filter")

        def fetch(symbol: str):
            modules = endpoints.summary(self._http, symbol, [module], False)
            value = single(modules[module])
            return value.get(section) if section else value

        return self._collect(symbols, fetch)

    def price(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "price")

    def key_stats(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "defaultKeyStatistics")

    def asset_profile(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "assetProfile")

    def company_officers(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "assetProfile", "companyOfficers")

    def calendar_events(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "calendarEvents")

    def earnings(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "earnings")

    def earning_history(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "earningsHistory")

    def earnings_trend(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "earningsTrend", "trend")

    def esg_scores(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "esgScores")

    def financial_data(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "financialData")

    def index_trend(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "indexTrend")

    def industry_trend(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "industryTrend")

    def major_holders(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "majorHoldersBreakdown")

    def page_views(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "pageViews")

    def quote_type(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "quoteType")

    def share_purchase_activity(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "netSharePurchaseActivity")

    def summary_detail(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "summaryDetail")

    def summary_profile(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "summaryProfile")

    def fund_ownership(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "fundOwnership")

    def grading_history(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "upgradeDowngradeHistory")

    def insider_holders(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "insiderHolders")

    def insider_transactions(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "insiderTransactions")

    def institution_ownership(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "institutionOwnership")

    def recommendation_trend(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "recommendationTrend")

    def sec_filings(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "secFilings")

    def fund_performance(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "fundPerformance")

    def fund_profile(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "fundProfile")

    def fund_holding_info(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "topHoldings")

    def fund_top_holdings(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "topHoldings", "holdings")

    def fund_bond_holdings(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "topHoldings", "bondHoldings")

    def fund_equity_holdings(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "topHoldings", "equityHoldings")

    def fund_bond_ratings(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "topHoldings", "bondRatings")

    def fund_sector_weightings(self, symbols: Names) -> Result[dict]:
        return self._module(symbols, "topHoldings", "sectorWeightings")

    def fund_category_holdings(self, symbols: Names) -> Result[dict]:
        result = self.fund_holding_info(symbols)
        result.data = {
            symbol: {k: v for k, v in holdings.items() if k.endswith("Position")}
            for symbol, holdings in result.data.items()
        }
        return result

    def history(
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

        def fetch(symbol: str) -> list[dict]:
            return endpoints.history(
                self._http, symbol, ranges, interval, prepost, adjust, selected
            )

        schema = BAR_SCHEMA.copy()
        for name in ALL_EVENTS:
            if name not in selected:
                del schema[name]
        if adjust:
            del schema["adjclose"]
        result = self._collect(symbols, fetch, schema=schema)
        return HistoryResult(result, interval)

    def dividends(
        self, symbols: Names, *, start: Date, end: Date | None = None
    ) -> Result[dict[str, list[dict]]]:
        history = self.history(symbols, start=start, end=end, events="dividends")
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

    def options(
        self, symbols: Names, *, expiration: Date | None = None
    ) -> Result[dict[str, list[dict]]]:
        """Fetch calls and puts for one expiration date or all available dates."""
        expiry = None if expiration is None else epoch(expiration)
        return self._collect(
            symbols,
            lambda symbol: endpoints.options(self._http, symbol, expiry),
            schema=OPTION_SCHEMA,
        )

    def financials(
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
        return self._collect(
            symbols,
            lambda symbol: endpoints.series(
                self._http, symbol, codes, parse, period, premium
            ),
            schema=FINANCIAL_SCHEMA,
            wide=FinancialLayout(fields),
        )

    def _statement(
        self, symbols: Names, statement: Statement, **options
    ) -> Result[dict[str, list[dict]]]:
        if options.get("metrics") is not None:
            options["metrics"] = list(select_metrics(options["metrics"], statement))
        return self.financials(symbols, statement, **options)

    def income_statement(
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
        return self._statement(
            symbols,
            "income_statement",
            frequency=frequency,
            metrics=metrics,
            trailing=trailing,
            start=start,
            end=end,
            premium=premium,
        )

    def balance_sheet(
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
        return self._statement(
            symbols,
            "balance_sheet",
            frequency=frequency,
            metrics=metrics,
            trailing=trailing,
            start=start,
            end=end,
            premium=premium,
        )

    def cash_flow(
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
        return self._statement(
            symbols,
            "cash_flow",
            frequency=frequency,
            metrics=metrics,
            trailing=trailing,
            start=start,
            end=end,
            premium=premium,
        )

    def valuation_measures(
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
        return self._statement(
            symbols,
            "valuation",
            frequency=frequency,
            metrics=metrics,
            trailing=trailing,
            start=start,
            end=end,
            premium=premium,
        )

    def corporate_events(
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
        return self._collect(
            symbols,
            lambda symbol: endpoints.series(
                self._http, symbol, types, observation, period, premium
            ),
            schema={"metric": str, "sourceDate": date},
        )

    def screeners(
        self, screens: Names, *, limit: int = 25, offset: int = 0
    ) -> Result[dict[str, list[dict]]]:
        """Fetch up to limit matches per named screen or UUID."""
        check_page(limit, offset)
        return self._collect(
            screens,
            lambda name: endpoints.screen(self._http, name, limit, offset),
            key="screen",
            normalize=names,
            schema={"rank": int, "symbol": str},
        )

    def reports(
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
            endpoints.visualization(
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

    def trade_ideas(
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
            endpoints.visualization(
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

    def calendar(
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
            endpoints.visualization(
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

    def search(
        self, query: str, *, quotes_count: int = 10, news_count: int = 10
    ) -> Result[dict]:
        """Use a section such as 'quotes' or 'news' for tabular output."""
        if not query.strip() or any(
            type(count) is not int or count < 0 for count in (quotes_count, news_count)
        ):
            raise ValueError("Enter a search term and non-negative counts")
        return Result(
            endpoints.search(self._http, query, quotes_count, news_count),
            _sections={
                "quotes": {"symbol": str, "quoteType": str, "exchange": str},
                "news": NEWS_SCHEMA,
            },
        )

    def news(
        self, symbols: Names, *, limit: int = 25, start: Date | None = None
    ) -> Result[dict[str, list[dict]]]:
        """Recent search articles per symbol, optionally filtered locally by time."""
        check_page(limit, 0)
        cutoff = epoch(start) if start is not None else None

        return self._collect(
            symbols,
            lambda symbol: endpoints.news(self._http, symbol, limit, cutoff),
            schema=NEWS_SCHEMA,
        )

    def currencies(self) -> Result[list[dict]]:
        return Result(
            endpoints.currencies(self._http),
            _schema={"symbol": str, "shortName": str, "longName": str},
        )

    def market_summary(self) -> Result[list[dict]]:
        return Result(
            endpoints.market_summary(self._http),
            _schema={"symbol": str, "exchange": str, "regularMarketPrice": object},
        )

    def trending(self) -> Result[list[dict]]:
        return Result(endpoints.trending(self._http), _schema={"symbol": str})

    def exchanges(self) -> Result[list[dict]]:
        """Read Yahoo's exchange and suffix table."""
        return Result(endpoints.exchanges(self._http), _schema={"Suffix": str})

    def recommendations(self, symbols: Names) -> Result[dict[str, dict]]:
        return self._collect(symbols, partial(endpoints.recommendations, self._http))

    def insights(
        self, symbols: Names, *, reports_count: int = 10, premium: bool = False
    ) -> Result[dict[str, dict]]:
        if type(reports_count) is not int or reports_count < 0:
            raise ValueError("reports_count must be non-negative")
        return self._collect(
            symbols,
            lambda symbol: endpoints.insights(
                self._http, symbol, reports_count, premium
            ),
        )

    def report(self, report_id: str) -> Result:
        return Result(endpoints.report(self._http, report_id))

    def trade_idea(self, idea_id: str) -> Result:
        return Result(endpoints.trade_idea(self._http, idea_id))

    def company_360(self, symbols: Names) -> Result[dict]:
        return self._collect(symbols, partial(endpoints.company_360, self._http))

    def technical_events(self, symbols: Names) -> Result[dict]:
        return self._collect(symbols, partial(endpoints.technical_events, self._http))

    def portal(self, symbols: Names) -> Result[dict]:
        return self._collect(symbols, partial(endpoints.portal, self._http))

    def fair_value(self, symbols: Names) -> Result[dict]:
        return self._collect(symbols, partial(endpoints.fair_value, self._http))

    def value_analyzer(
        self, symbols: Names, *, drilldown: bool = False
    ) -> Result[dict]:
        return self._collect(
            symbols,
            lambda symbol: endpoints.value_analyzer(self._http, symbol, drilldown),
        )
