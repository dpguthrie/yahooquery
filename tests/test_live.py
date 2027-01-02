"""Opt-in checks for the public contracts that can change without notice."""

import os

import pytest

from yahooquery import Client

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.getenv("YAHOOQUERY_LIVE") != "1", reason="requires public Yahoo requests"
    ),
]


@pytest.mark.live_smoke
def test_public_history_and_quotes():
    with Client() as client:
        quotes = client.quotes(["AAPL", "MSFT"])
        bars = client.history(["AAPL", "MSFT"], period="5d")
    assert [q["symbol"] for q in quotes.to_records()] == ["AAPL", "MSFT"]
    for quote in quotes.data.values():
        assert quote["currency"] == "USD"
        assert quote["regularMarketPrice"] > 0
        assert quote["regularMarketTime"] > 0
    assert {row["symbol"] for row in bars.to_records()} == {"AAPL", "MSFT"}
    for rows in bars.data.values():
        dates = [row["date"] for row in rows]
        assert dates == sorted(set(dates))
        assert any(row["close"] is not None for row in rows)


def test_public_financial_templates():
    with Client() as client:
        result = client.financial_templates(["AAPL", "JPM", "MET"])
    assert [row["template"] for row in result.to_records()] == ["N", "B", "I"]


def test_public_screen_and_research():
    with Client() as client:
        matches = client.screeners("sp_500_etfs", limit=2, offset=1)
        reports = client.reports(report_type="Analyst Report", limit=2)
        ideas = client.trade_ideas(term="Long term", limit=2)
    assert [row["rank"] for row in matches.to_records()] == [2, 3]
    assert reports.data and all(
        r["report_type"] == "Analyst Report" for r in reports.data
    )
    assert ideas.data and all(r["term"] == "Long term" for r in ideas.data)


@pytest.mark.live_smoke
def test_public_financial_fields():
    with Client() as client:
        statements = client.income_statement(
            ["AAPL", "JPM", "MET"],
            metrics=["TotalRevenue", "NetInterestIncome", "NetPremiumsEarned"],
        )
        assets = client.balance_sheet(
            "AAPL", metrics="TotalAssets", frequency="quarterly"
        )
        cash = client.cash_flow(
            "AAPL", metrics="CashFlowFromOperatingActivitiesIndirect"
        )
    observed = {(row["symbol"], row["metric"]) for row in statements.to_records()}
    assert {
        ("AAPL", "annualTotalRevenue"),
        ("JPM", "annualNetInterestIncome"),
        ("MET", "annualNetPremiumsEarned"),
    } <= observed
    assert any(row.get("TotalAssets") for row in assets.to_records(layout="wide"))
    assert any(
        row.get("CashFlowFromOperatingActivitiesIndirect")
        for row in cash.to_records(layout="wide")
    )


def test_async_public_history_and_quotes():
    import asyncio

    from yahooquery import AsyncClient

    async def fetch():
        async with AsyncClient(workers=5) as client:
            return await asyncio.gather(
                client.history(["AAPL", "MSFT", "JPM", "MET", "GOOG"], period="5d"),
                client.quotes(["AAPL", "MSFT"]),
            )

    bars, quotes = asyncio.run(fetch())
    assert {r["symbol"] for r in bars.to_records()} == {
        "AAPL",
        "MSFT",
        "JPM",
        "MET",
        "GOOG",
    }
    assert [r["symbol"] for r in quotes.to_records()] == ["AAPL", "MSFT"]


@pytest.mark.live_smoke
def test_public_validation_and_omissions():
    missing = "YQTESTINVALID123456"
    with Client() as client:
        valid = client.validate(["aapl", missing])
        quotes = client.quotes(["aapl", missing])
    assert valid.data == {"AAPL": {"valid": True}, missing: {"valid": False}}
    assert list(quotes.data) == ["AAPL"] and list(quotes.errors) == [missing]


def test_public_short_futures_history():
    from datetime import UTC, datetime, timedelta

    end = datetime.now(UTC).date() - timedelta(days=1)
    start = end - timedelta(days=7)
    with Client() as client:
        short = client.history("ES=F", interval="1h", start=start, end=end)
        wide = client.history(
            "ES=F", interval="1h", start=start - timedelta(days=7), end=end
        )
    expected = {
        row["timestamp"]
        for row in wide.to_records()
        if start <= row["timestamp"].date() < end and row["close"] is not None
    }
    assert expected
    assert {
        row["timestamp"] for row in short.to_records() if row["close"] is not None
    } == expected


def test_public_bar_dates_and_actions():
    from datetime import date

    with Client() as client:
        spring = client.history(["ES=F", "AAPL"], start="2024-03-07", end="2024-03-13")
        holiday = client.history("AAPL", start="2024-11-27", end="2024-12-03")
        for interval in ("1d", "1wk", "1mo"):
            result = client.history(
                "AAPL", interval=interval, start="2023-01-01", end="2025-01-01"
            )
            assert (
                sum(row.get("dividends") is not None for row in result.to_records())
                == 8
            )
    for symbol in ("ES=F", "AAPL"):
        assert [r["date"] for r in spring.data[symbol]] == [
            date(2024, 3, d) for d in (7, 8, 11, 12)
        ]
    assert [r["date"] for r in holiday.to_records()] == [
        date(2024, 11, 27),
        date(2024, 11, 29),
        date(2024, 12, 2),
    ]


