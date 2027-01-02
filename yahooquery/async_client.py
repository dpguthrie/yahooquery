"""Public entry point. A client owns one Yahoo session, never a symbol list."""

from __future__ import annotations

import re
from asyncio import CancelledError
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import aclosing
from copy import deepcopy
from datetime import date, datetime
from functools import partial
from typing import Literal, TypeVar, get_args, overload

from curl_cffi import requests

from . import async_endpoints
from ._cache import Cache, MemoryCache, async_wait_for_read
from ._concurrency import AsyncFetch, AsyncScheduler
from ._settings import Settings, env_default, parse_timeout, resolve, session_options
from .async_transport import AsyncTransport
from .constants import (
    CORPORATE_EVENTS,
    COUNTRIES,
    MODULES_DICT,
    VIZ_CONFIG,
    Interval,
    Period,
)
from .data import (
    NEWS_SCHEMA,
    OPTION_SCHEMA,
    Date,
    Names,
    bounds,
    epoch,
    isin_names,
    names,
    observation,
    symbol_names,
)
from .discovery import (
    LookupType,
    Market,
    ScreenType,
    SortField,
    check_page,
    profile_keys,
    screen_query,
)
from .events import AsyncEventHooks
from .fields import TemplateInfo
from .financials import (
    FinancialResult,
    Frequency,
    Statement,
    financial_metrics,
    financial_observation,
    select_metrics,
)
from .history import (
    ALL_EVENTS,
    BAR_SCHEMA,
    Chart,
    Events,
    HistoryResult,
    chart_limits,
    select_events,
    windows,
)
from .quotes import QUOTE_SCHEMA, Batch
from .result import Result, keyed_result
from .screening import Column, Expression, Screen, ScreenError, ScreenResult
from .transport import (
    ResponseError,
    SessionError,
    YahooError,
    single,
)

K = TypeVar("K")
T = TypeVar("T")
_CANCELLED = object()
# Bound URI size and the number of symbols affected by one failed request.
BATCH_SIZE = 100


Basis = Literal["gaap", "non_gaap"]


def _basis(module: str, basis: Basis | None) -> str:
    if basis is None:
        return module
    if basis not in get_args(Basis):
        raise ValueError("Expected gaap or non_gaap")
    return module + ("Gaap" if basis == "gaap" else "NonGaap")


