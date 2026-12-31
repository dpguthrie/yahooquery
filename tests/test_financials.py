from datetime import date

import pytest

from yahooquery import ResponseError, Result, YahooError
from yahooquery.fields import FINANCIAL_FIELDS

from .conftest import envelope, reply


def series(code, *points):
    return {"meta": {"type": [code]}, code: list(points)}


def point(amount, **kwargs):
    return {"asOfDate": "2025-03-31", "restatedValue": {"raw": amount}, **kwargs}


def test_all_templates_and_no_legacy_requests(client, session):
    session.request.return_value = envelope("timeseries", [])
    r = client.financials("AAPL", "all", trailing=True)
    assert r.data == {"AAPL": []}
    batches = [
        c.kwargs["params"]["type"].split(",") for c in session.request.call_args_list
    ]
    assert all(len(batch) <= 500 for batch in batches)
    fields = [code for batch in batches for code in batch]
    unique = {
        f"{code}_{period}"
        for name, group in FINANCIAL_FIELDS.items()
        for code in group.values()
        for period in (["12M"] if name == "balance_sheet" else ["12M", "TTM"])
    }
    assert len(fields) == len(unique) == 1369 + 810
    assert set(fields) == unique
    assert {
        "EQT07_12M",
        "EQFK8_12M",
        "EQX8C_12M",
        "EQYZU_12M",
        "EQ9RO_TTM",
        "EQIBT_12M",
    } <= unique


def test_legacy_aliases_use_current_ids(client, session):
    session.request.side_effect = [
        reply(text="token"),
        *[envelope("timeseries", []) for _ in range(3)],
    ]
    client.income_statement(
        "AAPL", metrics=["NetIncome", "OperatingIncome"], premium=True
    )
    assert session.request.call_args.kwargs["params"]["type"] == "EQ7WE_12M,EQIEA_12M"
    client.cash_flow("MSFT", metrics="OperatingCashFlow", frequency="quarterly")
    assert session.request.call_args.kwargs["params"]["type"] == "EQ9RO_3M"
    client.valuation_measures("MSFT", metrics="MarketCap", frequency="monthly")
    assert session.request.call_args.kwargs["params"]["type"] == "EQIBT_1M"


@pytest.mark.parametrize(
    "options",
    [
        {"statement": "invalid"},
        {"metrics": "annualTotalRevenue"},
        {"frequency": "unknown"},
        {"statement": "balance_sheet", "frequency": "trailing"},
    ],
)
def test_validate_before_fetch(client, session, options):
    with pytest.raises(ValueError):
        client.financials("AAPL", **options)
    session.request.assert_not_called()


def test_later_chunk_failure_discards_partial_statement(client, session):
    session.request.side_effect = [
        envelope("timeseries", [series("EQSA9_12M", point(10))]),
        reply({}, status=500),
    ]
    r = client.balance_sheet("AAPL")
    assert r.errors["AAPL"].status == 500 and not r.data


def test_unexpected_series_and_bad_points_are_symbol_errors(client, session):
    session.request.side_effect = [
        envelope("timeseries", [series("unexpected", point(42))]),
        envelope("timeseries", [series("EQT07_12M", {"asOfDate": "2024-01-01"})]),
        envelope("timeseries", [series("EQT07_12M", None)]),
    ]
    r = client.financials(["A", "B", "C"], metrics="TotalRevenue")
    assert r.data == {"C": []}
    assert all(isinstance(r.errors[k], ResponseError) for k in ["A", "B"])


def test_wide_period_currency_and_basis(client, session):
    session.request.return_value = envelope(
        "timeseries",
        [
            series(
                "EQT07_3M",
                None,
                point(0, reportedValue={"raw": 5}),
                point(9, currencyCode="EUR"),
            ),
            series("EQBQ4_3M", point({"parsedValue": "1.5"})),
            series("EQT07_TTM", point(33)),
        ],
    )
    r = client.financials(
        ["A", "B"],
        metrics=["TotalRevenue", "BasicEPS"],
        frequency="quarterly",
        trailing=True,
    )
    assert len(r.to_records()) == 8
    rows = r.to_records(layout="wide")
    assert len(rows) == 8 and rows[4]["symbol"] == "B"
    assert rows[0] == dict(
        symbol="A",
        asOfDate=date(2025, 3, 31),
        currencyCode=None,
        periodType="3M",
        valueType="reportedValue",
        TotalRevenue=5,
    )
    assert rows[1]["valueType"] == "restatedValue"
    assert rows[1]["TotalRevenue"] == 0 and rows[1]["BasicEPS"] == 1.5
    assert rows[2]["currencyCode"] == "EUR" and rows[2]["TotalRevenue"] == 9
    assert rows[3]["periodType"] == "TTM" and rows[3]["TotalRevenue"] == 33
    assert r.to_records()[0]["metric"] == "quarterlyTotalRevenue"
    assert session.request.call_count == 2


