"""Yahoo request paths, authentication requirements and pagination."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from .async_transport import AsyncTransport
from .constants import SCREENERS
from .data import (
    NEWS_SCHEMA,
    Date,
    Names,
    check_symbol,
    exchange_rows,
    option_rows,
    path_symbol,
    series_rows,
    summary_data,
    validate_fields,
)
from .discovery import (
    PAGE_SIZE,
    check_page,
    documents,
    page_total,
    screen_quotes,
    visualization_params,
)
from .history import EVENT_CODES, ChartWindow, chart_rows, merge_bars
from .quotes import Batch, quotes_by_symbol, validation_by_symbol
from .transport import BASE, ResponseError, YahooError, records, single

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


async def history(
    http: AsyncTransport,
    symbol: str,
    ranges: list[ChartWindow],
    interval: str,
    prepost: bool,
    adjust: bool,
    events: tuple[str, ...],
) -> list[dict]:
    bars: dict[datetime, dict] = {}
    codes = ",".join(EVENT_CODES[kind] for kind in events)
    for window in ranges:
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
        check_symbol(symbol, single(chart.get("meta")))
        merge_bars(
            bars, chart_rows(chart, interval=interval, adjust=adjust, events=events)
        )
    return [bars[t] for t in sorted(bars)]


async def series(
    http: AsyncTransport,
    symbol: str,
    fields: list[str],
    parse: Callable[[str, dict], dict],
    period: tuple[int, int],
    premium: bool,
) -> list[dict]:
    path = "/ws/fundamentals-timeseries/v1/finance/"
    if premium:
        path += "premium/"
    rows: list[dict] = []
    for i in range(0, len(fields), METRIC_BATCH):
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
        rows.extend(series_rows(symbol, records(result), batch, parse))
    return rows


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


async def options(
    http: AsyncTransport, symbol: str, expiration: int | None
) -> list[dict]:
    params: dict = {"getAllData": True} if expiration is None else {"date": expiration}
    chain = single(
        await http.query(
            f"/v7/finance/options/{path_symbol(symbol)}",
            "optionChain",
            auth=True,
            formatted=False,
            **params,
        )
    )
    return option_rows(chain, symbol, expiration)


async def search(
    http: AsyncTransport, query: str, quotes_count: int, news_count: int
) -> dict:
    return await http.query(
        "/v1/finance/search",
        None,
        q=query,
        quotesCount=quotes_count,
        newsCount=news_count,
    )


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


async def market_summary(http: AsyncTransport) -> list[dict]:
    return records(
        await http.query("/v6/finance/quote/marketSummary", "marketSummaryResponse")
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
