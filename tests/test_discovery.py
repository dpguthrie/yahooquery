import json
from copy import deepcopy

import pytest

from yahooquery import ResponseError, SessionError
from yahooquery.constants import VIZ_CONFIG

from .conftest import envelope, reply


def page(offset, count):
    return envelope(
        "finance",
        [
            {
                "criteriaMeta": {"offset": offset},
                "total": 500,
                "documents": [
                    {
                        "columns": [{"id": "id"}, {"id": "name"}],
                        "rows": [[i, "test"] for i in range(offset, offset + count)],
                    }
                ],
            }
        ],
    )


@pytest.mark.parametrize("limit", [1, 99, 100, 101, 150])
def test_exact_limits(session, client, limit):
    original = deepcopy(VIZ_CONFIG)
    session.request.side_effect = [reply(text="abc"), page(0, 100), page(100, 100)]
    result = client.reports(
        limit=limit, report_type=["Analyst Report", "Market Update"], sector="Energy"
    )
    assert [r["id"] for r in result.data] == list(range(limit))
    requests = session.request.call_args_list[1:]
    payloads = [json.loads(call.kwargs["data"]) for call in requests]
    assert all(
        c.args == ("POST", "https://query1.finance.yahoo.com/v1/finance/visualization")
        for c in requests
    )
    assert sum(p["size"] for p in payloads) == limit
    assert payloads[0]["entityIdType"] == "research_reports"
    query = payloads[0]["query"]
    assert query["operator"] == "and"
    assert query["operands"][0]["operator"] == "or"
    assert VIZ_CONFIG == original


def test_trade_filters(client, session):
    session.request.side_effect = [reply(text="abc"), page(7, 1)]
    client.trade_ideas(
        term="Long term", offset=7, limit=1, start="2024-01-01", end="2025-01-01"
    )
    payload = json.loads(session.request.call_args.kwargs["data"])
    assert payload["offset"] == 7
    assert payload["entityIdType"] == "trade_idea"
    assert payload["query"]["operands"] == [
        {"operator": "eq", "operands": ["term", "Long term"]},
        {"operator": "eq", "operands": ["is_active", "true"]},
        {"operator": "gte", "operands": ["startdatetime", "2024-01-01"]},
        {"operator": "lt", "operands": ["startdatetime", "2025-01-01"]},
    ]


def test_premium_no_fallback(client, session):
    session.request.side_effect = [
        reply(text="first"),
        reply(status=401),
        reply(text="second"),
        reply(status=401),
    ]
    with pytest.raises(SessionError):
        client.reports(premium=True)
    assert session.request.call_count == 4
    call = session.request.call_args
    assert call.args[1].endswith("/premium/visualization")
    assert json.loads(call.kwargs["data"])["entityIdType"] == "argus_reports"


def test_research_schema(client, session):
    response = page(0, 1)
    data = response.json.return_value["finance"]["result"][0]
    data["documents"][0]["columns"].pop()
    session.request.side_effect = [reply(text="abc"), response]
    with pytest.raises(ResponseError, match="width"):
        client.reports()


def test_screeners(session, client):
    def respond(method, url, params, **kwargs):
        start = params["start"]
        count = min(105 - start, params["count"])
        assert params["useRecordsResponse"] == "false"
        return envelope(
            "finance",
            [
                {
                    "start": start,
                    "count": count,
                    "total": 105,
                    "id": params["scrIds"],
                    "quotes": [{"symbol": str(i)} for i in range(start, start + count)],
                }
            ],
        )

    session.request.side_effect = respond
    names = ["sp_500_etfs", "new_screen"]
    r = client.screeners(names, limit=108, offset=2)
    assert list(r.data) == names
    assert len(r.to_records()) == 206
    assert r.to_records()[-1] == {"screen": "new_screen", "rank": 105, "symbol": "104"}
    assert session.request.call_count == 4


def test_nonadvancing_pages(client, session):
    session.request.return_value = envelope(
        "finance",
        [
            {
                "start": 0,
                "id": "test",
                "count": 1,
                "quotes": [{"symbol": "A"}],
                "total": 2,
            }
        ],
    )
    r = client.screeners("test", limit=2)
    assert not r.data and isinstance(r.errors["test"], ResponseError)
    assert session.request.call_count == 2


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"offset": -1},
        {"sector": []},
        {"start": "2024-01-02", "end": "2024-01-01"},
    ],
)
def test_invalid_filters(client, session, params):
    with pytest.raises(ValueError):
        client.reports(**params)
    session.request.assert_not_called()


@pytest.mark.parametrize(
    ("method", "params", "field", "key"),
    [
        ("company_360", {}, "finance", "symbol"),
        ("insights", {"premium": True}, "finance", "symbol"),
        ("technical_events", {}, "technicalEvents", "symbol"),
        ("portal", {}, "finance", "symbols"),
        ("fair_value", {}, "finance", "symbols"),
        ("value_analyzer", {}, "finance", "symbols"),
        ("value_analyzer", {"drilldown": True}, "finance", "symbol"),
        ("report", {}, "researchReportsOverlay", "reportId"),
        ("trade_idea", {}, "tradeIdeasOverlay", "ideaId"),
    ],
)
def test_premium_request_shapes(client, session, method, params, field, key):
    session.request.side_effect = [reply(text="example"), envelope(field, {"id": 1})]
    result = getattr(client, method)("TEST", **params)
    assert result.data and not result.errors
    call = session.request.call_args
    assert "/premium/" in call.args[1]
    assert call.kwargs["params"][key] == "TEST"
    assert call.kwargs["params"]["crumb"] == "example"


def test_premium_metadata_without_quotes_is_not_an_empty_screen(client, session):
    session.request.side_effect = [
        envelope(
            "finance",
            [
                {
                    "canonicalName": "RESTRICTED",
                    "isPremium": True,
                    "start": 0,
                    "count": 1,
                }
            ],
        ),
        envelope(
            "finance",
            [{"canonicalName": "PUBLIC", "quotes": [], "start": 0, "count": 0}],
        ),
    ]
    result = client.screeners(["restricted", "public"], limit=1)
    assert result.data == {"public": []}
    assert "premium" in str(result.errors["restricted"])
