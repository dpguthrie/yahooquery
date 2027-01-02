"""Invariants behind the performance benchmarks. No wall-clock thresholds."""

import asyncio
from threading import Barrier
from unittest.mock import AsyncMock

import pytest

import yahooquery as yq

from .conftest import chart, envelope, reply


def bars(value=1):
    item = chart([1], close=[value])
    item["meta"]["nested"] = {"name": "original"}
    return envelope("chart", [item])


def test_concurrent_batches_obey_identity_and_original_order(session):
    barrier = Barrier(2, timeout=3)

    def respond(method, url, **kwargs):
        keys = kwargs["params"]["symbols"].split(",")
        barrier.wait()
        if keys[0] == "S100":
            return reply({}, status=404)
        return envelope("symbolsValidation", [dict.fromkeys([*keys, "S100"], True)])

    session.request.side_effect = respond
    with yq.Client(session=session, workers=2) as client:
        result = client.validate([f"S{i}" for i in range(101)])
    assert list(result.data) == [f"S{i}" for i in range(100)]
    assert result.errors["S100"].status == 404


def test_concurrent_metric_batches_preserve_order(session):
    barrier = Barrier(2, timeout=3)

    def respond(method, url, **kwargs):
        code = kwargs["params"]["type"].split(",")[0]
        barrier.wait()
        observation = {"asOfDate": "2025-01-01", "reportedValue": {"raw": 1}}
        return envelope("timeseries", [{"meta": {"type": [code]}, code: [observation]}])

    session.request.side_effect = respond
    with yq.Client(session=session, workers=2) as client:
        result = client.balance_sheet("A")
    assert [r["metric"] for r in result.to_records()] == list(result._requested[::500])


def test_iter_history_lazy_ordered_and_partial(session):
    session.request.side_effect = [bars(), reply({}, status=404), bars(2)]
    with yq.Client(session=session, workers=1) as client:
        chunks = client.iter_history(
            iter(["a", "B", "A", "C", "D"]), batch_size=2, events=iter(["div"])
        )
        session.request.assert_not_called()
        first = next(chunks)
        assert session.request.call_count == 2
        assert first.coverage.requested == ("A", "B")
        assert first.coverage.failed == ("B",)
        assert first.to_records(allow_partial=True)[0]["close"] == 1
        chunks.close()
        assert session.request.call_count == 2
        assert client.history("A").data["A"][0]["close"] == 2


@pytest.mark.parametrize("size", [0, -1, 1.5, False])
def test_bad_chunk_size_before_first_request(client, session, size):
    with pytest.raises(ValueError, match="batch_size"):
        next(client.iter_history("A", batch_size=size))
    session.request.assert_not_called()


def test_async_batches_preserve_events_and_options():
    async def run():
        session = AsyncMock()
        session.request.side_effect = [bars(), bars(2)]
        async with yq.AsyncClient(session=session) as client:
            chunks = [
                part
                async for part in client.iter_history(
                    "a A b",
                    batch_size=1,
                    interval="1h",
                    start=0,
                    end=10,
                    events=iter(["div"]),
                    prepost=True,
                )
            ]
        assert [c.coverage.requested for c in chunks] == [("A",), ("B",)]
        assert [c.to_records()[0]["close"] for c in chunks] == [1, 2]
        for call in session.request.await_args_list:
            params = call.kwargs["params"]
            assert params["events"] == "div" and params["includePrePost"] == "true"
            assert params["period2"] == 10 and params["interval"] == "1h"

    asyncio.run(run())


@pytest.mark.parametrize(
    "options",
    [{"ttl": x} for x in (-1, True, float("inf"), float("nan"), "1")]
    + [{"ttl": 1, "max_entries": 0}],
)
def test_invalid_cache(options):
    with pytest.raises(ValueError):
        yq.MemoryCache(**options)


def test_cache_expiry_lru_key_isolation_and_close(monkeypatch, session):
    now = 100
    monkeypatch.setattr("yahooquery._cache.monotonic", lambda: now)
    session.request.side_effect = [bars(i) for i in range(10)]
    policy = yq.MemoryCache(ttl=5, max_entries=2)
    with yq.Client(session=session, cache=policy, workers=1) as client:
        result = client.history("A B")
        result.data["A"][0]["close"] = 99
        result.metadata["A"][0]["nested"]["name"] = "changed"
        again = client.history("a")
        assert again.metadata["A"][0]["nested"]["name"] == "original"
        assert again.data["A"][0]["close"] == 0
        assert client.history("A", events=None).data["A"][0]["close"] == 2
        assert client.history("B").data["B"][0]["close"] == 3
        now += 5
        assert client.history("B").data["B"][0]["close"] == 4
    with pytest.raises(yq.SessionError):
        client.history("B")
    with yq.Client(session=session, cache=policy) as other:
        assert other.history("B").data["B"][0]["close"] == 5


