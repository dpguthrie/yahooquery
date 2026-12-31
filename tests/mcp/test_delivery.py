"""Query, projection, paging and artifact contracts over the MCP protocol."""

import asyncio
import json
from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

import yahooquery as yq

mcp = pytest.importorskip("mcp")
from yahooquery.mcp.server import (  # noqa: E402
    ResultLink,
    ServerSettings,
    create_server,
)

from .test_server import call  # noqa: E402

pytestmark = pytest.mark.anyio
HISTORY = "get_price_history"
NEXT = "get_result_page"
QUERY = {"symbols": ["A", "B", "C"], "fields": ["close"]}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def client():
    mock = AsyncMock(spec=yq.AsyncClient)
    mock.__aenter__.return_value = mock
    bars = [
        {
            "timestamp": datetime(2025, 1, n + 1, tzinfo=UTC),
            "date": date(2025, 1, n + 1),
            "exchangeTimezone": "UTC",
            "close": n,
            "volume": 1,
            "dividends": 0,
        }
        for n in range(11)
    ]
    result = yq.HistoryResult(
        yq.Result({"A": bars, "B": []}, {"C": yq.ResponseError("secret")}, "symbol"),
        "1d",
    )
    result.metadata["A"] = [{"currency": "USD", "exchangeTimezoneName": "UTC"}]
    mock.history.return_value = result
    return mock


def host_for(client, **options):
    return mcp.Client(
        create_server(client_factory=lambda: client, settings=ServerSettings(**options))
    )


async def collect(host, page):
    rows = list(page["data"])
    while token := page["meta"].get("next_cursor"):
        page = await call(host, NEXT, cursor=token)
        rows.extend(page["data"])
    return rows, page["meta"]


async def test_snapshot_replay_and_isolation(client):
    instance = create_server(client_factory=lambda: client)
    async with mcp.Client(instance) as a, mcp.Client(instance) as b:
        page = await call(
            a,
            HISTORY,
            **QUERY,
            page_size=3,
            start="2025-01-01",
            end="2025-02-01",
            events=["div"],
            prepost=True,
        )
        meta = page["meta"]
        assert (meta["delivery"], meta["returned_rows"], meta["total_rows"]) == (
            "page",
            3,
            11,
        )
        assert (
            meta["with_data"] == ["A"]
            and meta["empty"] == ["B"]
            and meta["failed"] == ["C"]
        )
        assert meta["timezones"] == {"A": "UTC"}
        assert set(page["data"][0]) == {
            "symbol",
            "currency",
            "date",
            "timestamp",
            "close",
        }
        assert "secret" not in str(page) and meta["has_more"]
        token = meta["next_cursor"]
        assert (await b.call_tool(NEXT, {"cursor": token})).is_error
        nxt = await call(a, NEXT, cursor=token)
        assert nxt["errors"] == page["errors"]
        client.history.return_value.data["A"].clear()
        assert nxt == await call(a, NEXT, cursor=token)
        rows, last = await collect(a, page)
        assert [row["close"] for row in rows] == list(range(11))
        assert not last["has_more"] and not last.get("next_cursor")
        client.history.assert_awaited_once()


async def test_local_artifact_and_expiry(client, tmp_path):
    async with host_for(
        client, result_dir=tmp_path, max_inline_rows=3, snapshot_ttl_seconds=1
    ) as host:
        preview = await call(host, HISTORY, **QUERY)
        meta = preview["meta"]
        assert meta["delivery"] == "artifact" and meta["preview_only"]
        assert len(preview["data"]) == 3
        file = Path(meta["artifact"]["path"])
        assert (
            file.parent.parent == tmp_path
            and file.stat().st_size == meta["artifact"]["bytes"]
        )
        data = json.loads(file.read_bytes())
        assert data["data"][:3] == preview["data"] and len(data["data"]) == 11
        assert data["errors"] == preview["errors"] and "secret" not in file.read_text()
        token = meta["next_cursor"]
        page = await call(host, NEXT, cursor=token)
        assert (await collect(host, page))[0] == data["data"]
        client.history.assert_awaited_once()
        await asyncio.sleep(1.1)
        assert not file.exists()
        assert (await host.call_tool(NEXT, {"cursor": token})).is_error
        explicit = await call(host, HISTORY, **QUERY, delivery="artifact")
        assert Path(explicit["meta"]["artifact"]["path"]).exists()
    assert not list(tmp_path.iterdir())


