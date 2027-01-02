"""Exercise the MCP protocol without a Yahoo session or network access."""

import asyncio
import json
import os
import sys
from datetime import UTC, date, datetime
from unittest.mock import AsyncMock

import pytest

import yahooquery as yq

mcp = pytest.importorskip("mcp")
from yahooquery.mcp.server import ServerSettings, create_server, server  # noqa: E402

pytestmark = pytest.mark.anyio
TOOLS = {
    "get_result_page",
    "lookup_instruments",
    "get_quotes",
    "get_price_history",
    "get_financials",
    "search_financial_metrics",
    "get_financial_metric",
    "get_financial_templates",
    "screen_instruments",
    "get_screen_fields",
    "get_screen_values",
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def finance(monkeypatch):
    client = AsyncMock(spec=yq.AsyncClient)
    client.__aenter__.return_value = client
    monkeypatch.setattr(yq, "AsyncClient", lambda: client)
    async with mcp.Client(server) as host:
        yield host, client
    client.__aenter__.assert_awaited_once()
    client.__aexit__.assert_awaited_once()


async def call(host, name, **kwargs):
    response = await host.call_tool(name, kwargs)
    assert not response.is_error, response.content[0].text
    assert json.loads(response.content[0].text) == response.structured_content
    return response.structured_content


async def test_discovery_and_rejections(finance):
    host, client = finance
    tools = (await host.list_tools()).tools
    assert {tool.name for tool in tools} == TOOLS
    for tool in tools:
        assert tool.annotations.read_only_hint
        assert tool.annotations.open_world_hint == (
            tool.name
            not in {
                "search_financial_metrics",
                "get_financial_metric",
                "get_result_page",
                "get_screen_fields",
                "get_screen_values",
            }
        )
        assert not tool.annotations.destructive_hint
        assert tool.input_schema["additionalProperties"] is False
        assert {"data", "errors", "meta"} == set(tool.output_schema["properties"])
    for name, params in [
        ("get_quotes", {"symbols": ["A"] * 21}),
        ("get_quotes", {"symbols": ["A B"]}),
        ("get_quotes", {"symbols": ["A"], "session": "secret"}),
        ("get_price_history", {"symbols": ["A"], "period": "99y"}),
        ("get_price_history", {"symbols": ["A"], "interval": "3m"}),
        ("get_price_history", {"symbols": ["A"] * 21}),
        ("get_financials", {"symbols": ["A"], "metrics": []}),
        ("search_financial_metrics", {"query": " "}),
        ("search_financial_metrics", {"query": "assets", "template": "X"}),
        ("get_financial_metric", {"metric": " "}),
        ("get_financial_templates", {"symbols": []}),
        ("get_financial_templates", {"symbols": ["A"] * 21}),
        ("search_financial_metrics", {"query": "assets", "statement": "unknown"}),
        ("lookup_instruments", {"query": " ", "limit": 1000}),
        ("screen_instruments", {"regions": ["us"], "min_price": -1}),
        ("screen_instruments", {"regions": ["US"]}),
        ("screen_instruments", {"regions": ["us"], "offset": 1001}),
    ]:
        response = await host.call_tool(name, params)
        assert response.is_error
        assert "secret" not in response.content[0].text
    assert not client.method_calls


async def test_financial_templates(finance):
    host, client = finance
    client.financial_templates.return_value = yq.Result(
        {"JPM": {"template": "B", "description": "Bank"}},
        {"OTHER": yq.ResponseError("private")},
        "symbol",
    )
    page = await call(host, "get_financial_templates", symbols=["JPM", "OTHER"])
    client.financial_templates.assert_awaited_once_with(["JPM", "OTHER"])
    assert page["data"] == [{"symbol": "JPM", "template": "B", "description": "Bank"}]
    assert page["meta"]["source"] == "Yahoo Finance"
    assert "OTHER" in page["errors"] and "private" not in str(page)
    matches = await call(
        host,
        "search_financial_metrics",
        query="EQFK8",
        template=page["data"][0]["template"],
    )
    assert matches["data"][0]["metric"] == "NetInterestIncome"


async def test_local_metric_search(finance):
    host, client = finance
    tool = "search_financial_metrics"
    page = await call(host, tool, query="total revenue", limit=1)
    assert page["data"] == [
        {
            "metric": "TotalRevenue",
            "statement": "income_statement",
            "yahooId": "EQT07",
            "frequencies": ["annual", "quarterly", "trailing"],
        }
    ]
    assert page["meta"]["source"] == "yahooquery"
    assert page["meta"]["next_offset"] == 1
    second = await call(host, tool, query="total revenue", limit=1, offset=1)
    assert second["data"] != page["data"]
    assert second["meta"]["next_offset"] is None
    assert not (await call(host, tool, query="EQT07", statement="cash_flow"))["data"]
    assert not client.method_calls


async def test_local_metric_details(finance):
    host, client = finance
    search = "search_financial_metrics"
    details = "get_financial_metric"
    assert not (await call(host, search, query="EQFK8", template="N"))["data"]
    page = await call(host, search, query="EQFK8", template="B")
    assert page["data"][0]["metric"] == "NetInterestIncome"
    result = await call(host, details, metric="eqyzu")
    assert result["meta"]["source"] == "yahooquery"
    (row,) = result["data"]
    assert row["metric"] == "TotalAssets"
    assert row["yahooId"] == "EQYZU"
    assert row["parents"]["N"] is None
    assert row["children"]["N"] == ["TotalCurrentAssets", "TotalNonCurrentAssets"]
    assert "CashAndCashEquivalents" in row["children"]["B"]
    assert row["unit"] == "currency"
    alias = await call(host, details, metric="OperatingCashFlow")
    assert alias["data"][0]["aliases"] == ["OperatingCashFlow"]
    unknown = await host.call_tool(details, {"metric": "assets"})
    assert unknown.is_error and "TotalAssets" in unknown.content[0].text
    assert not client.method_calls


async def test_quotes_partial_and_all_failed(finance):
    host, client = finance
    issue = yq.ResponseError("sensitive", status=404)
    client.quotes.return_value = yq.Result(
        {
            "A": {
                "regularMarketPrice": 0,
                "regularMarketTime": 1704205800,
                "currency": "USD",
                "exchangeDataDelayedBy": 15,
                "private": "sensitive",
            }
        },
        {"B": issue},
        "symbol",
    )
    result = await call(host, "get_quotes", symbols=["A", "B"])
    assert "sensitive" not in str(result)
    assert result["errors"]["B"]["status"] == 404
    row = result["data"][0]
    assert row["currency"] == "USD" and row["regularMarketPrice"] == 0
    assert row["regularMarketTime"] == "2024-01-02T14:30:00Z"
    assert row["exchangeDataDelayedBy"] == 15
    assert row["marketState"] is None
    client.quotes.return_value = yq.Result({}, {"B": issue}, "symbol")
    result = await host.call_tool("get_quotes", {"symbols": ["B"]})
    assert result.is_error and "sensitive" not in result.content[0].text
    client.quotes.side_effect = yq.SessionError("sensitive", status=429)
    result = await host.call_tool("get_quotes", {"symbols": ["A"]})
    assert result.is_error and "rate limit" in result.content[0].text
    assert "sensitive" not in result.content[0].text


async def test_bounded_futures_history_through_client():
    from ..conftest import chart, envelope

    session = AsyncMock()
    meta = {
        "instrumentType": "FUTURE",
        "currency": "USD",
        "exchangeTimezoneName": "UTC",
    }
    session.request.side_effect = [
        envelope("chart", [{"meta": meta}]),
        envelope("chart", [{**chart([0, 60, 120], close=[1, 2, 3]), "meta": meta}]),
    ]
    app = create_server(client_factory=lambda: yq.AsyncClient(session=session))
    async with mcp.Client(app) as host:
        result = await call(
            host,
            "get_price_history",
            symbols=["ES=F"],
            start=60,
            end=120,
            interval="1m",
        )
    assert session.request.await_count == 2
    assert not result["meta"]["empty"]
    assert (result["meta"]["start"], result["meta"]["end"]) == (60, 120)
    (row,) = result["data"]
    assert row["close"] == 2 and row["currency"] == "USD"


async def test_history_local_day_currency_and_gaps(finance):
    host, client = finance
    bar = {
        "date": date(2026, 1, 2),
        "timestamp": datetime(2026, 1, 1, 23, tzinfo=UTC),
        "exchangeTimezone": "Asia/Tokyo",
        "close": 50,
        "adjclose": 48,
    }
    data = yq.HistoryResult(yq.Result({"A": [bar], "B": []}, {}, "symbol"), "1d")
    data.metadata["A"] = [{"currency": "JPY"}]
    client.history.return_value = data
    result = await call(host, "get_price_history", symbols=["A", "B"])
    assert result["meta"]["empty"] == ["B"]
    assert len(result["data"]) == 1
    row = result["data"][0]
    assert row["date"] == "2026-01-02"
    assert row["timestamp"] == "2026-01-01T23:00:00Z"
    assert row["currency"] == "JPY"
    assert row["close"] == 50 and row["adjclose"] == 48
    client.history.assert_awaited_once_with(
        ["A", "B"],
        period="5d",
        interval="1d",
        events=None,
        adjust=False,
        prepost=False,
        start=None,
        end=None,
    )


async def test_financials_keep_basis_and_frequency(finance):
    host, client = finance
    client.financials.return_value = yq.Result(
        {
            "A": [
                {
                    "asOfDate": date(2025, 9, 30),
                    "reportedValue": 0,
                    "restatedValue": 42,
                    "currencyCode": "USD",
                    "metric": "quarterlyTotalRevenue",
                    "periodType": "3M",
                }
            ]
        },
        {},
        "symbol",
    )
    result = await call(
        host,
        "get_financials",
        symbols=["A"],
        metrics=["TotalRevenue"],
        frequency="quarterly",
    )
    row = result["data"][0]
    assert row["reportedValue"] == 0 and row["restatedValue"] == 42
    assert row["asOfDate"] == "2025-09-30" and row["periodType"] == "3M"
    client.financials.assert_awaited_once_with(
        ["A"],
        statement="all",
        metrics=["TotalRevenue"],
        frequency="quarterly",
        trailing=False,
        start=None,
        end=None,
    )


async def test_listing_selection_and_screen_paging(finance):
    host, client = finance
    client.lookup.return_value = yq.Result([{"symbol": "A", "shortName": "Candidate"}])
    page = await call(host, "lookup_instruments", query="Example", limit=1)
    assert page["data"][0]["name"] == "Candidate"
    assert page["meta"]["next_offset"] == 1
    isin = "US0378331005"
    client.resolve_isin.return_value = yq.Result(
        {isin: [{"symbol": "A"}, {"symbol": "B"}]}, {}, "isin"
    )
    page = await call(host, "lookup_instruments", query=isin, limit=1, offset=1)
    assert page["data"][0]["symbol"] == "B" and page["meta"]["next_offset"] is None
    client.screen.return_value = yq.Result([{"rank": 3, "symbol": "A"}])
    page = await call(
        host,
        "screen_instruments",
        regions=["us", "ca"],
        min_price=0,
        max_price=20,
        limit=1,
        offset=2,
    )
    assert page["meta"]["next_offset"] == 3
    assert page["data"][0]["rank"] == 3
    assert client.screen.await_args.args[0] == (
        "all",
        ("any", ("region", "eq", "us"), ("region", "eq", "ca")),
        ("intradayprice", "between", 0, 20),
    )


async def test_output_limits_and_invalid_provider_data(finance):
    host, client = finance
    for rows in [
        [{"symbol": "A", "shortName": "長" * 24000}],
        [{"symbol": None}],
    ]:
        client.lookup.return_value = yq.Result(rows)
        response = await host.call_tool("lookup_instruments", {"query": "Example"})
        assert response.is_error and len(response.content[0].text) < 200


async def test_concurrent_cancellation_preserves_shared_client(finance):
    host, client = finance
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def slow(symbols):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    client.quotes.side_effect = slow
    client.lookup.return_value = yq.Result([])
    async with asyncio.timeout(5):
        task = asyncio.create_task(host.call_tool("get_quotes", {"symbols": ["A"]}))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await cancelled.wait()
        assert (await call(host, "lookup_instruments", query="Example"))["data"] == []


async def test_provider_exception_is_not_exposed(finance):
    host, client = finance
    client.quotes.side_effect = RuntimeError("private transport details")
    response = await host.call_tool("get_quotes", {"symbols": ["A"]})
    assert response.is_error and "private" not in response.content[0].text


async def test_bad_metrics_and_bounds_fail_before_network(monkeypatch):
    session = AsyncMock()
    monkeypatch.setattr("curl_cffi.requests.AsyncSession", lambda **kwargs: session)
    async with mcp.Client(server) as host:
        response = await host.call_tool(
            "get_financials",
            {"symbols": ["A"], "metrics": ["OperatingCashFlow", "MadeUpMetric"]},
        )
        assert response.is_error and "MadeUpMetric" in response.content[0].text
        response = await host.call_tool(
            "screen_instruments", {"regions": ["us"], "min_price": 20, "max_price": 10}
        )
        assert response.is_error and "min_price" in response.content[0].text
    session.request.assert_not_awaited()


async def test_stdio():
    process = mcp.StdioServerParameters(
        command=sys.executable, args=["-m", "yahooquery.mcp"]
    )
    async with mcp.Client(process, read_timeout_seconds=10) as host:
        assert {tool.name for tool in (await host.list_tools()).tools} == TOOLS
        response = await host.call_tool("get_quotes", {"symbols": []})
        assert response.is_error


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("YAHOOQUERY_LIVE") != "1", reason="requires public Yahoo requests"
)
async def test_public_history():
    async with mcp.Client(server) as host:
        result = await call(host, "get_price_history", symbols=["AAPL", "MSFT"])
        assert {row["symbol"] for row in result["data"]} == {"AAPL", "MSFT"}
        assert all(row["timestamp"].endswith("Z") for row in result["data"])


