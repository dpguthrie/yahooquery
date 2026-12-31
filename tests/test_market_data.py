import json
from datetime import UTC, datetime

import pytest

from yahooquery import ResponseError

from .conftest import chart, envelope, reply
from .test_parity import compare


def screen_page(start, *symbols):
    return envelope(
        "finance",
        [
            {
                "start": start,
                "count": len(symbols),
                "total": 8,
                "quotes": [{"symbol": s, "quoteType": "ETF"} for s in symbols],
            }
        ],
    )


def test_custom_screen(session):
    expr = (
        "all",
        ("any", ("region", "eq", "us"), ("region", "eq", "ca")),
        ("intradayprice", "between", 0, 30),
    )
    result = compare(
        session,
        "screen",
        [expr],
        dict(asset_type="etf", offset=2, limit=3, descending=False),
        [reply(text="test"), screen_page(2, "A", "B"), screen_page(4, "B")],
    )
    assert [row["rank"] for row in result.data] == [3, 4, 5]
    payload = json.loads(session.request.call_args.kwargs["data"])
    assert (payload["offset"], payload["size"], payload["sortType"]) == (4, 1, "ASC")
    assert payload["query"]["operands"][1] == {
        "operator": "BTWN",
        "operands": ["intradayprice", 0, 30],
    }


@pytest.mark.parametrize(
    "criteria",
    [
        (),
        ("region", "eq", "usa"),
        ("region", "lt", 3),
        ("x", "eq", 5),
        ("intradayprice", "between", 2, 1),
        ("intradayprice", "gt", True),
        ("intradayprice", "eq", float("nan")),
        ("all", ("region", "eq", "us")),
        ("any",) * 55,
    ],
)
def test_rejects_bad_screen(client, session, criteria):
    with pytest.raises(ValueError):
        client.screen(criteria)
    session.request.assert_not_called()


def test_repeated_screen(client, session):
    session.request.side_effect = [
        reply(text="test"),
        screen_page(0, "A"),
        screen_page(1, "A"),
    ]
    with pytest.raises(ResponseError, match="Repeated"):
        client.screen(("region", "eq", "us"), asset_type="etf", limit=2)


def shares(**items):
    return envelope(
        "timeseries", [{"meta": {"symbol": ["A"], "type": ["shares_out"]}, **items}]
    )


def test_share_observations(session):
    r = compare(
        session,
        "shares_outstanding",
        ["A"],
        dict(start=0, end=3),
        [shares(timestamp=[1, 1, 1, 2], shares_out=[3, 3, 4, None])],
    )
    assert [(row["observation"], row["shares_out"]) for row in r.to_records()] == list(
        enumerate([3, 3, 4, None])
    )
    assert r.data["A"][0]["timestamp"].tzinfo is UTC
    assert "type" not in session.request.call_args.kwargs["params"]


@pytest.mark.parametrize(
    "bad",
    [
        dict(timestamp=[1]),
        dict(shares_out=[4]),
        dict(timestamp=[True], shares_out=[2]),
        dict(timestamp=[3], shares_out=[1.2]),
        dict(meta={"symbol": ["B"], "type": ["shares_out"]}),
    ],
)
def test_bad_shares(client, session, bad):
    session.request.return_value = shares(**bad)
    assert "A" in client.shares_outstanding("A", start=0).errors


def test_market_region(session):
    data = {
        "finance": {
            "marketTimes": [
                {"marketTime": [{"id": "gb", "status": "closed"}, {"id": "secondary"}]}
            ]
        }
    }
    result = compare(session, "market_status", [], dict(market="GB"), [reply(data)])
    assert len(result.data) == 2
    assert session.request.call_args.kwargs["params"]["region"] == "GB"


def test_wrong_region(client, session):
    session.request.return_value = reply(
        {"finance": {"marketTimes": [{"marketTime": [{"id": "us"}]}]}}
    )
    with pytest.raises(ResponseError):
        client.market_status(market="GB")


def test_option_dates(session):
    r = compare(
        session,
        "option_expirations",
        ["A"],
        {},
        [
            reply(text="test"),
            envelope(
                "optionChain",
                [{"underlyingSymbol": "A", "expirationDates": [0, 86400]}],
            ),
        ],
    )
    assert [row["expiration"].day for row in r.data["A"]] == [1, 2]
    assert "getAllData" not in session.request.call_args.kwargs["params"]