def test_invalid_layout_and_duplicate_cells(client, session):
    session.request.return_value = envelope(
        "timeseries", [series("EQT07_12M", point(4), point(5))]
    )
    r = client.income_statement("A", metrics="TotalRevenue")
    assert len(r.to_records()) == 2
    with pytest.raises(ValueError, match="Duplicate"):
        r.to_records(layout="wide")
    with pytest.raises(ValueError, match="financial"):
        Result([]).to_records(layout="wide")
    with pytest.raises(ValueError, match="layout"):
        r.to_records(layout="tall")


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_frame_layout_and_partial_data(client, session, engine):
    pytest.importorskip(engine)
    amount = 2**53 + 1
    session.request.side_effect = [
        envelope("timeseries", [series("EQT07_12M", point(amount))]),
        reply({}, status=404),
        envelope("timeseries", []),
    ]
    r = client.income_statement(["A", "B"], metrics="TotalRevenue")
    convert = getattr(r, "to_" + engine)
    with pytest.raises(YahooError, match="B"):
        convert(layout="wide")
    long = convert(allow_partial=True)
    assert list(long["metric"]) == ["annualTotalRevenue"]
    assert int(long["restatedValue"][0]) == amount
    wide = convert(layout="wide", allow_partial=True)
    keys = ["symbol", "asOfDate", "periodType", "currencyCode", "valueType"]
    assert list(wide.columns) == [*keys, "TotalRevenue"]
    assert int(wide["TotalRevenue"][0]) == amount
    empty = client.balance_sheet("A", metrics="TotalAssets")
    assert list(getattr(empty, "to_" + engine)(layout="wide").columns) == keys
    assert session.request.call_count == 3


def test_statement_coverage_and_latest_quarter(session):
    from .test_parity import compare

    latest = point(0, asOfDate="2026-09-30")
    payload = envelope(
        "timeseries",
        [series("EQT07_3M", point(3), latest), series("EQBQ4_3M", point(2))],
    )
    r = compare(
        session,
        "financials",
        ["A B"],
        dict(
            metrics=["TotalRevenue", "BasicEPS", "TotalAssets"],
            end="2026-10-01",
            frequency="quarterly",
            trailing=True,
        ),
        [payload, envelope("timeseries", [])],
    )
    assert r.unsupported == ["trailingTotalAssets"]
    assert r.missing["A"] == [
        "quarterlyTotalAssets",
        "trailingTotalRevenue",
        "trailingBasicEPS",
    ]
    assert len(r.missing["B"]) == 5
    assert r.coverage.with_data == ("A",)
    assert r.coverage.empty == ("B",)
    assert not r.coverage.failed
    assert "EQYZU_TTM" not in session.request.call_args.kwargs["params"]["type"]
    assert r.to_records(layout="wide")[-1]["TotalRevenue"] == 0
    assert "BasicEPS" not in r.to_records(layout="wide")[-1]


def test_monthly_and_failed_symbol_coverage(client, session):
    with pytest.raises(ValueError, match="monthly"):
        client.income_statement("A", frequency="monthly")
    session.request.assert_not_called()
    session.request.return_value = reply({}, status=404)
    r = client.financials("A", frequency="monthly", metrics=["MarketCap", "NetIncome"])
    assert session.request.call_args.kwargs["params"]["type"] == "EQIBT_1M"
    assert r.unsupported == ["monthlyNetIncomeAfterNonControllingMinorityInterests"]
    assert r.missing == {} and r.errors["A"].status == 404


def test_financial_template_errors_keep_successes(client, session):
    session.request.side_effect = [
        reply(text="token"),
        envelope("quoteSummary", [{"financialsTemplate": {"code": "B"}}]),
        envelope("quoteSummary", [{}]),
        envelope("quoteSummary", [{"financialsTemplate": None}]),
        envelope(
            "quoteSummary", [{"financialsTemplate": {"codeV2": "X", "code": "N"}}]
        ),
        envelope("quoteSummary", [{"financialsTemplate": {"code": []}}]),
    ]
    result = client.financial_templates("A B C D E")
    assert result.data == {"A": {"template": "B", "description": "Bank"}}
    assert list(result.errors) == ["B", "C", "D", "E"]
    assert all(isinstance(error, ResponseError) for error in result.errors.values())
    assert result.to_records(allow_partial=True)[0]["symbol"] == "A"


def test_layout_does_not_limit_statement_coverage(client, session):
    # Yahoo can return investment-company rows even when the layout code is B.
    session.request.side_effect = [
        reply(text="token"),
        envelope("quoteSummary", [{"financialsTemplate": {"code": "B"}}]),
        envelope("timeseries", [series("EQ77G_12M", point(10))]),
    ]
    assert client.financial_templates("A").data["A"]["template"] == "B"
    result = client.income_statement("A")
    assert result.to_records()[0]["metric"] == "annualAccountingFees"
    assert "EQ77G_12M" in session.request.call_args.kwargs["params"]["type"].split(",")