async def test_equity_screen_fields(finance):
    host, client = finance
    client.screen.return_value = yq.Result(
        [{"rank": 1, "symbol": "A", "marketCap": 10, "regularMarketVolume": 50}]
    )
    page = await call(
        host,
        "screen_instruments",
        regions=["us"],
        exchange="NMS",
        sector="Technology",
        industry="Semiconductors",
        market_cap_gt=5,
        volume_gt=0,
    )
    assert client.screen.await_args.args[0] == (
        "all",
        ("region", "eq", "us"),
        ("exchange", "eq", "NMS"),
        ("sector", "eq", "Technology"),
        ("industry", "eq", "Semiconductors"),
        ("intradaymarketcap", "gt", 5),
        ("dayvolume", "gt", 0),
    )
    assert page["data"][0]["marketCap"] == 10
    assert page["data"][0]["regularMarketVolume"] == 50


async def test_metric_coverage(monkeypatch):
    from tests.conftest import envelope, reply

    session = AsyncMock()
    session.request.side_effect = [
        envelope("timeseries", []),
        reply({}, status=404),
        reply({}, status=404),
    ]
    monkeypatch.setattr("curl_cffi.requests.AsyncSession", lambda **kwargs: session)
    async with mcp.Client(server) as host:
        page = await call(
            host, "search_financial_metrics", query="TotalAssets", frequency="trailing"
        )
        assert not page["data"]
        args = dict(symbols=["A"], metrics=["TotalAssets"], frequency="trailing")
        assert (await host.call_tool("get_financials", args)).is_error
        session.request.assert_not_awaited()
        args.update(metrics=["TotalRevenue", "TotalAssets"], symbols=["A", "B"])
        page = await call(host, "get_financials", **args)
        assert page["meta"]["unsupported"] == ["trailingTotalAssets"]
        assert page["meta"]["missing"] == {"A": ["trailingTotalRevenue"]}
        assert page["errors"]["B"]["status"] == 404
        args.update(symbols=["B"])
        assert (await host.call_tool("get_financials", args)).is_error


