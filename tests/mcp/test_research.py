"""Run public tool contracts against local data through the MCP protocol."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

import yahooquery as yq

mcp = pytest.importorskip("mcp")
from yahooquery.mcp.server import ServerSettings, create_server  # noqa: E402

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def research():
    client = AsyncMock(spec=yq.AsyncClient)
    client.__aenter__.return_value = client
    server = create_server(
        settings=ServerSettings(toolsets=("all",), max_upstream_requests=2),
        client_factory=lambda: client,
    )
    async with mcp.Client(server) as host:
        yield host, client


async def query(host, name, **kwargs):
    result = await host.call_tool(name, kwargs)
    assert not result.is_error, result.content[0].text
    return result.structured_content


async def test_profile_and_statistics(research):
    host, client = research
    client.asset_profile.return_value = yq.Result(
        {"A": {"sector": "Widgets", "phone": "omit", "companyOfficers": [{}]}},
        {},
        "symbol",
    )
    profile = await query(host, "get_company_profile", symbols=["A"])
    row = profile["data"][0]
    assert (
        row["sector"] == "Widgets"
        and "phone" not in row
        and "companyOfficers" not in row
    )
    client.key_stats.return_value = yq.Result(
        {"A": {"forwardPE": 11.5}, "B": {"category": "Blend"}}, {}, "symbol"
    )
    stats = await query(
        host, "get_key_statistics", symbols=["A", "B"], fields=["forwardPE"]
    )
    assert stats["data"] == [
        {"symbol": "A", "forwardPE": 11.5},
        {"symbol": "B", "forwardPE": None},
    ]


async def test_actuals_and_estimates(research):
    host, client = research
    client.earning_history.return_value = yq.Result(
        {
            "A": [
                {
                    "quarter": datetime(2025, 3, 31, tzinfo=UTC),
                    "epsActual": 0,
                    "currency": "JPY",
                }
            ]
        },
        {"B": yq.YahooError("private")},
        "symbol",
    )
    actual = await query(
        host,
        "get_earnings_history",
        symbols=["A", "B"],
        basis="gaap",
        fields=["epsActual"],
    )
    client.earning_history.assert_awaited_once_with(["A", "B"], basis="gaap")
    assert actual["data"] == [
        {"symbol": "A", "quarter": "2025-03-31", "currency": "JPY", "epsActual": 0}
    ]
    assert actual["meta"]["failed"] == ["B"]
    client.earnings_trend.return_value = yq.Result(
        {
            "A": [
                {
                    "period": "+1q",
                    "endDate": "2025-06-30",
                    "earningsEstimate": {
                        "avg": 1.25,
                        "earningsCurrency": "JPY",
                        "other": 42,
                    },
                }
            ]
        },
        {},
        "symbol",
    )
    trend = await query(host, "get_analyst_estimates", symbols=["A"], basis="non_gaap")
    client.earnings_trend.assert_awaited_once_with(["A"], basis="non_gaap")
    estimate = trend["data"][0]["earningsEstimate"]
    assert estimate["avg"] == 1.25 and estimate["earningsCurrency"] == "JPY"
    assert "other" not in estimate and trend["data"][0]["revenueEstimate"] is None


async def test_filings_and_news(research):
    host, client = research
    filing = {
        "date": "2025-04-10",
        "type": "10-Q",
        "edgarUrl": "https://example.org/filing",
        "exhibits": [{"type": "10-Q", "url": "https://example.org/report"}],
    }
    client.sec_filings.return_value = yq.Result(
        {"A": [filing, dict(filing, type="8-K")]}, {}, "symbol"
    )
    response = await query(
        host,
        "get_sec_filings",
        symbols=["A"],
        fields=["filingUrl", "documentUrl"],
        page_size=1,
    )
    assert response["data"][0]["filingUrl"] == filing["edgarUrl"]
    assert response["data"][0]["documentUrl"] == "https://example.org/report"
    page = await query(host, "get_result_page", cursor=response["meta"]["next_cursor"])
    assert page["data"][0]["type"] == "8-K"
    assert page["data"][0]["documentUrl"] is None
    client.sec_filings.assert_awaited_once()
    client.news.return_value = yq.Result(
        {
            "A": [
                {
                    "providerPublishTime": 1735689600,
                    "title": "News",
                    "relatedTickers": ["B"],
                }
            ]
        },
        {},
        "symbol",
    )
    articles = await query(host, "get_news", symbols=["A"])
    client.news.assert_awaited_once_with(["A"], limit=5)
    assert articles["data"][0]["providerPublishTime"] == "2025-01-01T00:00:00Z"
    assert articles["data"][0]["relatedTickers"] == ["B"]


@pytest.mark.parametrize(
    "args",
    [
        {"symbols": ["A", "B", "C"]},
        {"symbols": ["A"], "limit": 101},
        {"symbols": ["A"], "fields": ["private"]},
    ],
)
async def test_reject_before_network(research, args):
    host, client = research
    assert (await host.call_tool("get_news", args)).is_error
    client.news.assert_not_called()


async def test_discover_only_enabled_fields():
    server = create_server(
        settings=ServerSettings(tools=("get_quotes", "get_field", "search_fields"))
    )
    async with mcp.Client(server) as host:
        result = await query(host, "search_fields", query="yield", limit=1)
        assert (
            result["meta"]["source"] == "yahooquery"
            and result["meta"]["next_offset"] == 1
        )
        assert result["data"][0]["field"] == "dividendYield"
        detail = await query(
            host, "get_field", tool="get_quotes", field="trailingAnnualDividendYield"
        )
        assert "fraction" in detail["data"][0]["description"]
        assert not (await query(host, "search_fields", tool="get_price_history"))[
            "data"
        ]


async def test_quote_extensions_do_not_expand_default_rows(research):
    host, client = research
    client.quotes.return_value = yq.Result(
        {
            "A": {
                "dividendYield": 2,
                "trailingAnnualDividendYield": 0.01,
                "forwardPE": 42,
            }
        },
        {},
        "symbol",
    )
    default = await query(host, "get_quotes", symbols=["A"])
    assert "forwardPE" not in default["data"][0]
    selected = await query(
        host,
        "get_quotes",
        symbols=["A"],
        fields=["forwardPE", "dividendYield", "trailingAnnualDividendYield"],
    )
    row = selected["data"][0]
    assert (
        row["forwardPE"] == 42
        and row["dividendYield"] == 2
        and row["trailingAnnualDividendYield"] == 0.01
    )


async def test_discover_and_run_saved_screen(research):
    host, client = research
    result = await query(host, "search_screeners", query="Most Actives")
    assert any(row["name"] == "most_actives" for row in result["data"])
    operators = await query(host, "get_screen_fields", legacy=True)
    assert any(
        row["field"] == "dayvolume" and row["operators"] == ["gt"]
        for row in operators["data"]
    )
    for other in (
        {"regions": ["us"]},
        {"sort_by": "ticker"},
        {"criteria": ["region", "eq", "us"]},
    ):
        assert (
            await host.call_tool(
                "screen_instruments", {"saved": "most_actives", **other}
            )
        ).is_error
    client.screeners.assert_not_called()
    client.screeners.return_value = yq.Result(
        {"most_actives": [{"symbol": "A", "rank": 3}]}, {}, "screen"
    )
    page = await query(
        host, "screen_instruments", saved="most_actives", limit=1, offset=2
    )
    assert page["data"][0]["rank"] == 3 and page["meta"]["next_offset"] == 3
    client.screeners.assert_awaited_once_with(["most_actives"], limit=1, offset=2)


@pytest.mark.parametrize(
    ("sort", "key"),
    [("dayvolume", "regularMarketVolume"), ("intradaymarketcap", "marketCap")],
)
async def test_unverifiable_rank_preserves_provider_offset(research, sort, key):
    host, client = research
    client.screen.return_value = yq.Result(
        [{"symbol": "X", "rank": 1}, {"symbol": "Y", "rank": 2, key: 200}]
    )
    page = await query(
        host,
        "screen_instruments",
        regions=["us"],
        sort_by=sort,
        limit=2,
        fields=["name"],
    )
    assert client.screen.await_args.kwargs["sort_by"] == sort
    assert page["data"][0]["rank"] == 2 and page["data"][0][key] == 200
    assert len(page["data"]) == 1 and page["meta"]["next_offset"] == 2
    assert page["meta"]["warning"]
    assert page["meta"]["skipped"] == {"X": [key]}


async def test_suggest_metrics_and_report_nulls(research):
    host, client = research
    for name, args in [
        ("get_financial_metric", {"metric": "CapitalExpenditure"}),
        ("get_financials", {"symbols": ["A"], "metrics": ["CapitalExpenditure"]}),
    ]:
        resp = await host.call_tool(name, args)
        assert (
            resp.is_error
            and "CapitalExpenditureReported" in resp.content[0].text
            and "CapitalExpenditureCalculated" in resp.content[0].text
        )
    client.financials.assert_not_called()
    client.financials.return_value = yq.Result(
        {
            "A": [
                {
                    "metric": "TotalRevenue",
                    "asOfDate": "2025-01-01",
                    "periodType": "12M",
                    "restatedValue": 123,
                }
            ]
        },
        {},
        "symbol",
    )
    data = await query(host, "get_financials", symbols=["A"], metrics=["TotalRevenue"])
    assert data["data"][0]["reportedValue"] is None
    assert (
        data["data"][0]["restatedValue"] == 123
        and "reportedValue" in data["meta"]["warning"]
    )


@pytest.mark.parametrize(
    ("kind", "item", "key"),
    [
        ("earnings", {"ticker": "A", "dateisestimate": True}, "estimatedDate"),
        (
            "splits",
            {"ticker": "A", "old_share_worth": 1, "share_worth": 3},
            "newShares",
        ),
        ("ipo", {"ticker": "A", "exchange_short_name": "ABC"}, "exchange"),
        ("economic", {"country_code": "US", "econ_release": "Jobs"}, "release"),
    ],
)
async def test_calendars(research, kind, item, key):
    host, client = research
    time = "2025-02-07T15:00:00Z"
    client.calendar.return_value = yq.Result([dict(item, startdatetime=time)])
    data = await query(
        host, "get_calendar", kind=kind, start="2025-02-07", end="2025-02-08"
    )
    assert data["data"][0][key] and data["data"][0]["time"] == time


@pytest.mark.parametrize(
    ("tool", "method", "payload", "key", "value"),
    [
        (
            "get_ownership",
            "institution_ownership",
            [{"organization": "Example", "pctHeld": 0.03}],
            "pctHeld",
            0.03,
        ),
        (
            "get_insider_transactions",
            "insider_transactions",
            [{"filerName": "Example", "shares": 100}],
            "shares",
            100,
        ),
        (
            "get_fund_holdings",
            "fund_top_holdings",
            [{"sourceSymbol": "X", "holdingName": "Example"}],
            "sourceSymbol",
            "X",
        ),
        (
            "get_fund_profile",
            "fund_profile",
            {"feesExpensesInvestment": {"annualReportExpenseRatio": 0.01}},
            "expenseRatio",
            0.01,
        ),
        (
            "get_futures_chain",
            "futures_chain",
            [{"contractSymbol": "FUT"}],
            "contractSymbol",
            "FUT",
        ),
        (
            "get_related_symbols",
            "recommendations",
            {"recommendedSymbols": [{"symbol": "X"}]},
            "relatedSymbol",
            "X",
        ),
        (
            "get_option_expirations",
            "option_expirations",
            [{"expiration": "2025-01-17"}],
            "expiration",
            "2025-01-17",
        ),
    ],
)
async def test_symbol_identity(research, tool, method, payload, key, value):
    host, client = research
    getattr(client, method).return_value = yq.Result({"A": payload}, {}, "symbol")
    out = await query(host, tool, symbols=["A"], fields=[key])
    assert out["data"][0][key] == value and out["data"][0]["symbol"] == "A"
    getattr(client, method).assert_awaited_once_with(["A"])


async def test_explicit_expiration_and_date_filters(research):
    host, client = research
    for args in (
        {},
        {"expiration": "2025-02-30"},
        {"expiration": "2025-01-17T00:00:00Z"},
    ):
        assert (
            await host.call_tool("get_options", {"symbols": ["A"], **args})
        ).is_error
    client.options.assert_not_called()
    client.options.return_value = yq.Result(
        {
            "A": [
                {
                    "optionType": "calls",
                    "expiration": "2025-01-17",
                    "strike": 100,
                    "contractSymbol": "ABC",
                }
            ]
        },
        {},
        "symbol",
    )
    result = await query(
        host, "get_options", symbols=["A"], expiration="2025-01-17", fields=["bid"]
    )
    row = result["data"][0]
    assert row["optionType"] == "calls" and row["contractSymbol"] == "ABC"
    client.options.assert_awaited_once_with(["A"], expiration="2025-01-17")
    for args in (
        {"kind": "ipo", "symbols": ["A"]},
        {"kind": "splits", "country_code": "US"},
    ):
        assert (
            await host.call_tool(
                "get_calendar", dict(args, start="2025-01-01", end="2025-01-31")
            )
        ).is_error
    client.calendar.assert_not_called()


async def test_actions_without_bar_and_formatted_market_price(research):
    host, client = research
    history = yq.HistoryResult(yq.Result({"A": []}), "1d")
    history._actions["A"] = [
        {
            "event": "dividends",
            "timestamp": datetime(2025, 1, 1, tzinfo=UTC),
            "amount": 1,
            "barDate": None,
        }
    ]
    history.metadata["A"] = [{"currency": "EUR"}]
    client.history.return_value = history
    result = await query(host, "get_corporate_actions", symbols=["A"])
    assert (
        result["data"][0]["barDate"] is None and result["data"][0]["currency"] == "EUR"
    )
    assert "dividends" in client.history.await_args.kwargs["events"]
    client.market_summary.return_value = yq.Result(
        [{"symbol": "^AB", "regularMarketPrice": {"raw": 3, "fmt": "3.00"}}]
    )
    market = await query(host, "get_market_summary", market="US")
    assert market["data"][0]["regularMarketPrice"] == 3
