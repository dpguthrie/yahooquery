"""Screen expressions, record projection and offline discovery."""

import json

import pytest

import yahooquery as yq

from .conftest import envelope, reply
from .test_parity import compare

E = yq.Equity


def page(start, *records, total=3):
    return envelope(
        "finance",
        [dict(start=start, count=len(records), total=total, records=list(records))],
    )


def test_catalog_examples_and_namespaces():
    for asset, namespace in (
        ("equity", E),
        ("etf", yq.ETF),
        ("mutualfund", yq.MutualFund),
    ):
        fields = yq.screen_fields(asset)
        assert {f["field"] for f in fields} == {
            n for n in vars(namespace) if not n.startswith("_")
        }
        for f in fields:
            attr = getattr(namespace, f["field"])
            assert attr.info() == f
            if f["operators"]:
                query = yq.Screen.from_filters([f["example"]], asset_type=asset)
                assert query.asset_type == asset
                assert query.fields == (attr.name,)
    assert {f["field"] for f in yq.screen_fields(query="P/E")} == {
        "trailing_pe",
        "pe_last_close",
    }
    assert yq.screen_fields(query="market cap")[0]["field"] == "market_cap"
    assert E.return_on_equity_pct.info()["unit"] == "percent"
    assert yq.screen_fields(query="roe")[0]["field"] == "return_on_equity_pct"
    assert {s["period"] for s in yq.screen_fields(query="revenue growth")} == {
        "ttm",
        "quarterly",
    }
    assert not yq.screen_fields(query="estimated revenue")
    assert (
        yq.screen_fields(query="estimated revenue", include_unavailable=True)[0][
            "availability"
        ]
        == "premium"
    )
    assert "Semiconductors" in E.industry.values(sector="Technology")
    assert "Semiconductors" not in E.industry.values(sector="Healthcare")
    E.exchange.values().clear()
    assert E.exchange.values(region="us")["NMS"] == "NasdaqGS"
    assert E.region.values()["us"] == "United States"


def test_typed_screen_parity_and_offsets(session):
    screen = yq.Screen(
        E.region.is_in(["us", "ca"]),
        E.revenue_growth_1y_pct > 15,
        (E.trailing_pe.between(0, 25)) | (E.return_on_equity_pct > 20),
    )
    screen2 = yq.Screen.from_filters(
        json.loads(json.dumps(screen.explain()))["filters"]
    )
    assert screen.explain() == screen2.explain()
    data = dict(region="us", totalRevenue1YrGrowthPercentLtm=16, marketCap=123.5)
    result = compare(
        session,
        "screen",
        [screen2],
        dict(fields=[E.name], sort_by=E.market_cap, limit=2, offset=1),
        [
            reply(text="crumb"),
            page(1, dict(data, ticker="A", peRatioLtm=25)),
            page(2, dict(data, ticker="B", returnOnEquityPercentLtm=20)),
        ],
    )
    assert result.symbols == ["A", "B"]
    assert result.verified_symbols == ["A"]
    assert result.unverified == {"B": ["trailing_pe", "return_on_equity_pct"]}
    assert result.total == 3 and not result.has_more
    assert result.to_records()[0]["name"] is None
    assert result.data[-1]["rank"] == 3
    args = session.request.call_args.kwargs
    assert args["params"]["useRecordsResponse"] == "true"
    body = json.loads(args["data"])
    assert body["sortField"] == "intradaymarketcap"
    assert body["query"]["operands"][1] == {
        "operator": "GT",
        "operands": ["totalrevenues1yrgrowth.lasttwelvemonths", 15],
    }
    assert body["query"]["operands"][0]["operator"] == "OR"
    assert body["offset"] == 2 and body["size"] == 1
    assert "companyshortname" in body["includeFields"]


@pytest.mark.parametrize("asset", [yq.ETF, yq.MutualFund])
def test_fund_screen(client, session, asset):
    session.request.side_effect = [
        reply(text="crumb"),
        page(0, dict(ticker="ABC", netExpenseRatio=0.05)),
    ]
    result = client.screen(asset.net_expense_ratio_pct < 0.1, limit=1)
    assert result.has_more and result.verified_symbols == ["ABC"]
    assert (
        json.loads(session.request.call_args.kwargs["data"])["quoteType"]
        == asset.__name__.upper()
    )


@pytest.mark.parametrize(
    "invalid",
    [
        lambda: E.sector == " Technology",
        lambda: E.price > True,
        lambda: E.volume < float("inf"),
        lambda: E.price.between(10, 1),
        lambda: E.region == "US",
        lambda: E.sector.is_in([]),
        lambda: E.sector.is_in("Technology"),
        lambda: E.price > 0 and E.price < 5,
        lambda: yq.Screen(E.price > 0, yq.ETF.price > 0),
        lambda: yq.Screen(*([E.price > 0] * 50)),
        lambda: yq.Screen.from_filters([{"field": "sector", "op": "gt", "value": 2}]),
        lambda: yq.Screen.from_filters([{"field": "sector", "op": "eq"}]),
        lambda: yq.Screen.from_filters([{"any": []}]),
        lambda: yq.Screen.from_filters(
            [{"field": "estimated_revenue_growth", "op": "lt", "value": 2}]
        ),
    ],
)
def test_invalid_before_network(session, client, invalid):
    with pytest.raises(yq.ScreenError):
        client.screen(invalid())
    session.request.assert_not_called()


def test_invalid_projection(client, session):
    for kwargs in (
        {"asset_type": "etf"},
        {"sort_by": E.name},
        {"fields": [yq.ETF.price]},
        {"fields": ["estimated_revenue_growth"]},
        {"fields": "name"},
    ):
        with pytest.raises(yq.ScreenError):
            client.screen(E.price > 0, **kwargs)
    session.request.assert_not_called()


@pytest.mark.parametrize(
    "rows",
    [[{}], [{"ticker": "X", "marketCap": True}], [{"ticker": "X"}, {"ticker": "X"}]],
)
def test_bad_screen_response(session, client, rows):
    session.request.side_effect = [reply(text="crumb"), page(0, *rows, total=len(rows))]
    with pytest.raises(yq.ResponseError):
        client.screen(E.market_cap > 10)


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_screen_frames(session, client, engine):
    pytest.importorskip(engine)
    session.request.side_effect = [reply(text="crumb"), page(0, total=0)]
    result = client.screen(E.return_on_equity_pct > -5, fields=[E.name])
    assert result.verified_symbols == [] and result.has_more is False
    assert list(getattr(result, f"to_{engine}")().columns) == [
        "rank",
        "symbol",
        "return_on_equity_pct",
        "name",
    ]


def test_industry_uses_literal_utf8(session):
    industry = "Software—Application"
    assert industry in E.industry.values(sector="Technology")
    result = compare(
        session,
        "screen",
        [E.industry == industry],
        dict(limit=1),
        [reply(text="crumb"), page(0, dict(ticker="ABC", industry=industry))],
    )
    args = session.request.call_args.kwargs
    assert industry.encode() in args["data"]
    assert args["headers"]["Content-Type"] == "application/json"
    assert result.verified_symbols == ["ABC"]