async def test_options_and_preflight(client, monkeypatch):
    monkeypatch.setenv("YAHOOQUERY_MCP_LOCAL_RESULTS", "true")
    monkeypatch.setenv("YAHOOQUERY_MCP_MAX_METRICS", "2")
    assert ServerSettings.from_env().overflow == "artifact"
    assert ServerSettings.from_env().max_metrics == 2
    assert not ServerSettings().local_results
    monkeypatch.setenv("YAHOOQUERY_MCP_LOCAL_RESULTS", "unclear")
    with pytest.raises(ValueError):
        ServerSettings.from_env()
    for options in [
        {"max_symbols": 0},
        {"result_dir": "relative"},
        {"max_snapshot_bytes": 1},
        {"max_inline_rows": True},
    ]:
        with pytest.raises(ValueError):
            ServerSettings(**options)
    async with host_for(
        client,
        max_symbols=4,
        max_upstream_requests=2,
        max_metrics=1,
        max_history_bars=500,
    ) as host:
        specs = {
            t.name: t.input_schema["properties"]
            for t in (await host.list_tools()).tools
        }
        assert specs[HISTORY]["symbols"]["maxItems"] == 4
        over = await host.call_tool("get_quotes", {"symbols": ["A"] * 5})
        assert over.is_error and "at most 4" in over.content[0].text
        missing = await host.call_tool(
            HISTORY, {"symbols": ["A"], "fields": ["dividends", "adjclose", "splits"]}
        )
        assert (
            missing.is_error
            and "dividends, splits to events" in missing.content[0].text
        )
        assert "adjust" not in missing.content[0].text
        assert "delivery" not in specs[HISTORY]
        assert "close" in specs[HISTORY]["fields"]["anyOf"][0]["items"]["enum"]
        for params in [
            {"symbols": ["A", "B", "C"]},
            {"period": "1y", "interval": "1m"},
            {"start": "2025-01-01", "period": "5d"},
            {"start": 0, "interval": "1m"},
            {"period": "10y"},
            {"adjust": True, "fields": ["adjclose"]},
            {"fields": ["dividends"]},
            {"fields": ["nonexistent"]},
            {"delivery": "artifact"},
            {"page_size": 0},
            {"result_dir": "/tmp"},
            {"period": "1mo", "interval": "1m"},
        ]:
            result = await host.call_tool(HISTORY, {"symbols": ["A"], **params})
            assert result.is_error, params
        for params in [
            {"metrics": ["TotalAssets", "BasicEPS"]},
            {"statement": "income_statement", "metrics": ["TotalAssets"]},
            {},
        ]:
            assert (
                await host.call_tool("get_financials", {"symbols": ["A"], **params})
            ).is_error
        assert not client.method_calls


async def test_full_queries(client):
    async with host_for(client) as host:
        page = await call(
            host,
            HISTORY,
            symbols=["A"],
            interval="1h",
            period="1mo",
            adjust=True,
            events=["div"],
        )
        assert page["data"][0]["dividends"] == 0 and "adjclose" not in page["data"][0]
        assert client.history.await_args.kwargs["interval"] == "1h"
        client.financials.return_value = yq.Result(
            {
                "A": [
                    {
                        "asOfDate": "2025-01-01",
                        "periodType": "12M",
                        "metric": "annualBasicEPS",
                        "reportedValue": 0,
                    }
                ]
            },
            _key="symbol",
        )
        result = await call(
            host,
            "get_financials",
            symbols=["A"],
            statement="income_statement",
            fields=["reportedValue"],
            trailing=True,
            start="2022-01-01",
        )
        assert result["data"][0]["reportedValue"] == 0
        assert "restatedValue" not in result["data"][0]
        assert client.financials.await_args.kwargs["trailing"]
        catalog = await call(
            host, "search_financial_metrics", template="B", offset=1001
        )
        assert catalog["meta"]["total_rows"] > 0
        criteria = ["any", ["region", "eq", "us"], ["region", "eq", "ca"]]
        client.screen.return_value = yq.Result([])
        await call(host, "screen_instruments", criteria=criteria)
        assert client.screen.await_args.args[0] == (
            "any",
            ("region", "eq", "us"),
            ("region", "eq", "ca"),
        )
        for args in [
            {"regions": ["us"], "criteria": criteria},
            {"criteria": ["bogus", "eq", "us"]},
        ]:
            assert (await host.call_tool("screen_instruments", args)).is_error
        client.screen.assert_awaited_once()


async def test_utf8_pages_and_provider_offset(client):
    client.lookup.return_value = yq.Result(
        [{"symbol": str(n), "shortName": "株" * 90} for n in range(10)]
    )
    async with host_for(client, max_inline_bytes=1100) as host:
        reply = await host.call_tool(
            "lookup_instruments", {"query": "stock", "asset_type": "equity"}
        )
        assert client.lookup.await_args.kwargs["asset_type"] == "equity"
        rows = []
        while True:
            assert not reply.is_error
            assert len(reply.content[0].text.encode()) <= 1100
            page = reply.structured_content
            rows.extend(page["data"])
            meta = page["meta"]
            assert meta["page_rows"] == 10
            if not meta.get("next_cursor"):
                assert meta["next_offset"] == 10
                break
            assert meta["next_offset"] is None
            reply = await host.call_tool(NEXT, {"cursor": meta["next_cursor"]})
        assert [r["symbol"] for r in rows] == list(map(str, range(10)))
        client.lookup.assert_awaited_once()