def test_never_reuse_failed_empty_or_incomplete_results(session):
    session.request.side_effect = [
        reply({}, status=404),
        envelope("chart", []),
        bars(),
        envelope("symbolsValidation", [{"A": True}]),
        envelope("symbolsValidation", [{"B": False, "A": True}]),
    ]
    with yq.Client(session=session, cache=yq.MemoryCache(ttl=60)) as client:
        assert client.history("A").errors
        assert client.history("A").coverage.empty == ("A",)
        assert client.history("A").coverage.with_data == ("A",)
        assert client.validate("A B").errors
        assert not client.validate("A B").errors
        assert client.validate("A B").data["B"] == {"valid": False}
        assert session.request.call_count == 5


@pytest.mark.parametrize("cancel", ["owner", "waiter", None])
def test_inflight_sharing_and_cancellation(cancel):
    async def run():
        session = AsyncMock()
        started = asyncio.Event()
        release = asyncio.Event()

        async def respond(method, url, **kwargs):
            started.set()
            await release.wait()
            return bars()

        session.request.side_effect = respond
        async with yq.AsyncClient(
            session=session, cache=yq.MemoryCache(ttl=0)
        ) as client:
            owner = asyncio.create_task(client.history("A"))
            await started.wait()
            waiter = asyncio.create_task(client.history("A"))
            await asyncio.sleep(0)
            if cancel:
                task = owner if cancel == "owner" else waiter
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            release.set()
            if cancel:
                other = waiter if cancel == "owner" else owner
                assert (await other).data["A"]
            else:
                a, b = await asyncio.gather(owner, waiter)
                a.data["A"][0]["close"] = 42
                assert b.data["A"][0]["close"] == 1
            await client.history("A")
            assert session.request.await_count == (3 if cancel == "owner" else 2)

    asyncio.run(asyncio.wait_for(run(), 3))


def test_sync_shared_request_and_failure_cleanup(session, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from yahooquery import client as sync_client

    waiting = Event()
    started = Event()
    wait = sync_client.wait_for_read

    def observe(future):
        waiting.set()
        return wait(future)

    def respond(*args, **kwargs):
        started.set()
        assert waiting.wait(3)
        return reply({}, status=404)

    monkeypatch.setattr(sync_client, "wait_for_read", observe)
    session.request.side_effect = respond
    with yq.Client(session=session, cache=yq.MemoryCache(ttl=10)) as client:
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(client.history, "A")
            assert started.wait(3)
            second = pool.submit(client.history, "A")
            assert first.result().errors["A"].status == 404
            assert second.result().errors["A"].status == 404
        assert session.request.call_count == 1
        session.request.side_effect = [bars()]
        assert client.history("A").data["A"]


def test_cache_separates_bounds_and_premium(session):
    from .test_financials import point, series

    row = series("EQT07_12M", point(10))
    session.request.side_effect = [
        envelope("timeseries", [row]),
        envelope("timeseries", [row]),
        reply(text="token"),
        envelope("timeseries", [row]),
        envelope("timeseries", [row]),
    ]
    with yq.Client(session=session, cache=yq.MemoryCache(ttl=60)) as client:
        for end, premium in [
            (100, False),
            (100, False),
            (200, False),
            (200, True),
            (200, True),
        ]:
            assert client.financials(
                "A", metrics=["TotalRevenue"], end=end, premium=premium
            ).data["A"]
    assert session.request.call_count == 5


def test_summary_cache_isolated_by_modules_and_display(session):
    session.request.side_effect = [
        reply(text="token"),
        envelope("quoteSummary", [{"price": {"x": {"raw": 10}}}]),
        envelope("quoteSummary", [{"price": {"x": {"raw": 20}}}]),
        envelope("quoteSummary", [{"price": {"x": {"raw": 30}}}]),
    ]
    with yq.Client(session=session, cache=yq.MemoryCache(ttl=60)) as client:
        assert client.summary("A").data["A"]["price"]["x"] == 10
        assert client.summary("A", formatted=True).data["A"]["price"]["x"]["raw"] == 20
        assert (
            client.summary("A", ["price", "assetProfile"]).data["A"]["price"]["x"] == 30
        )
        assert client.summary("A").data["A"]["price"]["x"] == 10


def test_portfolio_workers_cannot_join_reads_requiring_the_same_pool(session):
    from .test_financials import point, series

    def respond(method, url, **kwargs):
        code = kwargs["params"]["type"].split(",")[0]
        return envelope("timeseries", [series(code, point(10))])

    session.request.side_effect = respond
    with yq.Client(session=session, workers=2, cache=yq.MemoryCache(ttl=60)) as client:
        one = client.balance_sheet("A")
        portfolio = client.balance_sheet("A B")
        assert one.data["A"] == portfolio.data["A"] and len(one.data["A"]) == 2
        assert session.request.call_count == 6
        assert client.balance_sheet("A").data == one.data
        assert client.balance_sheet("B A").data == portfolio.data
        assert session.request.call_count == 6

        client.income_statement("A", metrics="TotalRevenue")
        client.income_statement("A B", metrics="TotalRevenue")
        assert session.request.call_count == 8