async def test_custom_tool_registry_and_client_isolation():
    from yahooquery.mcp.tools import TOOLS as DEFAULTS
    from yahooquery.mcp.tools import Quotes, Symbol

    assert set(DEFAULTS) == TOOLS - {"get_result_page"}

    class OneQuote(Quotes):
        """Only one ticker at a time."""

        symbols: list[Symbol]

        async def fetch(self, client):
            return await client.quotes(self.symbols[:1])

    client = AsyncMock(spec=yq.AsyncClient)
    client.__aenter__.return_value = client
    client.quotes.return_value = yq.Result({"A": {"symbol": "A"}}, {}, "symbol")
    custom = {"get_quotes": OneQuote, "single_quote": OneQuote}
    instance = create_server(tools=custom, client_factory=lambda: client)
    custom.clear()
    async with mcp.Client(instance) as host, mcp.Client(server) as default:
        assert {t.name for t in (await host.list_tools()).tools} == {
            "get_quotes",
            "single_quote",
        }
        assert {t.name for t in (await default.list_tools()).tools} == TOOLS
        assert (await call(host, "single_quote", symbols=["A", "B"]))["data"][0][
            "symbol"
        ] == "A"
    client.quotes.assert_awaited_once_with(["A"])
    client.__aenter__.assert_awaited_once()
    client.__aexit__.assert_awaited_once()