def test_contract_order(session):
    data = {
        "futuresChain": {
            "futures": ["X", "Y"],
            "futuresChainDetails": {
                "Y": {"expireDate": 120, "symbol": "Y", "contractSymbol": True}
            },
        }
    }
    r = compare(
        session,
        "futures_chain",
        ["ROOT"],
        {},
        [reply(text="test"), envelope("quoteSummary", [data])],
    )
    assert r.to_records() == [
        {"symbol": "ROOT", "contractSymbol": "X"},
        {"symbol": "ROOT", "contractSymbol": "Y", "expireDate": 120},
    ]


def test_explicit_eps(session):
    data = {"earningsHistoryNonGaap": {"history": [{"quarter": {"raw": 0}}]}}
    result = compare(
        session,
        "earning_history",
        ["A"],
        dict(basis="non_gaap"),
        [reply(text="test"), envelope("quoteSummary", [data])],
    )
    assert result.to_records()[0]["quarter"] == datetime(1970, 1, 1, tzinfo=UTC)
    assert (
        session.request.call_args.kwargs["params"]["modules"]
        == "earningsHistoryNonGaap"
    )


def test_no_basis_fallback(client, session):
    session.request.side_effect = [
        reply(text="test"),
        envelope("quoteSummary", [{"earningsTrend": {"trend": []}}]),
    ]
    assert "A" in client.earnings_trend("A", basis="gaap").errors


def test_isin_candidates(session):
    matches = [{"symbol": "A", "exchange": "NMS"}, {"symbol": "A.L", "exchange": "LSE"}]
    r = compare(
        session,
        "resolve_isin",
        ["us0378331005"],
        {},
        [
            reply({"quotes": matches}),
            reply(text="test"),
            envelope(
                "quoteResponse",
                [
                    {"symbol": "A.L", "currency": "GBp"},
                    {"symbol": "A", "currency": "USD"},
                ],
            ),
        ],
    )
    assert [(v["isin"], v["currency"]) for v in r.to_records()] == [
        ("US0378331005", "USD"),
        ("US0378331005", "GBp"),
    ]


@pytest.mark.parametrize(
    ("method", "args", "kwargs"),
    [
        ("calendar", ["economic"], dict(symbols="A", start=0, end=86400)),
        ("calendar", ["earnings"], dict(country_code="US", start=0, end=86400)),
        ("resolve_isin", ["US0378331006"], {}),
        ("resolve_isin", ["AAPL"], {}),
        ("market_summary", [], {"market": "INVALID"}),
        ("market_status", [], {"market": "EUROPE"}),
        ("earning_history", ["A"], {"basis": "invalid"}),
        ("search", ["A"], {"fuzzy": 1}),
    ],
)
def test_invalid_arguments(client, session, method, args, kwargs):
    with pytest.raises(ValueError):
        getattr(client, method)(*args, **kwargs)
    session.request.assert_not_called()


@pytest.mark.parametrize(
    ("kind", "options", "field", "key"),
    [
        ("earnings", {"symbols": "vod.l"}, "ticker", "VOD.L"),
        ("economic", {"country_code": "gb"}, "country_code", "GB"),
    ],
)
def test_calendar_filter(session, kind, options, field, key):
    page = {"criteriaMeta": {"offset": 0}, "documents": []}
    r = compare(
        session,
        "calendar",
        [kind],
        dict(options, start=0, end=86400),
        [reply(text="test"), envelope("finance", [page])],
    )
    assert r.data == []
    operands = json.loads(session.request.call_args.kwargs["data"])["query"]["operands"]
    assert {"operator": "eq", "operands": [field, key]} in operands
    assert "region" not in str(operands)


def test_local_actions(session):
    data = chart([100], close=[2])
    data["events"] = {
        "dividends": {
            "100": {"amount": 1, "date": 101},
            "110": {"amount": 0, "date": 111},
        }
    }
    r = compare(session, "history", ["A"], {}, [envelope("chart", [data])])
    assert r.metadata["A"] == [data["meta"]]
    assert r.data["A"][0]["dividends"] is None
    assert [row["timestamp"].timestamp() for row in r.actions().to_records()] == [
        101,
        111,
    ]


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_price_alignment(client, session, engine):
    pytest.importorskip(engine)
    session.request.side_effect = [
        envelope("chart", [chart([100], close=[1])]),
        envelope("chart", [chart([86500], close=[2])]),
    ]
    prices = client.history(["A", "B"]).prices()
    assert [(r["A"], r["B"]) for r in prices.to_records()] == [(1, None), (None, 2)]
    assert list(getattr(prices, "to_" + engine)().columns) == ["date", "A", "B"]


