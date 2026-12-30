"""Sparse or repeated provider data must remain distinguishable from a failure."""

from datetime import UTC, datetime

import pytest

from yahooquery import Client, ResponseError

from .conftest import chart, envelope, reply
from .test_parity import compare


def test_calendar_zero_estimate_and_absent_actual(session):
    events = {"earnings": {"earningsAverage": {"raw": 0}, "earningsActual": None}}
    result = compare(
        session,
        "calendar_events",
        ["A"],
        {},
        [reply(text="token"), envelope("quoteSummary", [{"calendarEvents": events}])],
    )
    assert result.data["A"]["earnings"] == {
        "earningsAverage": 0,
        "earningsActual": None,
    }


def test_holiday_gap_does_not_create_a_bar(session):
    data = chart([1732717800, 1732890600], close=[12, 12])
    result = compare(
        session,
        "history",
        ["A"],
        dict(start="2024-11-27", end="2024-11-30"),
        [envelope("chart", [data])],
    )
    assert [bar["date"].day for bar in result.data["A"]] == [27, 29]
    assert result.diagnostics().data == {"A": []}


def test_sparse_fund_prices(session):
    data = chart([1, 86401, 172801], close=[1, None, 50])
    result = compare(session, "history", ["FUND"], {}, [envelope("chart", [data])])
    assert [r["close"] for r in result.to_records()] == [1, None, 50]
    assert [r["issue"] for r in result.diagnostics().to_records()] == ["missing_close"]


def test_analyst_history_keeps_original_dates(session):
    old = {"firm": "Example", "epochGradeDate": 1293840000, "toGrade": "Hold"}
    summary = {"upgradeDowngradeHistory": {"history": [old]}}
    result = compare(
        session,
        "grading_history",
        ["A"],
        {},
        [reply(text="token"), envelope("quoteSummary", [summary])],
    )
    assert result.data["A"][0]["epochGradeDate"] == datetime(2011, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize("expiry", [None, 86400])
def test_specific_expiry_must_be_verifiable(client, session, expiry):
    group = {"expirationDate": expiry, "calls": [{"strike": 10}]}
    session.request.side_effect = [
        reply(text="token"),
        envelope("optionChain", [{"options": [group]}]),
    ]
    result = client.options("A", expiration=0)
    assert isinstance(result.errors["A"], ResponseError)
    assert not result.data


def test_duplicate_articles_keep_symbol_and_order(session):
    story = {"uuid": "one", "providerPublishTime": 1}
    result = compare(
        session,
        "news",
        ["A B"],
        {},
        [reply({"news": [story, story]}), reply({"news": [story]})],
    )
    assert [(r["symbol"], r["uuid"]) for r in result.to_records()] == [
        ("A", "one"),
        ("A", "one"),
        ("B", "one"),
    ]


def test_history_per_call_dedup_and_failure_recovery(session):
    session.request.side_effect = [
        reply({}, status=503),
        envelope("chart", [chart([1], close=[3])]),
    ]
    with Client(session=session, retries=0) as client:
        assert client.history("A a").errors["A"].status == 503
        result = client.history(["a", "A"])
    assert [row["close"] for row in result.to_records()] == [3]
    assert session.request.call_count == 2