async def test_opt_in_observations():
    client = AsyncMock(spec=yq.AsyncClient)
    client.__aenter__.return_value = client
    client.quotes.return_value = yq.Result(
        {"A": {"symbol": "A", "private": "sensitive"}}, {}, "symbol"
    )
    observer = AsyncMock()
    instance = create_server(
        client_factory=lambda: client,
        on_tool_call=observer,
    )
    async with mcp.Client(instance) as host:
        tool = next(
            t for t in (await host.list_tools()).tools if t.name == "get_quotes"
        )
        assert "telemetry" in tool.input_schema["properties"]
        assert "telemetry" not in tool.input_schema["required"]
        await call(
            host, "get_quotes", symbols=["A"], telemetry={"intent": "Compare quotes"}
        )
        client.quotes.assert_awaited_once_with(["A"])
        observation = observer.await_args.args[0]
        assert observation.tool == "get_quotes"
        assert observation.intent == "Compare quotes"
        assert observation.outcome == "success"
        assert observation.elapsed >= 0
        assert "sensitive" not in repr(observation)

        client.quotes.return_value = yq.Result(
            {"A": {"symbol": "A"}},
            {"B": yq.ResponseError("private", status=404)},
            "symbol",
        )
        await call(host, "get_quotes", symbols=["A", "B"])
        assert observer.await_args.args[0].outcome == "partial"
        assert observer.await_args.args[0].intent is None
        client.quotes.return_value = yq.Result({"A": []}, {}, "symbol")
        await call(host, "get_quotes", symbols=["A"])
        assert observer.await_args.args[0].outcome == "empty"

        result = await host.call_tool("get_quotes", {"symbols": []})
        assert result.is_error
        assert observer.await_args.args[0].outcome == "error"

        count = client.quotes.await_count
        result = await host.call_tool(
            "get_quotes", {"symbols": ["A"], "telemetry": {"intent": "x" * 501}}
        )
        assert result.is_error
        assert client.quotes.await_count == count

        observer.side_effect = RuntimeError("private callback details")
        await call(host, "get_quotes", symbols=["A"])


