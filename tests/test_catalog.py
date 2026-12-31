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
    assert {"assetProfile", "financialsTemplate"} <= set(yq.summary_modules())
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


def test_metric_info_is_exact_and_independent():
    sga = "SellingGeneralAndAdministrativeExpenses"
    info = yq.metric_info("eq0yg")
    assert info == {
        "name": "StaffCosts",
        "id": "EQ0YG",
        "statement": "income_statement",
        "unit": "currency",
        "frequencies": ["annual", "quarterly", "trailing"],
        "aliases": [],
        "parents": {"N": sga, "B": sga, "I": sga, "V": "TotalExpenses"},
        "sections": {},
    }
    info["parents"].clear()
    assert yq.metric_parents("staff costs")["N"] == sga
    alias = yq.metric_info("operating cash flow")
    assert alias["aliases"] == ["OperatingCashFlow"]
    assert alias["name"] == "CashFlowFromOperatingActivitiesIndirect"
    assert yq.metric_info("BasicEPS")["unit"] == "perShare"
    assert yq.metric_info("OrdinarySharesNumber")["unit"] == "shares"
    assert yq.metric_info("PeRatio")["unit"] == "ratio"
    assert yq.metric_info("MarketCap")["parents"] == {}
    assert yq.metric_info("TotalAssets")["frequencies"] == ["annual", "quarterly"]


def test_template_groups_and_search():
    assert yq.metric_parents("NetInterestIncome") == {"B": None}
    assert yq.financial_metrics(
        "income_statement",
        template="B",
        query="net interest income",
        frequency="annual",
    ) == {"NetInterestIncome": "EQFK8"}
    assert not yq.financial_metrics(template="N", query="EQFK8")
    assert not yq.financial_metrics(template="N", frequency="monthly")
    assert yq.metric_children("EQYZU", template="N") == {
        "TotalCurrentAssets": "EQGNO",
        "TotalNonCurrentAssets": "EQLPU",
    }
    assert "CashAndCashEquivalents" in yq.metric_children("TotalAssets", template="B")
    assert yq.metric_children("StaffCosts", template="V") == {}
    section = yq.metric_info("AuditorFeesSupplemental")
    assert section["parents"]["N"] is None
    assert section["sections"]["N"].startswith("Income Statement Supplemental / ")
    with pytest.raises(ValueError, match="template"):
        yq.financial_metrics(template="X")
    with pytest.raises(ValueError, match="template"):
        yq.metric_children("TotalAssets", template=None)
    for term in ("", "revenue", "EQ0YG_12M", section["sections"]["N"]):
        with pytest.raises(ValueError, match="metric"):
            yq.metric_info(term)


def test_catalog_identities_and_parent_chains():
    import csv

    from yahooquery.fields import CATALOG, METRICS, TEMPLATES

    with CATALOG.open(encoding="utf-8", newline="") as source:
        rows = csv.DictReader(source)
        assert rows.fieldnames == [
            "statement",
            "metric",
            "yahoo_id",
            *TEMPLATES,
            "unit",
        ]
        assert list(rows) == list(METRICS.values())
    assert len(METRICS) == len(yq.financial_metrics()) == 1369
    for name, row in METRICS.items():
        info = yq.metric_info(name)
        assert info["name"] == yq.metric_info(row["yahoo_id"])["name"] == name
        assert all(yq.metric_info(alias) == info for alias in info["aliases"])
        assert info["unit"] in {"currency", "perShare", "shares", "ratio"}
        assert bool(info["parents"]) == (info["statement"] != "valuation")
        for code, parent in info["parents"].items():
            if parent is None:
                assert row[code] == "Top level" or code in info["sections"]
                continue
            assert yq.metric_children(parent, template=code)[name] == info["id"]
            seen = {name}
            ancestor = parent
            while ancestor:
                assert ancestor not in seen
                assert ancestor in FINANCIAL_FIELDS[info["statement"]]
                seen.add(ancestor)
                ancestor = yq.metric_parents(ancestor)[code]