def test_metadata_conflict(client, session):
    a, b = chart([100], close=[1]), chart([200], close=[2])
    b["meta"]["exchangeTimezoneName"] = "UTC"
    session.request.side_effect = [envelope("chart", [a]), envelope("chart", [b])]
    r = client.history("A", interval="1m", start=0, end=604801)
    assert "A" in r.errors and not r.metadata and not r.actions().data


def test_separate_dividends(client, session):
    data = chart([100], close=[2])
    data["events"] = {"dividends": {"100": {"amount": 1}, "110": {"amount": 0}}}
    session.request.return_value = envelope("chart", [data])
    assert [
        row["dividends"] for row in client.dividends("A", start=0).to_records()
    ] == [1, 0]


def test_ambiguous_prices_and_intraday(client, session):
    session.request.return_value = envelope("chart", [chart([100, 110], close=[1, 2])])
    with pytest.raises(ValueError, match="Duplicate"):
        client.history("A").prices()
    assert len(client.history("A", period="1d", interval="1m").prices().data) == 2


def test_empty_share_history(client, session):
    session.request.return_value = shares()
    assert client.shares_outstanding("A", start=0).data == {"A": []}


def test_partial_price_errors(client, session):
    session.request.side_effect = [
        envelope("chart", [chart([1], close=[2], adjclose=[1])]),
        envelope("chart", [chart([2], close="bad")]),
    ]
    history = client.history(["A", "B"])
    result = history.prices("adjclose")
    assert result.errors == history.errors
    assert result.to_records(allow_partial=True)[0]["A"] == 1


def test_construct_history_from_existing_result():
    from yahooquery import HistoryResult, Result

    bars = HistoryResult(Result({"A": []}), "1d")
    assert bars.to_records() == []
    assert bars.actions().data == bars.metadata == {"A": []}


@pytest.mark.parametrize(
    ("kind", "options", "field", "unexpected"),
    [
        ("earnings", {"symbols": ["A", "B"]}, "ticker", "C"),
        ("economic", {"country_code": "GB"}, "country_code", "US"),
    ],
)
def test_calendar_rejects_unfiltered_results(
    client, session, kind, options, field, unexpected
):
    page = {
        "criteriaMeta": {"offset": 0},
        "total": 1,
        "documents": [{"columns": [{"id": field}], "rows": [[unexpected]]}],
    }
    session.request.side_effect = [reply(text="test"), envelope("finance", [page])]
    with pytest.raises(ResponseError, match=field):
        client.calendar(kind, start=0, end=86400, **options)


def test_dividend_order_uses_bars(client, session):
    data = chart([100, 86500], close=[2, 3])
    data["events"] = {
        "dividends": {"86500": {"amount": 2}, "100": {"amount": 1, "date": None}}
    }
    session.request.return_value = envelope("chart", [data])
    assert [r["dividends"] for r in client.dividends("A", start=0).to_records()] == [
        1,
        2,
    ]


@pytest.mark.parametrize(
    "expr",
    [
        ("sector", "eq", ""),
        ("industry", "eq", " x"),
        ("exchange", "eq", "nyq"),
        ("sector", "eq", 3),
        ("dayvolume", "gt", False),
        ("intradaymarketcap", "gte", 100),
        ("dayvolume", "gt", float("inf")),
    ],
)
def test_bad_equity_field(client, session, expr):
    with pytest.raises(ValueError):
        client.screen(expr)
    session.request.assert_not_called()


def test_equity_paging_and_asset_check(client, session):
    expr = (
        "all",
        ("exchange", "eq", "NMS"),
        ("industry", "eq", "Semiconductors"),
        ("dayvolume", "gt", 0),
    )
    for asset in ("etf", "mutualfund"):
        with pytest.raises(ValueError):
            client.screen(expr, asset_type=asset)
        for sort in ("dayvolume", "intradaymarketcap"):
            with pytest.raises(ValueError):
                client.screen(("region", "eq", "us"), asset_type=asset, sort_by=sort)
    session.request.assert_not_called()

    def page(pos, kind):
        return envelope(
            "finance",
            [
                dict(
                    start=pos,
                    count=1,
                    total=4,
                    quotes=[dict(symbol=f"A{pos}", quoteType=kind)],
                )
            ],
        )

    session.request.side_effect = [
        reply(text="crumb"),
        page(1, "EQUITY"),
        page(2, "EQUITY"),
        page(1, "EQUITY"),
        page(2, "ETF"),
    ]
    assert [r["rank"] for r in client.screen(expr, offset=1, limit=2).data] == [2, 3]
    with pytest.raises(ResponseError):
        client.screen(expr, offset=1, limit=2)