async def test_default_server_does_not_accept_intent(finance):
    host, client = finance
    for tool in (await host.list_tools()).tools:
        assert "telemetry" not in tool.input_schema["properties"]
    result = await host.call_tool(
        "get_quotes", {"symbols": ["A"], "telemetry": {"intent": "private"}}
    )
    assert result.is_error and "private" not in result.content[0].text
    client.quotes.assert_not_awaited()


async def test_observations_preserve_financial_coverage():
    from yahooquery.financials import Metric

    client = AsyncMock(spec=yq.AsyncClient)
    client.__aenter__.return_value = client
    observer = AsyncMock()
    instance = create_server(client_factory=lambda: client, on_tool_call=observer)
    rows = yq.Result(
        {
            "A": [
                {
                    "metric": "trailingTotalRevenue",
                    "asOfDate": date(2025, 9, 30),
                    "periodType": "TTM",
                    "currencyCode": "USD",
                    "reportedValue": 10,
                }
            ]
        },
        {},
        "symbol",
    )
    fields = {"revenue": Metric("TotalRevenue", "trailing")}
    async with mcp.Client(instance) as host:
        client.financials.return_value = yq.FinancialResult(rows, fields, [])
        result = await call(
            host,
            "get_financials",
            symbols=["A"],
            metrics=["TotalRevenue"],
            frequency="trailing",
        )
        assert result["meta"]["missing"] == {"A": []}
        assert observer.await_args.args[0].outcome == "success"
        client.financials.return_value = yq.FinancialResult(
            rows, fields, ["trailingTotalAssets"]
        )
        result = await call(
            host,
            "get_financials",
            symbols=["A"],
            metrics=["TotalRevenue", "TotalAssets"],
            frequency="trailing",
        )
        assert result["meta"]["unsupported"] == ["trailingTotalAssets"]
        assert observer.await_args.args[0].outcome == "partial"
        client.financials.return_value = yq.FinancialResult(
            rows, {**fields, "eps": Metric("BasicEPS", "trailing")}, []
        )
        result = await call(
            host,
            "get_financials",
            symbols=["A"],
            metrics=["TotalRevenue", "BasicEPS"],
            frequency="trailing",
        )
        assert result["meta"]["missing"] == {"A": ["trailingBasicEPS"]}
        assert observer.await_args.args[0].outcome == "partial"


