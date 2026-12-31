from datetime import UTC, date, datetime
from threading import Event

import pytest
from curl_cffi import requests

from yahooquery import Client, ResponseError, SessionError, YahooError
from yahooquery.constants import COUNTRIES
from yahooquery.transport import BASE

from .conftest import envelope, reply


def test_session_local_lazy_and_refresh(session):
    session.request.side_effect = [
        reply(text="expired"),
        reply(status=401),
        reply(text="fresh"),
        envelope("quoteResponse", [{"symbol": "AAPL"}]),
        envelope("quoteResponse", [{"symbol": "AAPL"}]),
    ]
    with Client(session=session, country="Canada", timeout=17) as c:
        session.request.assert_not_called()
        assert c.quotes("aapl").data == c.quotes(["AAPL"]).data
    session.close.assert_not_called()
    calls = session.request.call_args_list
    assert [calls[i].kwargs["params"]["crumb"] for i in [1, 3, 4]] == [
        "expired",
        "fresh",
        "fresh",
    ]
    assert "crumb" not in COUNTRIES["canada"]
    assert calls[1].kwargs["timeout"] == 17
    assert calls[1].kwargs["params"]["region"] == "CA"


def test_owned_consent(monkeypatch, session):
    monkeypatch.setattr(requests, "Session", lambda **kw: session)
    session.request.return_value = reply()
    session.request.return_value.url = "https://consent.yahoo.com/"
    with Client() as client, pytest.raises(SessionError, match="Consent"):
        client.quotes("aapl")
    session.close.assert_called_once_with()


@pytest.mark.parametrize("text", ["", "<html>", "Too Many Requests"])
def test_invalid_crumb(client, session, text):
    session.request.return_value = reply(text=text)
    with pytest.raises(SessionError):
        client.quotes("AAPL")
    session.request.assert_called_once()


def test_missing_and_reordered_quotes(session, client):
    session.request.side_effect = [
        reply(text="abc"),
        envelope(
            "quoteResponse", [{"symbol": "B", "price": 3}, {"symbol": "A", "price": 2}]
        ),
    ]
    r = client.quotes(["a", "MISSING", "B", "A"])
    assert list(r.data) == ["A", "B"]
    assert list(r.errors) == ["MISSING"]
    assert r.coverage.requested == ("A", "MISSING", "B")
    assert r.coverage.with_data == ("A", "B")
    assert r.coverage.failed == ("MISSING",)
    assert session.request.call_count == 2
    with pytest.raises(YahooError, match="MISSING"):
        r.to_records()
    assert r.to_records(allow_partial=True) == [
        {"symbol": "A", "price": 2},
        {"symbol": "B", "price": 3},
    ]
    assert session.request.call_args.kwargs["params"]["symbols"] == "A,MISSING,B"


def test_chunk_error_isolated(session, client):
    keys = [f"S{i}" for i in range(101)]
    session.request.side_effect = [
        reply(status=502),
        envelope("symbolsValidation", [{"S100": False}]),
    ]
    r = client.validate(keys)
    assert r.data == {"S100": {"valid": False}}
    assert list(r.errors) == keys[:-1]
    assert keys == [f"S{i}" for i in range(101)]


def test_parallel_identity(session):
    finished = Event()

    def respond(method, url, **kwargs):
        if url.endswith("FIRST"):
            assert finished.wait(timeout=3)
        else:
            finished.set()
        return envelope("finance", [{"symbol": url.split("/")[-1]}])

    session.request.side_effect = respond
    r = Client(session=session, workers=2).recommendations(["FIRST", "LAST"])
    assert list(r.data) == ["FIRST", "LAST"]
    assert r.data["FIRST"]["symbol"] == "FIRST"


