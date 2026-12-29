"""Run with uv run --all-extras python tools/benchmark_history.py on macOS or Linux."""

import asyncio
import json
import resource
import subprocess
import sys
import time
from statistics import median
from types import SimpleNamespace

import yahooquery as yq
from yahooquery.history import chart_rows

DAYS = 252
WORKERS = 8
LATENCY = 0.01
PAYLOAD = json.dumps(
    {
        "chart": {
            "result": [
                {
                    "meta": {
                        "exchangeTimezoneName": "America/New_York",
                        "symbol": "TICKER",
                    },
                    "timestamp": [1704205800 + i * 86400 for i in range(DAYS)],
                    "indicators": {
                        "quote": [
                            {
                                "open": [99.0] * DAYS,
                                "low": [98.5] * DAYS,
                                "high": [101.5] * DAYS,
                                "close": [101.0] * DAYS,
                                "volume": [1200000] * DAYS,
                            }
                        ],
                        "adjclose": [{"adjclose": [100.9] * DAYS}],
                    },
                }
            ]
        }
    }
)


def response(url):
    payload = PAYLOAD.replace("TICKER", url.rsplit("/", 1)[1])
    return SimpleNamespace(ok=True, status_code=200, json=lambda: json.loads(payload))


def sync_request(method, url, **kwargs):
    time.sleep(LATENCY)
    return response(url)


async def async_request(method, url, **kwargs):
    await asyncio.sleep(LATENCY)
    return response(url)


async def fetch(symbols):
    async with yq.AsyncClient(
        workers=WORKERS, session=SimpleNamespace(request=async_request)
    ) as client:
        return await client.history(symbols, period="1y")


def parse_charts(count):
    chart = json.loads(PAYLOAD)["chart"]["result"][0]
    dividend = 1.25
    chart["events"] = {"dividends": {"1704205800": {"amount": dividend}}}
    start = time.perf_counter()
    for _ in range(count):
        rows = chart_rows(chart, interval="1d", adjust=False)
        assert len(rows) == DAYS and rows[0]["dividends"] == dividend
    return time.perf_counter() - start


def measure(count, mode):
    elapsed = parse_charts(count) if mode == "parse" else measure_client(count, mode)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return elapsed * 1000, peak / (1024**2 if sys.platform == "darwin" else 1024)


def measure_client(count, mode):
    symbols = [f"S{i}" for i in range(count)]
    start = time.perf_counter()
    if mode == "async":
        bars = asyncio.run(fetch(symbols))
    else:
        with yq.Client(
            workers=WORKERS, session=SimpleNamespace(request=sync_request)
        ) as client:
            bars = client.history(symbols, period="1y")
    elapsed = time.perf_counter() - start
    assert not bars.errors and list(bars.data) == symbols
    assert all(len(rows) == DAYS for rows in bars.data.values())
    if mode in ("pandas", "polars"):
        __import__(mode)
        start = time.perf_counter()
        frame = getattr(bars, "to_" + mode)()
        elapsed = time.perf_counter() - start
        assert (
            len(frame) == count * DAYS
            and frame["symbol"][len(frame) - 1] == symbols[-1]
        )
    return elapsed


def benchmark():
    print("symbols,mode,median_ms,peak_rss_mib")
    for count in (1, 10, 100, 500):
        for mode in ("sync", "async", "parse", "pandas", "polars"):
            samples = [
                json.loads(
                    subprocess.check_output(
                        [sys.executable, __file__, str(count), mode], text=True
                    )
                )
                for _ in range(3)
            ]
            elapsed, peak = zip(*samples, strict=False)
            print(f"{count},{mode},{median(elapsed):.1f},{max(peak):.1f}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        benchmark()
    else:
        print(json.dumps(measure(int(sys.argv[1]), sys.argv[2])))
