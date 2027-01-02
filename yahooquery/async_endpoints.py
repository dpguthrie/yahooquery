"""Yahoo request paths, authentication requirements and pagination."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime

from ._concurrency import AsyncScheduler
from .async_transport import AsyncTransport
from .constants import SCREENERS
from .data import (
    NEWS_SCHEMA,
    Date,
    Names,
    check_symbol,
    exchange_rows,
    future_rows,
    option_rows,
    path_symbol,
    series_rows,
    share_rows,
    summary_data,
    unwrap,
    utc_seconds,
    validate_fields,
)
from .discovery import (
    PAGE_SIZE,
    check_page,
    check_progress,
    documents,
    page_rows,
    page_total,
    screen_quotes,
    visualization_params,
)
from .fields import TEMPLATES, TemplateInfo
from .history import (
    EVENT_CODES,
    Chart,
    ChartWindow,
    chart_rows,
    merge_bars,
    recovery_window,
)
from .quotes import Batch, quotes_by_symbol, validation_by_symbol
from .transport import BASE, ResponseError, YahooError, mapping, records, single

PUBLIC = "https://query1.finance.yahoo.com"
METRIC_BATCH = 500


async def quotes(http: AsyncTransport, group: list[str]) -> Batch:
    response = await http.query(
        "/v7/finance/quote", "quoteResponse", auth=True, symbols=",".join(group)
    )
    return quotes_by_symbol(response)


async def validate(http: AsyncTransport, group: list[str]) -> Batch:
    response = await http.query(
        "/v6/finance/quote/validate",
        "symbolsValidation",
        auth="on_denial",
        symbols=",".join(group),
    )
    return validation_by_symbol(response)


async def summary(
    http: AsyncTransport, symbol: str, modules: list[str], formatted: bool
) -> dict:
    data = single(
        await http.query(
            f"/v10/finance/quoteSummary/{path_symbol(symbol)}",
            "quoteSummary",
            auth=True,
            modules=",".join(modules),
            formatted=formatted,
        )
    )
    if not any(name in data for name in modules):
        raise ResponseError(f"No requested modules for {symbol}")
    for module in ("price", "quoteType"):
        if module in data:
            check_symbol(symbol, single(data[module]))
    return data if formatted else summary_data(data)


async def financial_template(http: AsyncTransport, symbol: str) -> TemplateInfo:
    data = await summary(http, symbol, ["financialsTemplate"], False)
    layout = mapping(data["financialsTemplate"], "financialsTemplate")
    code = layout.get("codeV2")
    if code is None or code == "":
        code = layout.get("code")
    if not isinstance(code, str) or code not in TEMPLATES:
        raise ResponseError(f"Missing or unknown financial template for {symbol}")
    return {"template": code, "description": TEMPLATES[code]}


async def history(
    http: AsyncTransport,
    symbol: str,
    ranges: list[ChartWindow],
    interval: str,
    prepost: bool,
    adjust: bool,
    events: tuple[str, ...],
    limits: tuple[date, date] | None,
) -> Chart:
    bars: dict[datetime, dict] = {}
    metadata: list[dict] = []
    actions: dict = {}
    identity: dict = {}
    codes = ",".join(EVENT_CODES[kind] for kind in events)

    async def fetch(
        window: ChartWindow, span: tuple[date, date] | None
    ) -> ChartWindow | None:
        chart = single(
            await http.query(
                f"/v8/finance/chart/{path_symbol(symbol)}",
                "chart",
                interval=interval,
                events=codes or None,
                includePrePost=prepost,
                **window,
            )
        )
        meta = single(chart.get("meta"))
        check_symbol(symbol, meta)
        for field in ("exchangeTimezoneName", "currency", "instrumentType"):
            if field in meta and identity.setdefault(field, meta[field]) != meta[field]:
                raise ResponseError(f"Inconsistent chart {field}")
        metadata.append(meta)
        merge_bars(
            bars,
            chart_rows(
                chart,
                interval=interval,
                adjust=adjust,
                events=events,
                actions=actions,
                limits=span,
            ),
        )
        return recovery_window(window, interval, chart)

    for window in ranges:
        retry = await fetch(window, limits)
        if retry is not None:
            # A widened minute request can overlap the adjacent window.
            span = limits
            if interval == "1m":
                span = utc_seconds(window["period1"]), utc_seconds(window["period2"])
            await fetch(retry, span)
    return Chart([bars[t] for t in sorted(bars)], metadata, list(actions.values()))


async def series(
    http: AsyncTransport,
    symbol: str,
    fields: list[str],
    parse: Callable[[str, dict], dict],
    period: tuple[int, int],
    premium: bool,
    scheduler: AsyncScheduler | None = None,
) -> list[dict]:
    path = "/ws/fundamentals-timeseries/v1/finance/"
    if premium:
        path += "premium/"

    async def fetch(i: int) -> list[dict]:
        batch = fields[i : i + METRIC_BATCH]
        result = await http.query(
            f"{path}timeseries/{path_symbol(symbol)}",
            "timeseries",
            auth=premium,
            symbol=symbol,
            type=",".join(batch),
            period1=period[0],
            period2=period[1],
            merge=False,
            padTimeSeries=False,
        )
        return series_rows(symbol, records(result), batch, parse)

    if len(fields) <= METRIC_BATCH:
        return await fetch(0)
    offsets = list(range(0, len(fields), METRIC_BATCH))
    if scheduler is None:
        return [row for i in offsets for row in await fetch(i)]
    batches = await scheduler.collect(offsets, fetch)
    return [row for i in offsets for row in batches[i]]


async def shares(
    http: AsyncTransport, symbol: str, period: tuple[int, int]
) -> list[dict]:
    data = await http.query(
        f"/ws/fundamentals-timeseries/v1/finance/timeseries/{path_symbol(symbol)}",
        "timeseries",
        symbol=symbol,
        period1=period[0],
        period2=period[1],
    )
    return share_rows(symbol, single(data))


async def futures(http: AsyncTransport, symbol: str) -> list[dict]:
    data = await summary(http, symbol, ["futuresChain"], False)
    return future_rows(symbol, mapping(data["futuresChain"], "futures chain"))


async def custom_screen(
    http: AsyncTransport,
    config: dict,
    limit: int,
    offset: int,
    *,
    record_mode: bool = False,
) -> tuple[list[dict], int | None]:
    total = None
    rows: list[dict] = []
    seen: set = set()
    while len(rows) < limit:
        pos = offset + len(rows)
        size = min(PAGE_SIZE, limit - len(rows))
        page = single(
            await http.query(
                "/v1/finance/screener",
                host=PUBLIC,
                auth=True,
                formatted=False,
                useRecordsResponse=True if record_mode else None,
                payload=dict(config, offset=pos, size=size),
            )
        )
        items = page_rows(
            page.get("records" if record_mode else "quotes"),
            page.get("start"),
            pos,
            size,
        )
        if page.get("count") != len(items):
            raise ResponseError("Incorrect number of screen matches")
        if "total" in page:
            total = page_total(page, 0)
        for rank, item in enumerate(items, pos + 1):
            if record_mode:
                if not isinstance(item.get("ticker"), str) or not item["ticker"]:
                    raise ResponseError("Missing screen ticker")
                rows.append(item)
                continue
            if (
                not isinstance(item.get("symbol"), str)
                or not item["symbol"]
                or item.get("quoteType") != config["quoteType"]
            ):
                raise ResponseError("Unexpected screen match")
            rows.append(dict(item, rank=rank))
        signature = tuple(item["ticker" if record_mode else "symbol"] for item in items)
        check_progress(seen, signature)
        if not items or offset + len(rows) >= page_total(page, offset + limit):
            break
    return rows, total


async def screen(
    http: AsyncTransport, name: str, limit: int, offset: int
) -> list[dict]:
    screen_id = SCREENERS.get(name.lower(), {}).get("id", name)
    rows: list[dict] = []
    while len(rows) < limit:
        start = offset + len(rows)
        size = min(PAGE_SIZE, limit - len(rows))
        page = single(
            await http.query(
                "/v1/finance/screener/predefined/saved",
                scrIds=screen_id,
                start=start,
                count=size,
                useRecordsResponse=False,
                formatted=False,
            )
        )
        quotes = screen_quotes(page, name, screen_id, start)
        rows.extend(dict(q, rank=start + i) for i, q in enumerate(quotes[:size], 1))
        if not quotes or offset + len(rows) >= page_total(page, offset + limit):
            break
    return rows


async def visualization(
    http: AsyncTransport,
    kind: str,
    *,
    limit: int,
    offset: int,
    premium: bool,
    filters: dict[str, Names | None],
    start: Date | None,
    end: Date | None,
) -> list[dict]:
    check_page(limit, offset)
    config = visualization_params(kind, premium, filters, start, end)
    path = (
        "/v1/finance/premium/visualization" if premium else "/v1/finance/visualization"
    )
    rows: list[dict] = []
    while len(rows) < limit:
        pos = offset + len(rows)
        size = min(PAGE_SIZE, limit - len(rows))
        payload = dict(config, size=size, offset=pos)
        page = single(
            await http.query(
                path, host=BASE if premium else PUBLIC, payload=payload, auth=True
            )
        )
        items = documents(page, pos)
        rows.extend(items[:size])
        if not items or offset + len(rows) >= page_total(page, offset + limit):
            break
    return rows


async def _chain(http: AsyncTransport, symbol: str, **params) -> dict:
    return single(
        await http.query(
            f"/v7/finance/options/{path_symbol(symbol)}",
            "optionChain",
            auth=True,
            formatted=False,
            **params,
        )
    )


async def options(
    http: AsyncTransport, symbol: str, expiration: int | None
) -> list[dict]:
    params: dict = {"getAllData": True} if expiration is None else {"date": expiration}
    return option_rows(await _chain(http, symbol, **params), symbol, expiration)


async def expirations(http: AsyncTransport, symbol: str) -> list[dict]:
    chain = await _chain(http, symbol)
    check_symbol(symbol, chain, "underlyingSymbol")
    check_symbol(symbol, single(chain.get("quote")))
    dates = chain.get("expirationDates")
    if not isinstance(dates, list):
        raise ResponseError("Missing option expirations")
    return [{"expiration": utc_seconds(stamp)} for stamp in dates]


async def profile(http: AsyncTransport, group: str, key: str) -> dict:
    response = await http.query(
        f"/v1/finance/{group}/{key}",
        None,
        host=PUBLIC,
        auth=True,
        formatted=False,
        withReturns=True,
    )
    data = mapping(response.get("data"), group)
    if data.get("key") != key:
        raise ResponseError(f"Unexpected {group} key for {key}")
    return unwrap(data)


async def analyst_ratings(
    http: AsyncTransport, symbol: str, limit: int, offset: int
) -> list[dict]:
    rows: list[dict] = []
    seen: set = set()
    while len(rows) < limit:
        pos = offset + len(rows)
        size = min(PAGE_SIZE, limit - len(rows))
        page = await http.query(
            "/v2/ratings/",
            None,
            host=PUBLIC,
            auth=True,
            symbol=symbol,
            limit=size,
            offset=pos,
            order_by="fin_score",
            desc=True,
            exclude_noncurrent=True,
        )
        items = page_rows(page.get("items"), page.get("offset"), pos, size)
        ids = tuple(item.get("uuid") for item in items)
        if all(isinstance(uid, str) and uid for uid in ids):
            check_progress(seen, ids)
        for rank, item in enumerate(items, pos + 1):
            check_symbol(symbol, item, "ticker")
            if not isinstance(item.get("analyst"), str) or not item["analyst"]:
                raise ResponseError("Missing analyst name")
            rows.append(dict(unwrap(item), rank=rank))
        if not items or offset + len(rows) >= page_total(page, offset + len(rows)):
            break
    return rows


async def lookup(
    http: AsyncTransport, query: str, asset_type: str, limit: int, offset: int
) -> list[dict]:
    rows: list[dict] = []
    seen: set = set()
    while len(rows) < limit:
        pos = offset + len(rows)
        size = min(PAGE_SIZE, limit - len(rows))
        page = single(
            await http.query(
                "/v1/finance/lookup",
                host=PUBLIC,
                auth=True,
                query=query,
                type=asset_type,
                count=size,
                start=pos,
                formatted=False,
                fetchPricingData=True,
            )
        )
        items = page_rows(page.get("documents"), page.get("start"), pos, size)
        for item in items:
            if not isinstance(item.get("symbol"), str) or not item["symbol"]:
                raise ResponseError("Missing lookup symbol")
            if asset_type != "all" and item.get("quoteType") != asset_type:
                raise ResponseError("Unexpected lookup instrument")
        check_progress(
            seen,
            tuple(
                (r["symbol"], str(r.get("exchange")), str(r.get("quoteType")))
                for r in items
            ),
        )
        rows.extend(items)
        # Yahoo's total describes this page. lookupTotals counts all matches.
        totals = mapping(page.get("lookupTotals"), "lookup totals")
        total = totals.get(asset_type)
        if type(total) is not int or total < 0:
            raise ResponseError("Invalid lookup total")
        if not items or offset + len(rows) >= total:
            break
    return rows


async def search(
    http: AsyncTransport,
    query: str,
    quotes_count: int,
    news_count: int,
    *,
    fuzzy: bool = False,
    research: bool = False,
) -> dict:
    return await http.query(
        "/v1/finance/search",
        None,
        q=query,
        quotesCount=quotes_count,
        newsCount=news_count,
        enableResearchReports=research or None,
        enableFuzzyQuery=fuzzy or None,
    )


async def isin_matches(http: AsyncTransport, isin: str) -> list[dict]:
    data = await search(http, isin, 10, 0)
    candidates = data.get("quotes")
    if not isinstance(candidates, list):
        raise ResponseError("Missing ISIN candidates")
    matches = records(candidates)
    for row in matches:
        symbol = row.get("symbol")
        if (
            not isinstance(symbol, str)
            or not symbol
            or "," in symbol
            or not row.get("exchange")
        ):
            raise ResponseError("Invalid ISIN candidate")
    if matches:
        prices = await quotes(http, [r["symbol"] for r in matches])
        for row in matches:
            quote = prices.get(row["symbol"].upper())
            if isinstance(quote, ResponseError):
                raise quote
            row["currency"] = (quote or {}).get("currency", row.get("currency"))
    return matches


async def news(
    http: AsyncTransport, symbol: str, limit: int, cutoff: int | None
) -> list[dict]:
    data = await search(http, symbol, 0, limit)
    articles = records(data.get("news"))[:limit]
    rows = []
    for row in articles:
        validate_fields(row, NEWS_SCHEMA)
        published = row.get("providerPublishTime")
        if cutoff is None or (published is not None and published >= cutoff):
            rows.append(row)
    return rows


async def currencies(http: AsyncTransport) -> list[dict]:
    return records(await http.query("/v1/finance/currencies", "currencies"))


async def market_status(http: AsyncTransport, region: str) -> list[dict]:
    data = await http.query(
        "/v6/finance/markettime",
        None,
        host=PUBLIC,
        key="finance",
        region=region,
        formatted=True,
    )
    groups = mapping(data.get("finance"), "finance").get("marketTimes")
    if not isinstance(groups, list):
        raise ResponseError("Missing market times")
    rows = []
    for group in records(groups):
        if not isinstance(group.get("marketTime"), list):
            raise ResponseError("Missing market status")
        rows.extend(records(group["marketTime"]))
    if rows and not any(row.get("id") == region.lower() for row in rows):
        raise ResponseError("Unexpected market region")
    return rows


async def market_summary(http: AsyncTransport, market: str | None) -> list[dict]:
    return records(
        await http.query(
            "/v6/finance/quote/marketSummary", "marketSummaryResponse", market=market
        )
    )


async def trending(http: AsyncTransport) -> list[dict]:
    region = http.locale["region"]
    page = single(await http.query(f"/v1/finance/trending/{region}"))
    return records(page.get("quotes"))


async def exchanges(http: AsyncTransport) -> list[dict]:
    response = await http.request(
        "GET",
        "https://help.yahoo.com/kb/finance-for-web/SLN2310.html?impressions=true",
    )
    if not response.ok:
        raise YahooError("Exchange lookup failed", status=response.status_code)
    return exchange_rows(response.text)


async def recommendations(http: AsyncTransport, symbol: str) -> dict:
    data = single(
        await http.query(f"/v6/finance/recommendationsbysymbol/{path_symbol(symbol)}")
    )
    check_symbol(symbol, data)
    return data


async def insights(
    http: AsyncTransport, symbol: str, reports_count: int, premium: bool
) -> dict:
    path = "/ws/insights/v2/finance/" + ("premium/" if premium else "") + "insights"
    data = single(
        await http.query(path, auth=premium, symbol=symbol, reportsCount=reports_count)
    )
    check_symbol(symbol, data)
    return data


async def report(http: AsyncTransport, report_id: str):
    return await http.query(
        "/v1/finance/premium/researchreports/overlay",
        "researchReportsOverlay",
        auth=True,
        reportId=report_id,
    )


async def trade_idea(http: AsyncTransport, idea_id: str):
    return await http.query(
        "/v1/finance/premium/tradeideas/overlay",
        "tradeIdeasOverlay",
        auth=True,
        ideaId=idea_id,
    )


async def company_360(http: AsyncTransport, symbol: str):
    modules = (
        "innovations,sustainability,insiderSentiments,significantDevelopments,"
        "supplyChain,earnings,dividend,companyOutlookSummary,hiring,companySnapshot"
    )
    return await http.query(
        "/ws/finance-company-360/v1/finance/premium/company360",
        auth=True,
        symbol=symbol,
        modules=modules,
    )


async def technical_events(http: AsyncTransport, symbol: str):
    return await http.query(
        "/ws/finance-technical-events/v1/finance/premium/technicalevents",
        "technicalEvents",
        auth=True,
        symbol=symbol,
        formatted=False,
    )


async def portal(http: AsyncTransport, symbol: str):
    return await http.query(
        "/ws/portal/v1/finance/premium/portal", auth=True, symbols=symbol
    )


async def fair_value(http: AsyncTransport, symbol: str):
    return await http.query(
        "/ws/value-analyzer/v1/finance/premium/valueAnalyzer/multiquote",
        auth=True,
        symbols=symbol,
        formatted=False,
    )


async def value_analyzer(http: AsyncTransport, symbol: str, drilldown: bool):
    path = "/ws/value-analyzer/v1/finance/premium/valueAnalyzer"
    if drilldown:
        return await http.query(path, auth=True, symbol=symbol, formatted=False)
    return await http.query(
        path + "/portal", auth=True, symbols=symbol, formatted=False
    )
