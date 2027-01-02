import sys

import pytest

from yahooquery import Result, YahooError

from .conftest import chart, envelope


@pytest.mark.parametrize("name", ["pandas", "polars"])
def test_missing_adapter(monkeypatch, name):
    monkeypatch.setitem(sys.modules, name, None)
    with pytest.raises(ImportError, match=r"yahooquery\[" + name + r"\]"):
        getattr(Result([]), "to_" + name)()


@pytest.mark.parametrize("name", ["pandas", "polars"])
def test_adapter(client, session, name):
    pytest.importorskip(name)
    huge = 2**53 + 1
    session.request.return_value = envelope(
        "chart", [chart([1, 2], close=[2, 3], volume=[huge, None])]
    )
    result = client.history(["A", "B"])
    client.close()
    df = getattr(result, "to_" + name)()
    assert list(df["symbol"]) == ["A", "A", "B", "B"]
    assert int(df["volume"][0]) == huge
    assert list(df["close"]) == [2, 3, 2, 3]
    assert session.request.call_count == 2
    result.errors["C"] = YahooError("bad")
    with pytest.raises(YahooError, match="C"):
        getattr(result, "to_" + name)()
    assert getattr(result, "to_" + name)(allow_partial=True).shape == df.shape


def test_frame_parity(session, client):
    pd = pytest.importorskip("pandas")
    pl = pytest.importorskip("polars")
    session.request.return_value = envelope("chart", [])
    r = client.history("A")
    a, b = r.to_pandas(), r.to_polars()
    assert a.empty and b.is_empty()
    assert list(a.columns) == b.columns
    assert a.volume.dtype == pd.Int64Dtype() and b.schema["volume"] == pl.Int64
    assert b.schema["timestamp"] == pl.Datetime(time_zone="UTC")


def test_no_silent_adapter_error(monkeypatch):
    pd = pytest.importorskip("pandas")

    def fail(*args, **kwargs):
        raise RuntimeError("conversion failed")

    monkeypatch.setattr(pd, "DataFrame", fail)
    with pytest.raises(RuntimeError, match="conversion failed"):
        Result([{"a": 1}]).to_pandas()


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_mixed_financial_precision(engine):
    pytest.importorskip(engine)
    # Mixing an EPS fraction with a market cap must not round the latter.
    huge = 2**53 + 1
    result = Result([{"reportedValue": huge}, {"reportedValue": 0.125}])
    table = getattr(result, "to_" + engine)()
    assert int(table["reportedValue"][0]) == huge
    assert table["reportedValue"][1] == 0.125


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_projection_preserves_parent_and_child_without_mutating_source(engine):
    pytest.importorskip(engine)
    holding = {"symbol": "AAPL", "weight": 0.06}
    result = Result({"FUND": {"holdings": [holding]}}, _key="symbol")
    frame = getattr(result, "to_" + engine)("holdings")
    assert list(frame["symbol"]) == ["FUND"]
    assert list(frame["sourceSymbol"]) == ["AAPL"]
    assert result.to_records("holdings") == [
        {"symbol": "FUND", "weight": 0.06, "sourceSymbol": "AAPL"}
    ]
    assert holding == {"symbol": "AAPL", "weight": 0.06}


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_multi_symbol_table_matches_records(client, session, engine):
    pytest.importorskip(engine)
    prices = [1.0, None, 2.5]
    session.request.return_value = envelope("chart", [chart([1, 2, 3], close=prices)])
    bars = client.history(["A", "B"], interval="1h")
    records = bars.to_records()
    frame = getattr(bars, "to_" + engine)()
    assert list(frame["symbol"]) == [row["symbol"] for row in records]
    assert list(frame["timestamp"]) == [row["timestamp"] for row in records]
    assert [float(frame["close"][i]) for i in (0, 2, 3, 5)] == [1, 2.5, 1, 2.5]
    records[0]["close"] = 0
    assert bars.data["A"][0]["close"] == 1.0


def test_keyed_coverage():
    from yahooquery import Coverage, HistoryResult
    from yahooquery.result import keyed_result

    result = keyed_result(
        ["MISSING", "ZERO", "EMPTY", "NO", "FAILED"],
        {
            "EMPTY": [],
            "NO": {"valid": False},
            "ZERO": [{"close": 0}],
            "FAILED": YahooError("unavailable"),
        },
        "symbol",
    )
    assert result.coverage == Coverage(
        ("MISSING", "ZERO", "EMPTY", "NO", "FAILED"),
        ("ZERO", "NO"),
        ("EMPTY",),
        ("MISSING", "FAILED"),
    )
    assert Result([{"symbol": "A"}]).coverage is None
    assert Result({"A": []}).coverage is None
    history = HistoryResult(keyed_result(["B", "A"], {"A": []}, "symbol"), "1d")
    assert (
        history.actions().coverage
        == history.coverage
        == Coverage(("B", "A"), (), ("A",), ("B",))
    )


@pytest.mark.parametrize("engine", ["pandas", "polars", "arrow"])
def test_selected_columns(engine, session, client):
    pytest.importorskip("pyarrow" if engine == "arrow" else engine)
    session.request.return_value = envelope("chart", [chart([1, 2], close=[2.5, None])])
    result = client.history("A")
    convert = getattr(result, "to_" + engine)
    selection = ["close", "symbol", "timestamp"]
    frame = convert(columns=selection)
    assert list(frame.column_names if engine == "arrow" else frame.columns) == selection
    assert len(frame) == 2
    for invalid in ("symbol", [], ["missing"], ["close", "close"], [1]):
        with pytest.raises(ValueError):
            convert(columns=invalid)
    assert session.request.call_count == 1


def test_arrow_scalar_types_empty_and_partial(session, client):
    pa = pytest.importorskip("pyarrow")
    session.request.return_value = envelope("chart", [])
    empty = client.history("A").to_arrow()
    assert not len(empty) and empty.schema.field("volume").type == pa.int64()
    assert empty.schema.field("timestamp").type == pa.timestamp("us", tz="UTC")
    rows = Result(
        {"A": {"price": 2.0, "child": {"n": 2}}}, {"B": YahooError("bad")}, "symbol"
    )
    with pytest.raises(YahooError):
        rows.to_arrow()
    assert rows.to_arrow("child", allow_partial=True).to_pylist() == [
        {"symbol": "A", "n": 2}
    ]
    for records in ([{"v": 2**53 + 1}, {"v": 1.25}], [{"v": {"n": 2}}], [{"v": 2**70}]):
        with pytest.raises(ValueError, match="safely"):
            Result(records).to_arrow()


def test_arrow_import_is_optional(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyarrow", None)
    with pytest.raises(ImportError, match=r"yahooquery\[arrow\]"):
        Result([]).to_arrow()


def test_wide_arrow_projection_matches_records(client, session):
    pytest.importorskip("pyarrow")
    from .test_financials import point, series

    session.request.return_value = envelope(
        "timeseries", [series("EQT07_12M", point(42))]
    )
    result = client.income_statement("A B", metrics="TotalRevenue")
    names = ("TotalRevenue", "symbol", "asOfDate")
    assert result.to_arrow(layout="wide", columns=names).to_pylist() == [
        {k: row[k] for k in names} for row in result.to_records(layout="wide")
    ]