def test_international_statements_and_listings():
    symbols = ["7203.T", "SAP.DE", "0700.HK", "BHP.AX"]
    with Client() as client:
        result = client.income_statement(symbols, metrics=["TotalRevenue", "BasicEPS"])
        options = client.options("AAPL")
        contracts = options.to_records()
        expiry = contracts[0]["expiration"]
        one = client.options("AAPL", expiration=expiry)
    assert {r["symbol"] for r in result.to_records()} == set(symbols)
    assert len({r["currencyCode"] for r in result.to_records()}) > 1
    assert {r["expiration"] for r in one.to_records()} == {expiry}
    assert len({r["expiration"] for r in contracts}) > 1


def test_public_discovery():
    with Client() as client:
        sectors = client.sectors("technology")
        industries = client.industries("semiconductors")
        ratings = client.analyst_ratings("AAPL", limit=2)
        matches = client.lookup("Apple", asset_type="equity", limit=3)
        events = client.calendar(
            "economic", start="2026-12-01", end="2026-12-05", limit=2
        )
    assert sectors.to_records("topCompanies")[0]["sectorKey"] == "technology"
    assert industries.to_records("topCompanies")[0]["industryKey"] == "semiconductors"
    assert ratings.to_records()[0]["ticker"] == "AAPL"
    assert matches.data and all(row["quoteType"] == "equity" for row in matches.data)
    assert events.data and all("econ_release" in row for row in events.data)


def test_market_data():
    with Client() as client:
        assert client.market_status(market="GB").data[0]["id"] == "gb"
        assert client.market_summary(market="EUROPE").data[0]["symbol"]
        for kind in ("equity", "etf", "mutualfund"):
            rows = client.screen(
                ("all", ("region", "eq", "us"), ("intradayprice", "gt", 1)),
                asset_type=kind,
                limit=2,
                offset=2,
            ).data
            assert rows and all(row["quoteType"] == kind.upper() for row in rows)
        assert (
            client.shares_outstanding("AAPL", start="2025-01-01")
            .to_records()[0]["timestamp"]
            .tzinfo
        )
        assert client.option_expirations("AAPL").to_records()[0]["expiration"].tzinfo
        assert client.futures_chain("CL=F").to_records()[0]["contractSymbol"]
        assert client.earning_history("MSFT", basis="gaap").to_records()
        assert client.earnings_trend("MSFT", basis="non_gaap").to_records()
        assert client.resolve_isin("US0378331005").to_records()[0]["exchange"]
        assert client.lookup("USD", asset_type="currency", limit=1).data
        assert "researchReports" in client.search("AAPL", research=True).data
        earnings = client.calendar(
            "earnings", symbols=["AAPL", "MSFT"], start="2025-01-01", end="2026-01-01"
        )
        assert earnings.data and all(
            r["ticker"] in ("AAPL", "MSFT") for r in earnings.data
        )


def test_public_daily_end_is_exclusive():
    from datetime import date

    with Client() as client:
        result = client.history("BTC-USD", start="2025-05-05", end="2025-05-06")
    assert [r["date"] for r in result.to_records()] == [date(2025, 5, 5)]


@pytest.mark.parametrize("asset", ["equity", "etf", "mutualfund"])
def test_screen_metadata(asset):
    """Review new, removed or changed fields before exposing them to callers."""
    from yahooquery.endpoints import PUBLIC
    from yahooquery.screening import _catalog

    with Client() as client:
        groups = client._http.query(
            f"/ws/screeners/v1/finance/screener/instrument/{asset}/columns", host=PUBLIC
        )
    live = {
        f["fieldId"]: (f["responseField"], f["isPremium"], f["sortable"])
        for group in groups
        for f in group["fields"]
    }
    expected = {
        s.id: (
            "fullTimeEmployeesAnnual" if s.id == "fulltimeemployees.annual" else s.key,
            s.availability == "premium",
            s.provider_sortable == "1",
        )
        for s in _catalog()[asset].values()
    }
    assert live == expected


@pytest.mark.live_smoke
def test_public_record_screen():
    from yahooquery import Equity

    with Client() as client:
        result = client.screen(
            Equity.region == "us",
            Equity.market_cap > 10_000_000_000,
            Equity.trailing_pe.between(1, 100),
            sort_by=Equity.market_cap,
            limit=5,
        )
    assert result.verified_symbols
    caps = [
        row["market_cap"]
        for row in result.data
        if row["symbol"] in result.verified_symbols
    ]
    assert caps == sorted(caps, reverse=True)
