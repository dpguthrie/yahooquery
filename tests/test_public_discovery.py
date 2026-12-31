import json

import pytest

from yahooquery import ResponseError

from .conftest import envelope, reply
from .test_parity import compare


@pytest.mark.parametrize(
    ("method", "key", "column"),
    [("sectors", "technology", "sectorKey"), ("industries", "software", "industryKey")],
)
def test_profiles(session, method, key, column):
    payload = {
        "key": key,
        "topCompanies": [{"symbol": "ABC", "marketWeight": {"raw": 0, "fmt": "0%"}}],
    }
    r = compare(
        session, method, [key], {}, [reply(text="test"), reply({"data": payload})]
    )
    assert r.to_records("topCompanies") == [
        {column: key, "symbol": "ABC", "marketWeight": 0}
    ]
    assert session.request.call_args.args[1].endswith(f"/{method}/{key}")


def test_partial_profiles(client, session):
    session.request.side_effect = [
        reply(text="test"),
        reply({"data": {"key": "energy"}}),
        reply({"data": {"key": "other"}}),
    ]
    r = client.sectors(["energy", "technology"])
    assert list(r.data) == ["energy"]
    assert isinstance(r.errors["technology"], ResponseError)


def ratings(offset, *symbols):
    items = [
        {"ticker": sym, "analyst": "Firm", "fin_score": {"raw": 0}} for sym in symbols
    ]
    return reply({"items": items, "offset": offset, "total": 6})


def test_ratings_pagination(session):
    r = compare(
        session,
        "analyst_ratings",
        ["aapl"],
        {"limit": 2, "offset": 4},
        [reply(text="test"), ratings(4, "AAPL"), ratings(5, "AAPL")],
    )
    assert [(row["rank"], row["fin_score"]) for row in r.to_records()] == [
        (5, 0),
        (6, 0),
    ]
    assert session.request.call_args.kwargs["params"]["offset"] == 5


@pytest.mark.parametrize(
    "bad_page",
    [ratings(0, "AAPL"), ratings(1, "MSFT"), reply({"offset": 1, "items": {}})],
)
def test_bad_later_ratings_discard_partial_symbol(client, session, bad_page):
    session.request.side_effect = [reply(text="test"), ratings(0, "AAPL"), bad_page]
    r = client.analyst_ratings("AAPL", limit=2)
    assert not r.data and isinstance(r.errors["AAPL"], ResponseError)


def instruments(start, symbols, kind="equity"):
    rows = [{"symbol": s, "quoteType": kind} for s in symbols]
    return envelope(
        "finance",
        [
            {
                "start": start,
                "lookupTotals": {"equity": 5},
                "total": len(rows),
                "documents": rows,
            }
        ],
    )


def test_lookup_uses_category_total(session):
    r = compare(
        session,
        "lookup",
        [" Apple "],
        {"asset_type": "equity", "limit": 5, "offset": 2},
        [reply(text="test"), instruments(2, ["A", "B"]), instruments(4, ["C"])],
    )
    assert [row["symbol"] for row in r.to_records()] == ["A", "B", "C"]
    params = session.request.call_args.kwargs["params"]
    assert (params["query"], params["start"], params["type"]) == ("Apple", 4, "equity")


@pytest.mark.parametrize(
    "bad_page",
    [
        instruments(1, ["A"]),
        instruments(0, ["A"], "etf"),
        instruments(0, [""]),
        instruments(0, ["A", "B"]),
    ],
)
def test_lookup_rejects_wrong_page(client, session, bad_page):
    session.request.side_effect = [reply(text="test"), bad_page]
    with pytest.raises(ResponseError):
        client.lookup("Apple", asset_type="equity", limit=1)


def test_economic_calendar(session):
    page = {
        "criteriaMeta": {"offset": 0},
        "total": 2,
        "documents": [
            {
                "columns": [
                    {"id": name}
                    for name in (
                        "startdatetime",
                        "econ_release",
                        "after_release_actual",
                    )
                ],
                "rows": [
                    ["2025-01-06T12:00:00Z", "CPI", "0%"],
                    ["2025-01-06T12:00:00Z", "PPI", None],
                ],
            }
        ],
    }
    r = compare(
        session,
        "calendar",
        ["economic"],
        {"start": "2025-01-01", "end": "2025-01-07"},
        [reply(text="test"), envelope("finance", [page])],
    )
    assert [row["after_release_actual"] for row in r.data] == ["0%", None]
    body = json.loads(session.request.call_args.kwargs["data"])
    assert body["entityIdType"] == "economic_event"
    assert body["query"]["operands"] == [
        {"operator": "gte", "operands": ["startdatetime", "2025-01-01"]},
        {"operator": "lt", "operands": ["startdatetime", "2025-01-07"]},
    ]


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_empty_tables(client, session, engine):
    pytest.importorskip(engine)
    session.request.side_effect = [
        reply(text="test"),
        ratings(0),
        instruments(0, []),
        envelope(
            "finance", [{"criteriaMeta": {"offset": 0}, "documents": [], "total": 0}]
        ),
    ]
    for result, columns in [
        (client.analyst_ratings("QQQ"), ["symbol", "rank", "analyst"]),
        (client.lookup("missing", asset_type="equity"), ["symbol", "quoteType"]),
        (
            client.calendar("economic", start="2025-01-01", end="2025-01-02"),
            ["econ_release", "country_code"],
        ),
    ]:
        frame = getattr(result, "to_" + engine)()
        assert len(frame) == 0 and list(frame.columns)[: len(columns)] == columns


@pytest.mark.parametrize(
    ("method", "arg", "opts"),
    [
        ("sectors", "../bad", {}),
        ("industries", "Bad/Key", {}),
        ("lookup", "  ", {}),
        ("lookup", "term", {"asset_type": "unknown"}),
        ("lookup", "term", {"offset": -1}),
        ("analyst_ratings", "A", {"limit": False}),
    ],
)
def test_bad_inputs_before_network(client, session, method, arg, opts):
    with pytest.raises(ValueError):
        getattr(client, method)(arg, **opts)
    session.request.assert_not_called()


def test_repeated_lookup_page(client, session):
    session.request.side_effect = [
        reply(text="test"),
        instruments(0, ["A", "B"]),
        instruments(2, ["A", "B"]),
    ]
    with pytest.raises(ResponseError, match="Repeated"):
        client.lookup("Apple", asset_type="equity", limit=4)


def test_repeated_analyst_page(client, session):
    def page_at(offset):
        return reply(
            {
                "items": [{"uuid": "firm-1", "ticker": "AAPL", "analyst": "Example"}],
                "offset": offset,
                "total": 2,
            }
        )

    session.request.side_effect = [reply(text="test"), page_at(0), page_at(1)]
    assert "AAPL" in client.analyst_ratings("AAPL").errors