class AsyncClient:
    """Reusable client. An injected curl_cffi session remains caller-owned.

    Explicit options override YAHOOQUERY_* variables unless trust_env is false.
    workers caps simultaneous requests. max_requests_per_second spaces starts.
    timeout applies per attempt. event_hooks observe sanitized HTTP metadata.
    retries bounds additional attempts on transient failures. Set it to zero
    to fail immediately. Crumb refresh has a separate one-retry limit.
    """

    def __init__(  # noqa: PLR0913
        self,
        *,
        country: str = env_default("country", "united states", str),
        timeout: float | tuple[float, float] = env_default(
            "timeout", 10, parse_timeout
        ),
        workers: int = env_default("workers", 4, int),
        retries: int = env_default("retries", 2, int),
        max_retry_wait: float = env_default("max_retry_wait", 30, float),
        max_requests_per_second: float | None = env_default(
            "max_requests_per_second", None, float
        ),
        proxy: str | None = env_default("proxy", None, str),
        headers: Mapping[str, str] | None = None,
        trust_env: bool = True,
        event_hooks: AsyncEventHooks | None = None,
        cache: MemoryCache | None = None,
        session: requests.AsyncSession | None = None,
    ) -> None:
        if not isinstance(trust_env, bool):
            raise ValueError("trust_env must be a boolean")
        settings = Settings(
            country=resolve(country, trust_env),
            timeout=resolve(timeout, trust_env),
            workers=resolve(workers, trust_env),
            retries=resolve(retries, trust_env),
            max_retry_wait=resolve(max_retry_wait, trust_env),
            max_requests_per_second=resolve(max_requests_per_second, trust_env),
        )
        options = session_options(session is not None, trust_env, proxy, headers)
        self._cache = Cache(cache) if cache is not None else None
        self._http = AsyncTransport(settings, session, options, event_hooks)
        self._scheduler = AsyncScheduler(settings.workers)

    async def __aenter__(self) -> AsyncClient:
        return self

    async def __aexit__(self, *args) -> None:
        await self.close()

    async def close(self) -> None:
        if self._cache is not None:
            self._cache.close()
        self._scheduler.close()
        await self._http.close()

    async def _cached(
        self,
        key: tuple,
        fetch: AsyncFetch[K, T],
        item: K,
        *,
        complete: Callable[[T], bool] = bool,
    ) -> T:
        cache = self._cache
        if cache is None:
            return await fetch(item)
        while True:
            future, owner = cache.reserve(key)
            if owner:
                break
            snapshot = await async_wait_for_read(future)
            if snapshot is not _CANCELLED:
                return deepcopy(snapshot)
        store = False
        try:
            value = await fetch(item)
            snapshot = deepcopy(value)
            store = complete(value)
            future.set_result(snapshot)
            return value
        except CancelledError:
            # Other callers can take ownership after the original caller leaves.
            future.set_result(_CANCELLED)
            raise
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            cache.finish(key, store)

    async def _collect(
        self,
        symbols: Names,
        fetch: AsyncFetch[str, T],
        *,
        key: str = "symbol",
        schema: dict[str, type] | None = None,
        normalize: Callable[[Names], list[str]] = symbol_names,
        cache_key: tuple | None = None,
        complete: Callable[[T], bool] = bool,
    ) -> Result[dict[str, T]]:
        keys = normalize(symbols)

        async def request(item: str) -> T | YahooError:
            try:
                if cache_key is not None and self._cache is not None:
                    return await self._cached(
                        (*cache_key, item), fetch, item, complete=complete
                    )
                return await fetch(item)
            except SessionError:
                raise
            except YahooError as exc:
                return exc

        results = await self._scheduler.collect(keys, request)
        return keyed_result(keys, results, key, schema)

    async def _batch(
        self,
        symbols: Names,
        fetch: AsyncFetch[list[str], Batch],
        operation: str,
        *,
        schema: dict[str, type] | None = None,
    ) -> Result[dict[str, dict]]:
        keys = symbol_names(symbols)
        starts = list(range(0, len(keys), BATCH_SIZE))

        async def request(start: int) -> Batch | YahooError:
            try:
                group = keys[start : start + BATCH_SIZE]
                return await self._cached(
                    (operation, tuple(group)),
                    fetch,
                    group,
                    complete=lambda batch: all(
                        isinstance(batch.get(k), dict) for k in group
                    ),
                )
            except SessionError:
                raise
            except YahooError as exc:
                return exc

        groups = await self._scheduler.collect(starts, request)
        results: dict[str, dict | YahooError] = {}
        for start, found in groups.items():
            for symbol in keys[start : start + BATCH_SIZE]:
                if isinstance(found, YahooError):
                    results[symbol] = found
                elif symbol in found:
                    results[symbol] = found[symbol]
        return keyed_result(keys, results, "symbol", schema)

    async def quotes(self, symbols: Names) -> Result[dict[str, dict]]:
        """Fetch current quotes, matching by Yahoo symbol regardless of order."""

        return await self._batch(
            symbols,
            partial(async_endpoints.quotes, self._http),
            "quotes",
            schema=QUOTE_SCHEMA,
        )

    async def validate(self, symbols: Names) -> Result[dict[str, dict]]:
        """Validate symbols with a boolean result for each explicit answer."""

        return await self._batch(
            symbols,
            partial(async_endpoints.validate, self._http),
            "validate",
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
            cache_key=("summary", tuple(selected), formatted),
            complete=lambda row: all(k in row for k in selected),
        )

    async def _module(
        self,
        symbols: Names,
        module: str,
        section: str | None = None,
        *,
        require_section: bool = False,
    ) -> Result[dict]:
        section = section or MODULES_DICT[module].get("filter")

        async def fetch(symbol: str):
            modules = await async_endpoints.summary(self._http, symbol, [module], False)
            value = single(modules[module])
            if require_section and not isinstance(value.get(section), list):
                raise ResponseError(f"Missing {module}.{section}")
            return value.get(section) if section else value

        return await self._collect(
            symbols, fetch, cache_key=("module", module, section, require_section)
        )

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

    async def earning_history(
        self, symbols: Names, *, basis: Basis | None = None
    ) -> Result[dict]:
        return await self._module(
            symbols,
            _basis("earningsHistory", basis),
            "history",
            require_section=basis is not None,
        )

    async def earnings_trend(
        self, symbols: Names, *, basis: Basis | None = None
    ) -> Result[dict]:
        return await self._module(
            symbols,
            _basis("earningsTrend", basis),
            "trend",
            require_section=basis is not None,
        )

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

        Bounds override period. End is exclusive. Date-only bounds use exchange
        dates for daily and longer bars. Intraday dates and naive times use UTC.
        Select dividends, splits or capitalGains. Pass events=None for prices only.
        Call with_trade_dates() on the result for intraday session labels.
        """
        async with aclosing(
            self.iter_history(
                symbols,
                batch_size=None,
                period=period,
                interval=interval,
                start=start,
                end=end,
                prepost=prepost,
                adjust=adjust,
                events=events,
            )
        ) as batches:
            return await anext(batches)

    async def iter_history(  # noqa: PLR0913
        self,
        symbols: Names,
        *,
        batch_size: int | None = 50,
        period: Period = "ytd",
        interval: Interval = "1d",
        start: Date | None = None,
        end: Date | None = None,
        prepost: bool = False,
        adjust: bool = False,
        events: Events = ALL_EVENTS,
    ) -> AsyncGenerator[HistoryResult, None]:
        """Yield ordered history batches. Fetch the next only on demand."""
        if batch_size is not None and (type(batch_size) is not int or batch_size < 1):
            raise ValueError("batch_size must be a positive integer or None")
        keys = symbol_names(symbols)
        size = batch_size or len(keys)
        selected = select_events(events)
        ranges = list(windows(period, interval, start, end))
        limits = chart_limits(ranges, interval, start, end)

        async def fetch(symbol: str) -> Chart:
            return await async_endpoints.history(
                self._http, symbol, ranges, interval, prepost, adjust, selected, limits
            )

        schema = BAR_SCHEMA.copy()
        for name in ALL_EVENTS:
            if name not in selected:
                del schema[name]
        if adjust:
            del schema["adjclose"]
        cache_key = (
            "history",
            period if start is None and end is None else None,
            interval,
            (limits[0], None) if limits and end is None else limits,
            prepost,
            adjust,
            selected,
        )
        for i in range(0, len(keys), size):
            result = await self._collect(
                keys[i : i + size],
                fetch,
                cache_key=cache_key,
                complete=lambda chart: bool(chart.bars),
            )
            yield HistoryResult._from_charts(result, interval, schema)
            del result

    async def dividends(
        self, symbols: Names, *, start: Date, end: Date | None = None
    ) -> Result[dict[str, list[dict]]]:
        history = await self.history(symbols, start=start, end=end, events="dividends")
        data = {
            key: [
                {"date": r["barDate"], "dividends": r["amount"]}
                for r in sorted(rows, key=lambda event: event["barDate"] or date.max)
                if r["barDate"] is not None
            ]
            for key, rows in history.actions().data.items()
        }
        return Result(
            data,
            history.errors,
            "symbol",
            {"date": date, "dividends": float},
            _keys=history._keys,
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

    async def option_expirations(self, symbols: Names) -> Result[dict[str, list[dict]]]:
        return await self._collect(
            symbols,
            partial(async_endpoints.expirations, self._http),
            schema={"expiration": datetime},
        )

    async def futures_chain(self, symbols: Names) -> Result[dict[str, list[dict]]]:
        return await self._collect(
            symbols,
            partial(async_endpoints.futures, self._http),
            schema={"contractSymbol": str, "expireDate": int},
        )

    async def shares_outstanding(
        self, symbols: Names, *, start: Date, end: Date | None = None
    ) -> Result[dict[str, list[dict]]]:
        period = bounds(start, end)
        return await self._collect(
            symbols,
            lambda symbol: async_endpoints.shares(self._http, symbol, period),
            schema={"observation": int, "timestamp": datetime, "shares_out": int},
        )

    async def financial_templates(
        self, symbols: Names
    ) -> Result[dict[str, TemplateInfo]]:
        """Get Yahoo's display layout per symbol. Other metrics may be available."""
        return await self._collect(
            symbols,
            partial(async_endpoints.financial_template, self._http),
            schema={"template": str, "description": str},
            cache_key=("templates",),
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
    ) -> FinancialResult:
        """One row per observation. Custom metric names omit the frequency prefix."""
        fields, unsupported = financial_metrics(statement, frequency, metrics, trailing)

        def parse(code: str, point: dict) -> dict:
            return financial_observation(code, fields[code], point)

        period = bounds(start, end)
        codes = list(fields)
        keys = symbol_names(symbols)
        # Schedule across symbols or across metric batches, never both.
        scheduler = (
            self._scheduler
            if len(keys) == 1 and len(codes) > async_endpoints.METRIC_BATCH
            else None
        )
        result = await self._collect(
            keys,
            lambda symbol: async_endpoints.series(
                self._http, symbol, codes, parse, period, premium, scheduler
            ),
            cache_key=None
            if premium or self._cache is None
            else (
                "financials",
                # Pool workers must never wait for reads queued on their own pool.
                scheduler is not None,
                tuple(fields.items()),
                period[0],
                period[1] if end is not None else None,
            ),
        )
        return FinancialResult(result, fields, unsupported)

    async def _statement(
        self, symbols: Names, statement: Statement, **options
    ) -> FinancialResult:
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
    ) -> FinancialResult:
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
    ) -> FinancialResult:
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
    ) -> FinancialResult:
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
    ) -> FinancialResult:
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

    @overload
    async def screen(
        self,
        criteria: Expression | Screen,
        *conditions: Expression,
        asset_type: ScreenType | None = None,
        sort_by: str | Column = "ticker",
        fields: Sequence[Column | str] | None = None,
        descending: bool = True,
        limit: int = 25,
        offset: int = 0,
    ) -> ScreenResult: ...

    @overload
    async def screen(
        self,
        criteria: tuple,
        *,
        asset_type: ScreenType | None = None,
        sort_by: str = "ticker",
        descending: bool = True,
        limit: int = 25,
        offset: int = 0,
    ) -> Result[list[dict]]: ...

    async def screen(
        self,
        criteria: tuple | Expression | Screen,
        *conditions: Expression,
        asset_type: ScreenType | None = None,
        sort_by: str | Column = "ticker",
        fields: Sequence[Column | str] | None = None,
        descending: bool = True,
        limit: int = 25,
        offset: int = 0,
    ) -> Result[list[dict]] | ScreenResult:
        """Run typed filters or legacy tuple criteria."""
        check_page(limit, offset)
        if type(descending) is not bool:
            raise ScreenError("descending must be a boolean.")
        if isinstance(criteria, Expression):
            criteria = Screen(criteria, *conditions)
        elif conditions:
            raise ScreenError("Pass extra conditions only after an expression.")
        if isinstance(criteria, Screen):
            if asset_type is not None and asset_type != criteria.asset_type:
                raise ScreenError("Asset type conflicts with screen fields.")
            plan = criteria._plan(sort_by, fields, descending)
            rows, total = await async_endpoints.custom_screen(
                self._http, plan.payload, limit, offset, record_mode=True
            )
            return plan.result(rows, total, offset)
        if asset_type is None:
            asset_type = "equity"
        if (
            asset_type not in get_args(ScreenType)
            or not isinstance(sort_by, str)
            or sort_by not in get_args(SortField)
            or (
                asset_type != "equity" and sort_by in {"dayvolume", "intradaymarketcap"}
            )
            or fields is not None
        ):
            raise ValueError("Invalid screen settings")
        config = dict(
            quoteType=asset_type.upper(),
            sortField=sort_by,
            sortType="DESC" if descending else "ASC",
            userId="",
            userIdType="guid",
            query=screen_query(criteria, asset_type),
        )
        rows, _ = await async_endpoints.custom_screen(self._http, config, limit, offset)
        return Result(
            rows,
            _schema={"rank": int, "symbol": str, "quoteType": str},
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
        kind: Literal["earnings", "splits", "ipo", "economic"],
        *,
        start: Date,
        end: Date,
        symbols: Names | None = None,
        country_code: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> Result[list[dict]]:
        """Company events or global economic releases within whole UTC days."""
        if kind not in {"earnings", "splits", "ipo", "economic"}:
            raise ValueError("Expected earnings, splits, ipo or economic")
        filters: dict[str, Names | None] = {}
        if symbols is not None and kind != "earnings":
            raise ValueError("symbols requires earnings")
        if kind == "earnings":
            filters["eventtype"] = ["EAD", "ERA"]
            if symbols is None:
                filters["region"] = self._http.locale["region"].lower()
            else:
                filters["ticker"] = symbol_names(symbols)
        if country_code is not None:
            if (
                kind != "economic"
                or not isinstance(country_code, str)
                or not re.fullmatch("[a-zA-Z]{2}", country_code)
            ):
                raise ValueError("Expected a two-letter economic country code")
            filters["country_code"] = country_code.upper()
        rows = await async_endpoints.visualization(
            self._http,
            kind,
            limit=limit,
            offset=offset,
            filters=filters,
            start=start,
            end=end,
            premium=False,
        )
        for field in ("ticker", "country_code"):
            expected = filters.get(field)
            if expected is not None:
                allowed = {expected} if isinstance(expected, str) else set(expected)
                if any(str(row.get(field, "")).upper() not in allowed for row in rows):
                    raise ResponseError(f"Calendar returned an unexpected {field}")
        return Result(
            rows,
            _schema={field: str for field in VIZ_CONFIG["economic"]["includeFields"]}
            if kind == "economic"
            else {"ticker": str, "startdatetime": str, "companyshortname": str},
        )

    async def sectors(self, keys: Names) -> Result[dict[str, dict]]:
        """Fetch sector profiles by Yahoo key, including companies and funds."""
        return await self._collect(
            keys,
            partial(async_endpoints.profile, self._http, "sectors"),
            key="sectorKey",
            normalize=profile_keys,
        )

    async def industries(self, keys: Names) -> Result[dict[str, dict]]:
        """Fetch industry profiles by Yahoo key, including growth leaders."""
        return await self._collect(
            keys,
            partial(async_endpoints.profile, self._http, "industries"),
            key="industryKey",
            normalize=profile_keys,
        )

    async def analyst_ratings(
        self, symbols: Names, *, limit: int = 25, offset: int = 0
    ) -> Result[dict[str, list[dict]]]:
        """Current firm ratings per symbol, ranked by Yahoo's overall score."""
        check_page(limit, offset)
        return await self._collect(
            symbols,
            lambda symbol: async_endpoints.analyst_ratings(
                self._http, symbol, limit, offset
            ),
            schema={
                "rank": int,
                "analyst": str,
                "fin_score": float,
                "rating_current": str,
            },
        )

    async def lookup(
        self,
        query: str,
        *,
        asset_type: LookupType = "all",
        limit: int = 25,
        offset: int = 0,
    ) -> Result[list[dict]]:
        """Find ranked instruments matching a name or symbol and asset type."""
        check_page(limit, offset)
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Enter a lookup term")
        if asset_type not in get_args(LookupType):
            raise ValueError("Unsupported asset type")
        return Result(
            await async_endpoints.lookup(
                self._http, query.strip(), asset_type, limit, offset
            ),
            _schema={"symbol": str, "quoteType": str, "exchange": str, "rank": int},
        )

    async def resolve_isin(self, isins: Names) -> Result[dict[str, list[dict]]]:
        """Return listing candidates. Always check exchange and currency."""
        return await self._collect(
            isins,
            partial(async_endpoints.isin_matches, self._http),
            key="isin",
            normalize=isin_names,
            schema={"symbol": str, "exchange": str, "currency": str},
        )

    async def search(
        self,
        query: str,
        *,
        quotes_count: int = 10,
        news_count: int = 10,
        fuzzy: bool = False,
        research: bool = False,
    ) -> Result[dict]:
        """Use a section such as 'quotes' or 'news' for tabular output."""
        if type(fuzzy) is not bool or type(research) is not bool:
            raise ValueError("Expected boolean search options")
        if (
            not isinstance(query, str)
            or not query.strip()
            or any(
                type(count) is not int or count < 0
                for count in (quotes_count, news_count)
            )
        ):
            raise ValueError("Enter a search term and non-negative counts")
        return Result(
            await async_endpoints.search(
                self._http,
                query,
                quotes_count,
                news_count,
                fuzzy=fuzzy,
                research=research,
            ),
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

    async def market_status(self, *, market: str | None = None) -> Result[list[dict]]:
        region = self._http.locale["region"] if market is None else market
        if region not in [c["region"] for c in COUNTRIES.values()]:
            raise ValueError("Unknown market region")
        return Result(
            await async_endpoints.market_status(self._http, region),
            _schema={
                "id": str,
                "name": str,
                "status": str,
                "open": str,
                "close": str,
                "time": str,
            },
        )

    async def market_summary(
        self, *, market: Market | None = None
    ) -> Result[list[dict]]:
        if market is not None and market not in get_args(Market):
            raise ValueError("Unknown market summary")
        return Result(
            await async_endpoints.market_summary(self._http, market),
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