def test_summary_sections(session, client):
    data = {
        "assetProfile": {"companyOfficers": [{"name": "A"}]},
        "calendarEvents": {"earningsDate": [{"raw": 61}, 636977076120]},
    }
    session.request.side_effect = [
        reply(text="token"),
        envelope("quoteSummary", [data]),
    ]
    r = client.summary("l&tfh.ns", modules=["assetProfile", "calendarEvents"])
    assert session.request.call_args.args[1].endswith("L%26TFH.NS")
    assert r.to_records("assetProfile.companyOfficers") == [
        {"symbol": "L&TFH.NS", "name": "A"}
    ]
    assert r.data["L&TFH.NS"]["calendarEvents"]["earningsDate"] == [
        datetime(1970, 1, 1, 0, 1, 1, tzinfo=UTC),
        636977076120,
    ]
    assert data["calendarEvents"]["earningsDate"][0] == {"raw": 61}


def test_summary_display_values_are_opt_in(client, session):
    with pytest.raises(ValueError, match="formatted"):
        client.summary("A", formatted="false")
    session.request.assert_not_called()
    cap = {"raw": 1200000, "fmt": "1.20M", "longFmt": "1,200,000"}
    response = envelope("quoteSummary", [{"price": {"marketCap": cap}}])
    session.request.side_effect = [reply(text="token"), response, response]
    assert client.price("A").data["A"]["marketCap"] == 1200000
    assert session.request.call_args.kwargs["params"]["formatted"] == "false"
    display = client.summary("A", formatted=True)
    assert display.data["A"]["price"]["marketCap"] == cap
    assert session.request.call_args.kwargs["params"]["formatted"] == "true"


def test_bad_data_keeps_symbol(client, session):
    session.request.side_effect = [
        reply(text="token"),
        reply(
            {"finance": {"error": {"code": "Not Found", "description": "bad ticker"}}}
        ),
        envelope(
            "quoteSummary", [{"earningsHistory": {"history": [{"epsActual": 2}]}}]
        ),
    ]
    r = client.summary("MISSING AAPL", "earningsHistory")
    assert r.errors["MISSING"].code == "Not Found"
    assert r.to_records("earningsHistory.history", allow_partial=True) == [
        {"symbol": "AAPL", "epsActual": 2}
    ]


@pytest.mark.parametrize("status", [401, 403, 429])
def test_fatal_stops_batch(client, session, status):
    session.request.return_value = reply(status=status)
    with pytest.raises(SessionError) as err:
        client.history(["A", "B"])
    assert err.value.status == status
    session.request.assert_called_once()


def test_programming_errors_propagate(client, session):
    session.request.side_effect = RuntimeError("unexpected")
    with pytest.raises(RuntimeError, match="unexpected"):
        client.history("A")


def test_bad_json_and_transport(client, session):
    session.request.side_effect = [reply(status=503), requests.RequestsError("secret")]
    r = client.history("X Y")
    assert isinstance(r.errors["X"], ResponseError)
    assert r.errors["X"].status == 503
    assert "secret" not in str(r.errors["Y"])


def test_options_incomplete(session, client):
    group = {"expirationDate": 0, "puts": [{"strike": {"raw": 5}}]}
    session.request.side_effect = [
        reply(text="crumb"),
        envelope("optionChain", [{"options": [{}, group]}]),
    ]
    r = client.options("X")
    assert r.data["X"] == [
        {
            "expiration": datetime(1970, 1, 1, tzinfo=UTC),
            "strike": 5,
            "optionType": "puts",
        }
    ]


def test_metrics(session, client):
    metric = "EQIBT_3M"
    value = 2**53 + 1
    point = {
        "asOfDate": "2025-01-01",
        "reportedValue": {"raw": {"parsedValue": str(value)}},
    }
    session.request.return_value = envelope(
        "timeseries",
        [
            {"meta": {"type": [metric]}, metric: [point, None, point]},
            {"meta": {"type": ["EQIBT_TTM"]}},
        ],
    )
    r = client.financials(
        "A", statement="valuation", metrics="MarketCap", trailing=True, start=0, end=100
    )
    params = session.request.call_args.kwargs["params"]
    assert params["type"] == "EQIBT_3M,EQIBT_TTM"
    assert (params["period1"], params["period2"]) == (0, 100)
    assert (
        r.data["A"]
        == [
            {
                "metric": "quarterlyMarketCap",
                "periodType": "3M",
                "asOfDate": date(2025, 1, 1),
                "reportedValue": value,
            }
        ]
        * 2
    )


