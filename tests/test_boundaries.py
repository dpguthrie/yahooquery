"""Regression cases from the second 3.0 implementation review."""

import asyncio
from datetime import date, datetime, timezone
from unittest.mock import AsyncMock

import pytest

from yahooquery import AsyncClient, ResponseError, Result, SessionError, YahooError
from yahooquery.financials import SCHEMA

from .conftest import chart, envelope, reply


def test_conflicting_repeated_and_malformed_quotes(client, session):
    session.request.side_effect = [
        reply(text="token"),
        envelope(
            "quoteResponse",
            [
                {"symbol": "A", "price": 1},
                {"symbol": "a", "price": 2},
                {"symbol": 123},
                None,
                {"symbol": "B", "price": 3},
                {"symbol": "b", "price": 3},
                {"symbol": "EXTRA"},
            ],
        ),
    ]
    result = client.quotes(["A", "B", "C"])
    assert result.data == {"B": {"symbol": "B", "price": 3}}
    assert list(result.errors) == ["A", "C"]
    assert all(isinstance(e, ResponseError) for e in result.errors.values())
    assert "conflict" in str(result.errors["A"]).lower()


def test_validation_is_boolean_and_anonymous(client, session):
    session.request.return_value = envelope(
        "symbolsValidation",
        [
            {
                "b": False,
                "A": "false",
                "D": 1,
                "C": None,
                "E": True,
                "F": True,
                "f": False,
            }
        ],
    )
    r = client.validate("A B C D E F G")
    assert r.data == {"B": {"valid": False}, "E": {"valid": True}}
    assert list(r.errors) == ["A", "C", "D", "F", "G"]
    assert "crumb" not in session.request.call_args.kwargs["params"]
    session.request.assert_called_once()


def test_validate_authentication_only_after_denial(client, session):
    session.request.side_effect = [
        reply(status=401),
        reply(text="abc"),
        envelope("symbolsValidation", [{"A": False}]),
    ]
    assert client.validate("A").data == {"A": {"valid": False}}
    assert session.request.call_args.kwargs["params"]["crumb"] == "abc"
    session.request.side_effect = [reply(status=429)]
    with pytest.raises(SessionError):
        client.validate("A")


def test_batch_parity_async():
    async def run():
        session = AsyncMock()
        session.request.side_effect = [
            envelope("symbolsValidation", [{"B": False, "A": "false"}]),
            reply(text="token"),
            envelope("quoteResponse", [{"symbol": 42}, {"symbol": "B"}]),
        ]
        async with AsyncClient(session=session) as c:
            for r in [await c.validate("A B"), await c.quotes("A B")]:
                assert list(r.data) == ["B"]
                assert isinstance(r.errors["A"], ResponseError)

    asyncio.run(run())


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_empty_validation_has_schema(engine, client, session):
    pytest.importorskip(engine)
    session.request.return_value = envelope("symbolsValidation", [])
    r = client.validate("A")
    with pytest.raises(YahooError):
        r.to_records()
    df = getattr(r, "to_" + engine)(allow_partial=True)
    assert list(df.columns) == ["symbol", "valid"]
    assert str(df["valid"].dtype).lower() == "boolean"


@pytest.mark.parametrize(
    "damage",
    [
        {"events": {"dividends": {"bad": {"amount": 3}}}},
        {"events": {"dividends": {"1": {"amount": "bad"}}}},
        {"events": {"splits": {"1": {"denominator": 2}}}},
        {"events": {"splits": {"9": True}}},
        {"events": {"dividends": {"99999999999999": {"amount": 1}}}},
        {"timestamp": "1"},
        {"meta": []},
        {"indicators": 3},
        {"indicators": {"quote": [{"close": ["bad"]}]}},
    ],
)
def test_bad_chart_is_local(damage, client, session):
    session.request.side_effect = [
        envelope("chart", [{**chart([1], close=[3]), **damage}]),
        envelope("chart", [chart([1], close=[7])]),
    ]
    r = client.history("A B")
    assert isinstance(r.errors["A"], ResponseError)
    assert r.data["B"][0]["close"] == 7


def test_late_bar_uses_exchange_date(client, session):
    t = datetime(2024, 3, 8, 21, 0, tzinfo=timezone.utc)
    session.request.return_value = envelope(
        "chart", [chart([int(t.timestamp())], close=[1])]
    )
    row = client.history("A").to_records()[0]
    assert row["timestamp"] == t and row["date"] == date(2024, 3, 8)


def test_duplicate_timestamp_conflict(client, session):
    session.request.return_value = envelope("chart", [chart([1, 1], close=[1, 2])])
    assert isinstance(client.history("A").errors["A"], ResponseError)


