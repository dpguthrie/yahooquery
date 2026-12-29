"""Opt-in live history timing. See CONTRIBUTING.md for the two-version setup."""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from time import perf_counter

import pandas as pd
from curl_cffi import requests

import yahooquery as yq

SYMBOLS = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOG"]
BOUNDS = {"start": "2025-01-01", "end": "2026-01-01", "interval": "1d"}


def sample(mode, symbols, frames, timing):
    cold, warm = frames
    assert isinstance(cold, pd.DataFrame)
    assert len(cold) == len(warm) > 0
    values = []
    for frame in frames:
        rows = frame.reset_index() if mode == "legacy" else frame
        assert set(rows.symbol) == set(symbols)
        values.append(
            sorted((r.symbol, str(r.date), r.close) for r in rows.itertuples())
        )
    assert values[0] == values[1]
    return {
        "version": yq.__version__,
        "mode": mode,
        "symbols": len(symbols),
        "cold_ms": round(timing[0] * 1000, 1),
        "warm_ms": round(timing[1] * 1000, 1),
        "rows": len(cold),
        "columns": list(cold.columns),
        "index": cold.index.names,
        "close_digest": hashlib.sha256(json.dumps(values[0]).encode()).hexdigest(),
    }


def sync(mode, symbols):
    from contextlib import ExitStack

    frames, timing = [], []
    with ExitStack() as stack:
        if mode == "legacy":
            from requests_futures.sessions import FuturesSession

        start = perf_counter()
        if mode == "legacy":
            # Supply the same browser profile and avoid 2.x automatic consent/login.
            session = stack.enter_context(
                requests.Session(impersonate="chrome", timeout=10)
            )
            home = session.get("https://finance.yahoo.com")
            if not home.ok or "consent" in home.url:
                raise RuntimeError("Cannot establish anonymous session")
            pool = stack.enter_context(FuturesSession(session=session, max_workers=5))
            ticker = yq.Ticker(symbols, session=pool, username=None, password=None)
        else:
            client = stack.enter_context(yq.Client(workers=5, retries=0))
        for _ in range(2):
            if mode == "legacy":
                frame = ticker.history(**BOUNDS)
            else:
                frame = client.history(
                    symbols, events=["dividends", "splits"], **BOUNDS
                ).to_pandas()
            timing.append(perf_counter() - start)
            frames.append(frame)
            start = perf_counter()
    return sample(mode, symbols, frames, timing)


async def native(symbols):
    frames, timing = [], []
    start = perf_counter()
    async with yq.AsyncClient(workers=5, retries=0) as client:
        for _ in range(2):
            result = await client.history(
                symbols, events=["dividends", "splits"], **BOUNDS
            )
            frames.append(result.to_pandas())
            timing.append(perf_counter() - start)
            start = perf_counter()
    return sample("async", symbols, frames, timing)


if __name__ == "__main__":
    if os.environ.get("YAHOOQUERY_LIVE") != "1":
        sys.exit("Set YAHOOQUERY_LIVE=1 to send public requests")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["legacy", "sync", "async"])
    parser.add_argument("count", type=int, choices=range(1, len(SYMBOLS) + 1))
    args = parser.parse_args()
    if (args.mode == "legacy") != yq.__version__.startswith("2."):
        parser.error("Select legacy for 2.x or sync/async for 3.x")
    symbols = SYMBOLS[: args.count]
    if args.mode == "async":
        result = asyncio.run(native(symbols))
    else:
        result = sync(args.mode, symbols)
    print(json.dumps(result))