def test_search_and_news(session, client):
    session.request.return_value = reply(
        {"quotes": [], "news": [{"providerPublishTime": 2}]}
    )
    assert client.news("A", limit=1, start=3).data == {"A": []}
    call = session.request.call_args
    assert call.args == ("GET", BASE + "/v1/finance/search")
    assert call.kwargs["params"]["newsCount"] == 1
    assert call.kwargs["params"]["quotesCount"] == 0


@pytest.mark.parametrize(
    ("method", "field", "payload"),
    [
        ("trending", "finance", [{"quotes": [{"symbol": "A"}]}]),
        ("market_summary", "marketSummaryResponse", [{"symbol": "A"}]),
        ("currencies", "currencies", [{"symbol": "A"}]),
    ],
)
def test_market(client, session, method, field, payload):
    session.request.return_value = envelope(field, payload)
    assert getattr(client, method)().data == [{"symbol": "A"}]


def test_exchanges(client, session):
    session.request.return_value = reply(
        text="<table><tr><th>Suffix</th></tr><tr><td>.L</td></tr></table>"
    )
    assert client.exchanges().data == [{"Suffix": ".L"}]


@pytest.mark.parametrize("values", ["", [], [" "], ["X,Y"], ".."])
def test_invalid_symbols(client, session, values):
    with pytest.raises(ValueError):
        client.quotes(values)
    session.request.assert_not_called()


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_price_shortcut(client, session, engine):
    pytest.importorskip(engine)
    session.request.side_effect = [
        reply(text="token"),
        envelope("quoteSummary", [{"price": {"regularMarketPrice": {"raw": 1}}}]),
        envelope("quoteSummary", [{"price": {"regularMarketPrice": {"raw": 2}}}]),
    ]
    df = getattr(client.price(["A", "B"]), "to_" + engine)()
    assert list(df["symbol"]) == ["A", "B"]
    assert list(df["regularMarketPrice"]) == [1, 2]
    assert session.request.call_count == 3


@pytest.mark.parametrize(
    ("method", "module", "section"),
    [
        ("company_officers", "assetProfile", "companyOfficers"),
        ("institution_ownership", "institutionOwnership", "ownershipList"),
        ("earning_history", "earningsHistory", "history"),
        ("fund_sector_weightings", "topHoldings", "sectorWeightings"),
        ("fund_top_holdings", "topHoldings", "holdings"),
        ("sec_filings", "secFilings", "filings"),
        ("key_stats", "defaultKeyStatistics", None),
    ],
)
def test_shortcut_matches_summary(client, session, method, module, section):
    row = {"symbol": "OTHER", "value": {"raw": 3}}
    module_data = {section: [row]} if section else row
    response = envelope("quoteSummary", [{module: module_data}])
    session.request.side_effect = [
        reply(text="token"),
        response,
        reply({}, status=404),
        response,
    ]
    result = getattr(client, method)(["A", "B"])
    assert result.errors["B"].status == 404
    assert session.request.call_args.kwargs["params"]["modules"] == module
    generic = client.summary("A", module)
    path = module + "." + section if section else module
    assert (
        result.to_records(allow_partial=True)
        == generic.to_records(path)
        == [{"symbol": "A", "sourceSymbol": "OTHER", "value": 3}]
    )


def test_fund_category_holdings(client, session):
    session.request.side_effect = [
        reply(text="token"),
        envelope(
            "quoteSummary", [{"topHoldings": {"stockPosition": 0.9, "holdings": []}}]
        ),
    ]
    assert client.fund_category_holdings("VTI").data == {"VTI": {"stockPosition": 0.9}}