@pytest.mark.parametrize(
    "damage",
    [
        {"periodType": "3M"},
        {"currencyCode": []},
        {"restatedValue": {"raw": "oops"}},
        {"dataIdV2": "EQYZU"},
    ],
)
def test_conflicting_financial_metadata(client, session, damage):
    def series(extra):
        point = {"asOfDate": "2025-01-01", "restatedValue": {"raw": 3}, **extra}
        return envelope(
            "timeseries", [{"meta": {"type": ["EQT07_12M"]}, "EQT07_12M": [point]}]
        )

    session.request.side_effect = [series(damage), series({})]
    r = client.financials("A B", metrics="TotalRevenue")
    assert isinstance(r.errors["A"], ResponseError)
    assert r.to_records(layout="wide", allow_partial=True)[0]["TotalRevenue"] == 3


def test_shortcuts_are_statement_specific(client, session):
    with pytest.raises(ValueError, match="TotalRevenue"):
        client.balance_sheet("A", metrics="TotalRevenue")
    session.request.assert_not_called()
    session.request.return_value = envelope("timeseries", [])
    client.financials("A", metrics=["TotalAssets", "TotalRevenue"])
    assert session.request.call_args.kwargs["params"]["type"] == "EQYZU_12M,EQT07_12M"


def test_schema_is_not_a_layout():
    with pytest.raises(ValueError, match="financial"):
        Result({}, _key="symbol", _schema=SCHEMA.copy()).to_records(layout="wide")


def test_unexpected_quote_cannot_fill_another_batch(client, session):
    session.request.side_effect = [
        reply(text="token"),
        envelope("quoteResponse", [{"symbol": "S100"}, {"symbol": "S0"}]),
        envelope("quoteResponse", [{"symbol": "S0", "price": 99}]),
    ]
    result = client.quotes([f"S{i}" for i in range(101)])
    assert result.data == {"S0": {"symbol": "S0"}}
    assert len(result.errors) == 100
    assert isinstance(result.errors["S100"], ResponseError)


def test_validation_denied_twice(client, session):
    session.request.side_effect = [
        reply(status=403),
        reply(text="abc"),
        reply(status=403),
    ]
    with pytest.raises(SessionError):
        client.validate("A B")
    assert session.request.call_count == 3


def test_missing_and_invalid_screen_totals_are_distinct(client, session):
    page = {"start": 0, "quotes": [{"symbol": "AAPL"}], "count": 1}
    session.request.side_effect = [
        envelope("finance", [{**page, "id": "first", "total": "1"}]),
        envelope("finance", [{**page, "id": "second"}]),
    ]
    r = client.screeners(["first", "second"], limit=1)
    assert isinstance(r.errors["first"], ResponseError)
    assert r.data["second"] == [{"symbol": "AAPL", "rank": 1}]


@pytest.mark.parametrize(
    "invalid",
    [
        {"criteriaMeta": None},
        {"total": "1"},
        {"documents": [{"columns": [{"id": []}], "rows": [[1]]}]},
    ],
)
def test_invalid_visualization_metadata(client, session, invalid):
    page = {
        "criteriaMeta": {"offset": 0},
        "documents": [{"columns": [{"id": "id"}], "rows": [[1]]}],
        **invalid,
    }
    session.request.side_effect = [reply(text="token"), envelope("finance", [page])]
    with pytest.raises(ResponseError):
        client.reports(limit=1)


def test_malformed_news_item_is_local(client, session):
    session.request.side_effect = [
        reply({"news": [{"providerPublishTime": {}}]}),
        reply({"news": []}),
    ]
    r = client.news("A B", start=0)
    assert isinstance(r.errors["A"], ResponseError)
    assert r.data == {"B": []}


def test_wrong_chunk_cannot_supply_requested_metric(client, session):
    session.request.return_value = envelope(
        "timeseries", [{"meta": {"type": ["EQYZU_12M"]}}]
    )
    r = client.balance_sheet("AAPL")
    assert isinstance(r.errors["AAPL"], ResponseError)
    session.request.assert_called_once()


def test_event_series_preserves_original_names_and_dates(client, session):
    code = "sigdev_corporate_guidance"
    session.request.return_value = envelope(
        "timeseries",
        [
            {
                "meta": {"type": [code]},
                code: [None, {"sourceDate": "2024-01-01", "description": "guidance"}],
            }
        ],
    )
    result = client.corporate_events("A", guidance_only=True)
    assert result.to_records() == [
        {
            "symbol": "A",
            "metric": code,
            "sourceDate": date(2024, 1, 1),
            "description": "guidance",
        }
    ]
    with pytest.raises(ValueError, match="financial"):
        result.to_records(layout="wide")


def test_statement_alias_with_generator(client, session):
    session.request.return_value = envelope("timeseries", [])
    client.cash_flow(
        "MSFT",
        metrics=iter(["OperatingCashFlow", "CashFlowFromOperatingActivitiesIndirect"]),
    )
    assert session.request.call_args.kwargs["params"]["type"] == "EQ9RO_12M"


def test_ambiguous_daily_action_is_not_guessed(client, session):
    data = chart([100, 200], close=[1, 2])
    data["events"] = {"dividends": {"300": {"amount": 0.1}}}
    session.request.return_value = envelope("chart", [data])
    assert isinstance(client.history("A").errors["A"], ResponseError)


def test_empty_exchange_html(client, session):
    session.request.return_value = reply(text="")
    with pytest.raises(ResponseError):
        client.exchanges()
