"""Offline performance matrix. Run as a script with all extras on Linux or macOS."""

import argparse
import asyncio
import json
import resource
import subprocess
import sys
from statistics import median
from time import perf_counter
from types import SimpleNamespace

import benchmark_history as fixture

import yahooquery as yq

CLOSE = 101


class Replay:
    calls = 0

    async def request(self, method, url, **kwargs):
        if url.endswith("/getcrumb"):
            return SimpleNamespace(ok=True, status_code=200, text="token")
        self.calls += 1
        if "/timeseries/" in url:
            await asyncio.sleep(fixture.LATENCY)
            code = kwargs["params"]["type"].split(",")[0]
            point = {"asOfDate": "2025-01-01", "reportedValue": {"raw": 10}}
            data = [{"meta": {"type": [code]}, code: [point]}]
            return SimpleNamespace(
                ok=True, status_code=200, json=lambda: {"timeseries": {"result": data}}
            )
        if url.endswith(("/quote", "/validate")):
            symbols = kwargs["params"]["symbols"].split(",")
            await asyncio.sleep(fixture.LATENCY)
            if url.endswith("/validate"):
                values = [dict.fromkeys(symbols, True)]
                return SimpleNamespace(
                    ok=True,
                    status_code=200,
                    json=lambda: {"symbolsValidation": {"result": values}},
                )
            data = [{"symbol": s, "regularMarketPrice": CLOSE} for s in symbols]
            return SimpleNamespace(
                ok=True,
                status_code=200,
                json=lambda: {"quoteResponse": {"result": data}},
            )
        return await fixture.async_request(method, url, **kwargs)


async def history(client, symbols, mode):
    __import__("polars")

    first = None
    seen = []
    start = perf_counter()

    def consume(result):
        nonlocal first
        frame = result.to_polars()
        if first is None:
            first = perf_counter() - start
        seen.extend(frame["symbol"].gather_every(fixture.DAYS).to_list())
        assert len(frame) == len(result.data) * fixture.DAYS
        assert frame["close"].sum() == CLOSE * len(frame)

    if mode == "chunks":
        async for part in client.iter_history(symbols, period="1y", batch_size=50):
            consume(part)
            del part
    else:
        consume(await client.history(symbols, period="1y"))
    assert seen == symbols
    return first, perf_counter() - start


async def conversion(client, symbols, mode):
    engine, _, narrow = mode.partition("-")
    __import__("pyarrow" if engine == "arrow" else engine)
    result = await client.history(symbols, period="1y")
    convert = getattr(result, "to_" + engine)
    # Exclude the import and first use of optional engines.
    getattr(yq.Result([{"close": 1}]), "to_" + engine)()
    options = {"columns": ["symbol", "date", "close"]} if narrow else {}
    start = perf_counter()
    frame = convert(**options)
    elapsed = perf_counter() - start
    assert len(frame) == len(symbols) * fixture.DAYS
    close = frame["close"][0]
    assert (close.as_py() if engine == "arrow" else close) == CLOSE
    if narrow:
        assert (
            list(frame.column_names if engine == "arrow" else frame.columns)
            == options["columns"]
        )
    return elapsed, elapsed


async def sample(n, mode):
    session = Replay()
    symbols = [f"S{i}" for i in range(n)]
    options = {}
    if mode in {"cache", "shared"}:
        options["cache"] = yq.MemoryCache(
            ttl=60 if mode == "cache" else 0, max_entries=n
        )
    async with yq.AsyncClient(
        session=session, workers=fixture.WORKERS, trust_env=False, **options
    ) as client:
        if mode == "balance":
            start = perf_counter()
            result = await client.balance_sheet(symbols)
            first = total = perf_counter() - start
            assert len(result.to_records()) == n * 2
            assert session.calls == n * 2
        elif mode in {"quotes", "validate"}:
            start = perf_counter()
            result = await getattr(client, mode)(symbols)
            first = total = perf_counter() - start
            assert list(result.data) == symbols
            assert session.calls == (n + 99) // 100
        elif mode in {"history", "chunks"}:
            first, total = await history(client, symbols, mode)
            assert session.calls == n
        elif mode in {"repeat", "cache", "overlap", "shared"}:
            start = perf_counter()
            if mode in {"overlap", "shared"}:
                a, b = await asyncio.gather(
                    client.history(symbols), client.history(symbols)
                )
                first = perf_counter() - start
            else:
                a = await client.history(symbols)
                first = perf_counter() - start
                b = await client.history(symbols)
            total = perf_counter() - start
            assert a.data == b.data and list(a.data) == symbols
            if mode == "shared" and n > fixture.WORKERS:
                # Later waves need not overlap once earlier requests complete.
                assert n <= session.calls <= n * 2
            else:
                assert session.calls == (n if options else n * 2)
        else:
            first, total = await conversion(client, symbols, mode)
            assert session.calls == n
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return (
        first * 1000,
        total * 1000,
        rss / (1024**2 if sys.platform == "darwin" else 1024),
        session.calls,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[1, 10, 100, 500, 1000])
    parser.add_argument(
        "--modes",
        nargs="+",
        default=(
            "quotes validate history chunks pandas pandas-select "
            "polars polars-select arrow arrow-select"
        ).split(),
    )
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--sample", nargs=2)
    args = parser.parse_args()
    if args.runs < 1 or min(args.sizes) < 1:
        parser.error("sizes and runs must be positive")
    if args.sample:
        print(json.dumps(asyncio.run(sample(int(args.sample[0]), args.sample[1]))))
        return
    print("version,symbols,mode,first_ms,total_ms,peak_mib,requests", flush=True)
    for n in args.sizes:
        for mode in args.modes:
            cmd = [sys.executable, __file__, "--sample", str(n), mode]
            samples = [
                json.loads(subprocess.check_output(cmd)) for _ in range(args.runs)
            ]
            first, total, peak, calls = map(median, zip(*samples, strict=True))
            print(
                f"{yq.__version__},{n},{mode},{first:.2f},{total:.2f},{peak:.1f},{calls:g}",
                flush=True,
            )


if __name__ == "__main__":
    main()