async def test_publisher_failure_and_observations(client):
    publish = AsyncMock(return_value=ResultLink(uri="https://example.org/result"))
    observe = AsyncMock()
    instance = create_server(
        client_factory=lambda: client,
        settings=ServerSettings(overflow="artifact", max_inline_rows=2),
        publish_result=publish,
        on_tool_call=observe,
    )
    async with mcp.Client(instance) as host:
        page = await call(host, HISTORY, **QUERY)
        assert page["meta"]["artifact"]["uri"] == "https://example.org/result"
        assert len(json.loads(publish.await_args.args[0].content)["data"]) == 11
        event = observe.await_args.args[0]
        assert event.delivery == "artifact" and event.total_rows == 11
        assert event.outcome == "partial" and "https://" not in repr(event)
        publish.side_effect = RuntimeError("secret")
        page = await call(host, HISTORY, **QUERY)
        assert page["meta"]["warning"] and "secret" not in str(page)
        assert len((await collect(host, page))[0]) == 11
        failure = await host.call_tool(HISTORY, dict(QUERY, delivery="artifact"))
        assert failure.is_error and "secret" not in str(failure)
        await call(host, HISTORY, **QUERY, page_size=1)
        assert publish.await_count == 3


async def test_strict_and_eviction(client):
    async with host_for(client, overflow="error", max_inline_rows=2) as host:
        specs = {
            t.name: t.input_schema["properties"]
            for t in (await host.list_tools()).tools
        }
        assert NEXT not in specs and "page_size" not in specs[HISTORY]
        assert (await host.call_tool(HISTORY, QUERY)).is_error
    async with host_for(
        client, max_inline_bytes=1000, max_result_bytes=2100, max_snapshot_bytes=2100
    ) as host:
        first = await call(host, HISTORY, **QUERY)
        await call(host, HISTORY, **QUERY)
        assert (
            await host.call_tool(NEXT, {"cursor": first["meta"]["next_cursor"]})
        ).is_error


async def test_docs_cover_settings_and_tools():
    from yahooquery.mcp.tools import ALL_TOOLS

    docs = Path(__file__).resolve().parents[2] / "docs/docs/guide"
    settings = (docs / "mcp-settings.md").read_text(encoding="utf-8")
    reference = (docs / "mcp.md").read_text(encoding="utf-8")
    for key in ServerSettings.model_fields:
        assert f"`{key}`" in settings
        assert f"`YAHOOQUERY_MCP_{key.upper()}`" in settings
    for name, tool in ALL_TOOLS.items():
        section = reference.split(f"### {name}\n", 1)[1].split("\n##", 1)[0]
        for arg in set(tool.model_fields) - {"offset", "limit"}:
            assert f"`{arg}`" in section, (name, arg)


async def test_automatic_directory_and_cleanup(client):
    async with host_for(client, local_results=True) as host:
        response = await call(host, HISTORY, **QUERY, delivery="artifact")
        path = Path(response["meta"]["artifact"]["path"])
        assert path.exists() and path.parent.name.startswith("yahooquery-")
        assert len(response["data"]) == 5
        assert len(json.loads(path.read_bytes())["data"]) == 11
    assert not path.parent.exists()


async def test_exact_limit_and_max_result(client):
    async with host_for(client) as host:
        response = await host.call_tool(HISTORY, QUERY)
        length = len(response.content[0].text.encode())
    async with host_for(client, max_inline_bytes=length) as host:
        page = await call(host, HISTORY, **QUERY)
        assert page["meta"]["delivery"] == "inline"
    async with host_for(client, max_inline_bytes=length - 1) as host:
        page = await call(host, HISTORY, **QUERY)
        assert page["meta"]["delivery"] == "page"
        assert (await collect(host, page))[0] == response.structured_content["data"]
    async with host_for(
        client, max_inline_bytes=length - 1, max_result_bytes=length - 1
    ) as host:
        assert (await host.call_tool(HISTORY, QUERY)).is_error


async def test_catalog_continuation_then_offset(client):
    async with host_for(client) as host:
        page = await call(
            host,
            "search_financial_metrics",
            statement="income_statement",
            limit=150,
            page_size=40,
        )
        assert page["meta"]["next_offset"] is None
        rows, meta = await collect(host, page)
        assert rows[0]["metric"] == next(iter(yq.financial_metrics("income_statement")))
        assert len(rows) == meta["next_offset"] == 150
        assert meta["total_rows"] == len(yq.financial_metrics("income_statement"))
        assert not client.method_calls


async def test_large_financial_coverage_stays_in_file(client, tmp_path):
    from yahooquery.financials import Metric

    metrics = {str(i): Metric(f"Metric{i}", "annual") for i in range(200)}
    client.financials.return_value = yq.FinancialResult(
        yq.Result({"A": []}, _key="symbol"), metrics, ["trailingTotalAssets"]
    )
    async with host_for(client, result_dir=tmp_path, max_inline_bytes=1300) as host:
        page = await call(
            host, "get_financials", symbols=["A"], statement="balance_sheet"
        )
        meta = page["meta"]
        assert meta["preview_only"] and meta["coverage_in_file"]
        assert "missing" not in meta and "unsupported" not in meta
        stored = json.loads(Path(meta["artifact"]["path"]).read_bytes())
        assert stored["meta"]["missing"] == client.financials.return_value.missing
        assert stored["meta"]["unsupported"] == ["trailingTotalAssets"]
