"""Replay history through a real in-process MCP connection without Yahoo I/O."""

import asyncio
import json
import time
import tracemalloc
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from timeit import repeat
from unittest.mock import AsyncMock

import mcp

import yahooquery as yq
from yahooquery.mcp.server import ServerSettings, create_server
from yahooquery.result import keyed_result


def coverage_cost():
    for n in (1, 10, 100, 1000):
        keys = [f"S{i}" for i in range(n)]
        values = {
            key: [{"close": 0}] * 252 if i % 10 else [] for i, key in enumerate(keys)
        }
        result = keyed_result(keys, values, "symbol")
        elapsed = median(
            repeat("result.coverage", globals={"result": result}, number=1000, repeat=5)
        )
        print(f"{n:4} keys, coverage {elapsed * 1000:.2f} µs")


def dataset(count, minutes):
    step = timedelta(minutes=1) if minutes else timedelta(days=1)
    rows = []
    for index in range(count):
        dt = datetime(2020, 1, 1, tzinfo=UTC) + step * index
        rows.append(
            {
                "date": dt.date(),
                "timestamp": dt,
                "exchangeTimezone": "UTC",
                "close": index,
                "open": 1,
                "high": 2,
                "low": 0,
                "volume": 100,
            }
        )
    return yq.HistoryResult(
        yq.Result({"A": rows}, _key="symbol"), "1m" if minutes else "1d"
    )


async def measure(count, period, interval, local):
    client = AsyncMock(spec=yq.AsyncClient)
    client.__aenter__.return_value = client
    client.history.return_value = dataset(count, interval == "1m")
    server = create_server(
        settings=ServerSettings(local_results=local), client_factory=lambda: client
    )
    async with mcp.Client(server) as host:
        await host.list_tools()
        calls = compact = wire = 0
        tool = "get_price_history"
        args = {"symbols": ["A"], "period": period, "interval": interval}
        values = []
        tracemalloc.start()
        start = time.perf_counter()
        while True:
            result = await host.call_tool(tool, args)
            assert not result.is_error, result.content
            compact += len(result.content[0].text.encode())
            wire += len(
                result.model_dump_json(by_alias=True, exclude_none=True).encode()
            )
            calls += 1
            page = result.structured_content
            meta = page["meta"]
            if meta.get("preview_only"):
                page = json.loads(Path(meta["artifact"]["path"]).read_bytes())
            values.extend(row["close"] for row in page["data"])
            if meta.get("preview_only") or not meta.get("next_cursor"):
                break
            tool, args = "get_result_page", {"cursor": meta["next_cursor"]}
        elapsed = (time.perf_counter() - start) * 1000
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        assert values == list(range(count))
        client.history.assert_awaited_once()
        print(
            f"{count:5} bars {interval:2} local={local!s:5} {calls:3} calls "
            f"{compact:8} JSON bytes {wire:8} MCP bytes {peak / 1024**2:5.1f} MiB peak "
            f"{elapsed:7.1f} ms"
        )


async def main():
    coverage_cost()
    for count, period, interval in [
        (5, "5d", "1d"),
        (252, "1y", "1d"),
        (1260, "5y", "1d"),
        (10080, "7d", "1m"),
    ]:
        for local in (False, True):
            await measure(count, period, interval, local)


if __name__ == "__main__":
    asyncio.run(main())
