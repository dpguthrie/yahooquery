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
    for field, operators in yq.screener_fields().items():
        for op in operators:
            values = (
                ("us",) if field == "region" else (1, 2) if op == "between" else (1,)
            )
            assert screen_query((field, op, *values))["operands"]


def test_local_catalogs_are_independent():
    assert "regularMarketPrice" in yq.quote_fields()
    assert "assetProfile" in yq.summary_modules()
    screens = yq.predefined_screeners()
    assert screens.pop("day_gainers")
    assert "day_gainers" in yq.predefined_screeners()
    yq.screener_fields().clear()
    assert "eq" in yq.screener_fields()["region"]