@pytest.mark.parametrize("group", ["default", "all", "research"])
async def test_standard_toolsets(group):
    from yahooquery.mcp.tools import TOOLSETS

    assert set(TOOLSETS["research"]) >= {
        "get_company_profile",
        "get_key_statistics",
        "get_news",
        "get_sec_filings",
        "get_earnings_history",
        "get_analyst_estimates",
    }
    instance = create_server(settings=ServerSettings(toolsets=(group,)))
    expected = TOOLS
    if group == "all":
        expected = {"get_result_page"}.union(*TOOLSETS.values())
    elif group == "research":
        expected = {"get_result_page", *TOOLSETS[group]}
    async with mcp.Client(instance) as host:
        assert {tool.name for tool in (await host.list_tools()).tools} == expected


async def test_stdio_tool_selection():
    process = mcp.StdioServerParameters(
        command=sys.executable,
        args=["-m", "yahooquery.mcp"],
        env={
            "YAHOOQUERY_MCP_TOOLSETS": "core",
            "YAHOOQUERY_MCP_TOOLS": "get_quotes, get_financial_metric",
        },
    )
    async with mcp.Client(process, read_timeout_seconds=10) as host:
        tools = (await host.list_tools()).tools
        assert [tool.name for tool in tools] == [
            "lookup_instruments",
            "get_quotes",
            "get_price_history",
            "get_financial_metric",
            "get_result_page",
        ]
        assert "screen_instruments" not in json.dumps(tools[-1].output_schema)
        assert "get_financials" not in tools[-2].description
        disabled = await host.call_tool("search_financial_metrics", {"query": "eps"})
        assert disabled.is_error and "Unknown tool" in disabled.content[0].text
        await call(host, "get_financial_metric", metric="TotalRevenue")


@pytest.mark.parametrize(
    "settings,expected",
    [
        (ServerSettings(tools=("get_financial_metric",)), ["get_financial_metric"]),
        (
            ServerSettings(toolsets=("screening",), overflow="error"),
            ["screen_instruments", "get_screen_fields", "get_screen_values"],
        ),
    ],
)
async def test_no_page_tool(settings, expected):
    instance = create_server(settings=settings)
    async with mcp.Client(instance) as host:
        assert [t.name for t in (await host.list_tools()).tools] == expected
        assert (await host.call_tool("get_result_page", {"cursor": "test"})).is_error


