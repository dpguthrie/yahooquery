import pytest

import yahooquery as yq
from yahooquery.discovery import screen_query
from yahooquery.fields import FINANCIAL_FIELDS
from yahooquery.financials import select_metrics


def test_metric_search():
    assert yq.financial_metrics(query="eqt07") == {"TotalRevenue": "EQT07"}
    assert "TotalRevenue" in yq.financial_metrics(query="total REVENUE")
    assert "CashFlowFromOperatingActivitiesIndirect" in yq.financial_metrics(
        query="OperatingCashFlow"
    )
    assert not yq.financial_metrics("balance_sheet", query="EQT07")
    for statement, fields in FINANCIAL_FIELDS.items():
        catalog = yq.financial_metrics(statement)
        assert catalog == fields == select_metrics(list(catalog), statement)
        assert catalog is not fields
    with pytest.raises(ValueError, match="statement"):
        yq.financial_metrics("unknown")


def test_screen_operators_compile():
    labels = {
        "region": "us",
        "exchange": "NMS",
        "sector": "Energy",
        "industry": "Banks",
    }
    for field, operators in yq.screener_fields().items():
        for op in operators:
            values = (1, 2) if op == "between" else (labels.get(field, 1),)
            assert screen_query((field, op, *values))["operands"]


def test_local_catalogs_are_independent():
    assert "regularMarketPrice" in yq.quote_fields()
    assert "assetProfile" in yq.summary_modules()
    screens = yq.predefined_screeners()
    assert screens.pop("day_gainers")
    assert "day_gainers" in yq.predefined_screeners()
    yq.screener_fields().clear()
    assert "eq" in yq.screener_fields()["region"]


def test_period_and_asset_catalogs():
    assert yq.financial_metrics(frequency="monthly") == yq.financial_metrics(
        "valuation"
    )
    assert not yq.financial_metrics("balance_sheet", frequency="trailing")
    with pytest.raises(ValueError):
        yq.financial_metrics(frequency="daily")
    assert yq.screener_fields("etf") == yq.screener_fields("mutualfund")
    assert set(yq.screener_fields("etf")) == {"region", "intradayprice"}
    assert yq.screener_schema()["dayvolume"].unit == "shares"
    with pytest.raises(ValueError):
        yq.screener_schema("unknown")
