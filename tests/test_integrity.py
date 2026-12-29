import pytest

from yahooquery import ResponseError, Result

from .conftest import chart, envelope, reply


@pytest.mark.parametrize(
    ("method", "field", "payload", "options", "auth"),
    [
        ("history", "chart", {"meta": {"symbol": "MSFT"}}, {}, False),
        ("price", "quoteSummary", {"price": {"symbol": "MSFT"}}, {}, True),
        ("quote_type", "quoteSummary", {"quoteType": {"symbol": "MSFT"}}, {}, True),
        ("options", "optionChain", {"underlyingSymbol": "MSFT"}, {}, True),
        ("options", "optionChain", {"quote": {"symbol": "MSFT"}}, {}, True),
        ("recommendations", "finance", {"symbol": "MSFT"}, {}, False),
        ("insights", "finance", {"symbol": "MSFT"}, {}, False),
        (
            "income_statement",
            "timeseries",
            {"meta": {"symbol": ["MSFT"], "type": ["EQT07_12M"]}},
            {"metrics": "TotalRevenue"},
            False,
        ),
        (
            "corporate_events",
            "timeseries",
            {
                "meta": {
                    "symbol": ["MSFT", "AAPL"],
                    "type": ["sigdev_corporate_guidance"],
                }
            },
            {"guidance_only": True},
            False,
        ),
    ],
)
def test_identity_at_response_boundary(
    client, session, method, field, payload, options, auth
):
    session.request.side_effect = ([reply(text="token")] if auth else []) + [
        envelope(field, [payload])
    ]
    result = getattr(client, method)("AAPL", **options)
    assert result.data == {}
    assert isinstance(result.errors["AAPL"], ResponseError)


def test_symbol_mismatch_on_later_window(client, session):
    ok = chart([1], close=[10])
    ok["meta"]["symbol"] = "aapl"
    wrong = chart([2], close=[33])
    wrong["meta"]["symbol"] = "MSFT"
    session.request.side_effect = [
        envelope("chart", [data]) for data in [ok, wrong, wrong, wrong]
    ]
    result = client.history("AAPL MSFT", interval="1m", start=0, end=604801)
    assert isinstance(result.errors["AAPL"], ResponseError)
    assert list(result.data) == ["MSFT"]


@pytest.mark.parametrize(
    "damage",
    [
        {"strike": True},
        {"volume": "bad"},
        {"expiration": 42},
        {"inTheMoney": 1},
        {"lastPrice": float("nan")},
    ],
)
def test_contract_fields(client, session, damage):
    session.request.side_effect = [
        reply(text="token"),
        envelope(
            "optionChain", [{"options": [{"expirationDate": 0, "calls": [damage]}]}]
        ),
    ]
    assert isinstance(client.options("AAPL").errors["AAPL"], ResponseError)


def test_bad_quote_keeps_valid_neighbor(client, session):
    session.request.side_effect = [
        reply(text="token"),
        envelope(
            "quoteResponse",
            [
                {"symbol": "A", "regularMarketPrice": "1.2"},
                {"symbol": "B", "regularMarketPrice": 0},
            ],
        ),
    ]
    result = client.quotes("A B")
    assert isinstance(result.errors["A"], ResponseError)
    assert result.to_records(allow_partial=True) == [
        {"symbol": "B", "regularMarketPrice": 0}
    ]


@pytest.mark.parametrize("engine", ["polars", "pandas"])
def test_nullable_core_columns(client, session, engine):
    pytest.importorskip(engine)
    session.request.side_effect = [
        reply(text="token"),
        envelope(
            "quoteResponse",
            [{"symbol": "A", "regularMarketPrice": None}, {"symbol": "B"}],
        ),
        reply({"news": []}),
    ]
    quotes = getattr(client.quotes("A B"), "to_" + engine)()
    assert str(quotes["regularMarketPrice"].dtype).lower() == "float64"
    assert str(quotes["regularMarketVolume"].dtype).lower() == "int64"
    news = getattr(client.search("A"), "to_" + engine)("news")
    assert len(news) == 0 and "uuid" in news.columns
    assert str(news["providerPublishTime"].dtype).lower() == "int64"
    nested = {"x": [1, 2]}
    df = getattr(Result([{"n": 2**80, "child": nested}, {}]), "to_" + engine)()
    assert df["n"][0] == 2**80 and df["child"][0] == nested