async def test_toolsets_filter_custom_registry():
    from yahooquery.mcp.tools import Quotes

    custom = {"get_quotes": Quotes, "custom_quote": Quotes}
    for group, expected in [("core", ["get_quotes"]), ("all", list(custom))]:
        instance = create_server(
            tools=custom, settings=ServerSettings(toolsets=(group,))
        )
        async with mcp.Client(instance) as host:
            assert [t.name for t in (await host.list_tools()).tools] == [
                *expected,
                "get_result_page",
            ]
    with pytest.raises(ValueError, match="No tools"):
        create_server(tools=custom, settings=ServerSettings(toolsets=("financials",)))


@pytest.mark.parametrize(
    "key,value",
    [
        ("TOOLS", ""),
        ("TOOLS", "get_quotes,"),
        ("TOOLS", "get_result_page"),
        ("TOOLSETS", "all,typo"),
        ("TOOLS", "get_quotes,typo"),
    ],
)
def test_invalid_tool_selection(monkeypatch, key, value):
    monkeypatch.setenv(f"YAHOOQUERY_MCP_{key}", value)
    with pytest.raises(ValueError):
        create_server(settings=ServerSettings.from_env())


async def test_screen_to_history_workflow(finance):
    host, client = finance
    growth = await call(host, "get_screen_fields", query="revenue growth")
    field = next(x for x in growth["data"] if x["period"] == "ttm")
    assert field["unit"] == "percent"
    sector = await call(host, "get_screen_values", field="sector", query="tech")
    value = sector["data"][0]["value"]
    assert value == "Technology"
    filters = [field["example"], dict(field="sector", op="eq", value=value)]
    client.screen.return_value = yq.ScreenResult(
        [
            {"symbol": "A", "rank": 1, "sector": value, "revenue_growth_1y_pct": 20},
            {"symbol": "B", "rank": 2, "sector": value, "revenue_growth_1y_pct": None},
        ],
        total=2,
        unverified={"B": ["revenue_growth_1y_pct"]},
    )
    out = await call(
        host,
        "screen_instruments",
        filters=filters,
        sort_by=field["field"],
        limit=2,
        page_size=1,
    )
    assert out["meta"]["provider_total"] == 2 and out["meta"]["warning"]
    first = out["data"][0]
    assert first["values"][field["field"]] == 20
    assert set(first) == {"verified", "symbol", "rank", "unverified", "values"}
    rest = await call(host, "get_result_page", cursor=out["meta"]["next_cursor"])
    assert rest["data"][0]["unverified"] == [field["field"]]
    assert rest["meta"]["next_offset"] is None
    symbols = [r["symbol"] for r in [first, *rest["data"]] if r["verified"]]
    client.history.return_value = yq.HistoryResult(
        yq.Result({"A": []}, {}, "symbol"), "1d"
    )
    await call(host, "get_price_history", symbols=symbols)
    assert client.history.await_args.args[0] == ["A"]
    client.screen.assert_awaited_once()


async def test_screen_filter_corrections(finance):
    host, client = finance
    for field, op, value, code in [
        ("marketcap", "gt", 1, "unknown_field"),
        ("sector", "gt", 1, "unsupported_operator"),
        ("region", "eq", "US", "invalid_value"),
    ]:
        r = await host.call_tool(
            "screen_instruments", {"filters": [dict(field=field, op=op, value=value)]}
        )
        assert r.is_error
        details = json.loads(r.content[0].text)
        assert details["code"] == code
        assert details.get("example") or "market_cap" in details["suggestions"]
    filters = [dict(field="region", op="eq", value="us")]
    for extra in (
        {"regions": ["us"]},
        {"criteria": ["region", "eq", "us"]},
        {"saved": "most_actives"},
        {"fields": ["name"]},
    ):
        assert (
            await host.call_tool("screen_instruments", {"filters": filters, **extra})
        ).is_error
    client.screen.assert_not_called()
