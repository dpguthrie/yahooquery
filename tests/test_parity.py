"""Run the public methods against the same synthetic responses in both clients."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from yahooquery import AsyncClient, Client, ResponseError
from yahooquery.constants import COUNTRIES, SCREENERS

from .conftest import chart, envelope, reply
from .test_discovery import page

MODULES = {
    "price": "price",
    "key_stats": "defaultKeyStatistics",
    "asset_profile": "assetProfile",
    "calendar_events": "calendarEvents",
    "earnings": "earnings",
    "esg_scores": "esgScores",
    "financial_data": "financialData",
    "index_trend": "indexTrend",
    "industry_trend": "industryTrend",
    "major_holders": "majorHoldersBreakdown",
    "page_views": "pageViews",
    "quote_type": "quoteType",
    "share_purchase_activity": "netSharePurchaseActivity",
    "summary_detail": "summaryDetail",
    "summary_profile": "summaryProfile",
    "fund_performance": "fundPerformance",
    "fund_profile": "fundProfile",
    "fund_holding_info": "topHoldings",
    "company_officers": "assetProfile.companyOfficers",
    "earning_history": "earningsHistory.history",
    "earnings_trend": "earningsTrend.trend",
    "fund_ownership": "fundOwnership.ownershipList",
    "grading_history": "upgradeDowngradeHistory.history",
    "insider_holders": "insiderHolders.holders",
    "insider_transactions": "insiderTransactions.transactions",
    "institution_ownership": "institutionOwnership.ownershipList",
    "recommendation_trend": "recommendationTrend.trend",
    "sec_filings": "secFilings.filings",
    "fund_top_holdings": "topHoldings.holdings",
    "fund_bond_holdings": "topHoldings.bondHoldings",
    "fund_equity_holdings": "topHoldings.equityHoldings",
    "fund_bond_ratings": "topHoldings.bondRatings",
    "fund_sector_weightings": "topHoldings.sectorWeightings",
}


def compare(session, method, args, options, responses):
    # Replay positional fixtures in order. Separate scheduler tests cover concurrency.
    session.request.side_effect = list(responses)
    with Client(session=session, workers=1) as client:
        sync = getattr(client, method)(*args, **options)
    other = AsyncMock()
    other.request.side_effect = list(responses)

    async def run():
        async with AsyncClient(session=other, workers=1) as client:
            return await getattr(client, method)(*args, **options)

    result = asyncio.run(run())
    assert session.request.call_args_list == other.request.await_args_list
    assert not result.errors and not sync.errors
    assert result.data == sync.data
    return result


@pytest.mark.parametrize(("method", "path"), MODULES.items())
def test_summary_shortcuts(session, method, path):
    module, _, section = path.partition(".")
    raw = {"value": {"raw": 3}}
    payload = {module: {section: [raw]} if section else raw}
    result = compare(
        session,
        method,
        ["A"],
        {},
        [reply(text="token"), envelope("quoteSummary", [payload])],
    )
    assert result.to_records() == [{"symbol": "A", "value": 3}]
    assert session.request.call_args.kwargs["params"]["modules"] == module


@pytest.mark.parametrize(
    ("method", "kwargs", "code"),
    [
        ("income_statement", {"metrics": "TotalRevenue"}, "EQT07_12M"),
        ("balance_sheet", {"metrics": "TotalAssets"}, "EQYZU_12M"),
        (
            "cash_flow",
            {"metrics": "OperatingCashFlow", "frequency": "quarterly"},
            "EQ9RO_3M",
        ),
        ("valuation_measures", {"metrics": "MarketCap"}, "EQIBT_3M"),
        ("corporate_events", {"guidance_only": True}, "sigdev_corporate_guidance"),
    ],
)
def test_series_shortcuts(session, method, kwargs, code):
    point = {"asOfDate": "2025-03-31", "reportedValue": {"raw": 9}}
    payload = {"meta": {"symbol": ["A"], "type": [code]}, code: [point]}
    result = compare(
        session,
        method,
        ["A"],
        dict(kwargs, end="2025-04-01"),
        [envelope("timeseries", [payload])],
    )
    assert result.to_records()[0]["reportedValue"] == 9


@pytest.mark.parametrize(
    ("method", "args", "kwargs", "responses"),
    [
        (
            "options",
            ["A"],
            {},
            [
                reply(text="token"),
                envelope(
                    "optionChain",
                    [
                        {
                            "underlyingSymbol": "A",
                            "options": [{"puts": [{"strike": 12}]}],
                        }
                    ],
                ),
            ],
        ),
        ("trade_ideas", [], {"limit": 1}, [reply(text="token"), page(0, 1)]),
        (
            "calendar",
            ["ipo"],
            {"start": "2025-01-01", "end": "2025-01-05", "limit": 1},
            [reply(text="token"), page(0, 1)],
        ),
        ("news", ["A"], {}, [reply({"news": [{"title": "test"}]})]),
        ("search", ["A"], {}, [reply({"quotes": [{"symbol": "A"}]})]),
        ("currencies", [], {}, [envelope("currencies", [{"symbol": "USD"}])]),
        (
            "exchanges",
            [],
            {},
            [reply(text="<table><tr><th>Suffix</th></tr><tr><td>.L</td></tr></table>")],
        ),
        (
            "market_summary",
            [],
            {},
            [envelope("marketSummaryResponse", [{"symbol": "A"}])],
        ),
        ("trending", [], {}, [envelope("finance", [{"quotes": [{"symbol": "A"}]}])]),
        (
            "recommendations",
            ["A"],
            {},
            [
                envelope(
                    "finance",
                    [{"symbol": "A", "recommendedSymbols": [{"symbol": "B"}]}],
                )
            ],
        ),
        ("insights", ["A"], {}, [envelope("finance", [{"symbol": "A"}])]),
        (
            "fund_category_holdings",
            ["A"],
            {},
            [
                reply(text="token"),
                envelope("quoteSummary", [{"topHoldings": {"cashPosition": 1}}]),
            ],
        ),
        (
            "dividends",
            ["A"],
            {"start": 0, "end": 86400},
            [
                envelope(
                    "chart",
                    [
                        {
                            **chart([1], close=[10]),
                            "events": {"dividends": {"1": {"amount": 2}}},
                        }
                    ],
                )
            ],
        ),
    ],
)
def test_public_endpoints(session, method, args, kwargs, responses):
    assert compare(session, method, args, kwargs, responses).to_records()


@pytest.mark.parametrize("country", COUNTRIES)
def test_locale_is_per_client(session, country):
    session.request.return_value = envelope("finance", [{"quotes": []}])
    with Client(session=session, country=country) as client:
        client.trending()
    call = session.request.call_args
    assert call.args[1].endswith("/" + COUNTRIES[country]["region"])
    assert call.kwargs["params"] == COUNTRIES[country]


def test_named_screen_catalog(client, session):
    def respond(method, url, params, **kwargs):
        return envelope(
            "finance", [{"id": params["scrIds"], "start": 0, "count": 0, "quotes": []}]
        )

    session.request.side_effect = respond
    result = client.screeners(SCREENERS, limit=1)
    assert list(result.data) == list(SCREENERS)
    ids = [call.kwargs["params"]["scrIds"] for call in session.request.call_args_list]
    assert ids == [entry["id"] for entry in SCREENERS.values()]
    assert len(set(ids)) == len(SCREENERS)


def test_async_large_universe():
    symbols = [f"S{i}" for i in range(500)]

    async def respond(method, url, **kwargs):
        symbol = url.rsplit("/", 1)[-1]
        await asyncio.sleep(0)
        payload = chart([1], close=[int(symbol[1:])])
        payload["meta"]["symbol"] = symbol if symbol != "S211" else "S210"
        return envelope("chart", [payload])

    async def run():
        session = AsyncMock()
        session.request.side_effect = respond
        async with AsyncClient(session=session, workers=8) as client:
            return await client.history(symbols)

    result = asyncio.run(run())
    assert list(result.errors) == ["S211"]
    assert isinstance(result.errors["S211"], ResponseError)
    assert [r["close"] for r in result.to_records(allow_partial=True)] == [
        i for i in range(500) if i != 211
    ]


def test_financial_templates(session):
    layouts = [
        {"code": "N", "maxAge": 1},
        {"codeV2": "B", "code": "N"},
        {"code": "I", "codeV2": None},
        {"codeV2": "V"},
    ]
    result = compare(
        session,
        "financial_templates",
        [["a", "B", "C", "D", "A"]],
        {},
        [
            reply(text="token"),
            *(
                envelope("quoteSummary", [{"financialsTemplate": row}])
                for row in layouts
            ),
        ],
    )
    assert result.to_records() == [
        {"symbol": "A", "template": "N", "description": "Normal"},
        {"symbol": "B", "template": "B", "description": "Bank"},
        {"symbol": "C", "template": "I", "description": "Insurance company"},
        {"symbol": "D", "template": "V", "description": "Investment company"},
    ]
    assert session.request.call_args.kwargs["params"]["modules"] == "financialsTemplate"
