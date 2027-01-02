import asyncio
import inspect
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import pytest

from yahooquery import AsyncClient, Client, Result, SessionError, YahooError

from .conftest import chart, envelope, reply


def test_matching_api():
    methods = {n for n in dir(Client) if not n.startswith("_")}
    assert methods == {n for n in dir(AsyncClient) if not n.startswith("_")}
    for name in methods:
        method = getattr(AsyncClient, name)
        if name == "iter_history":
            assert inspect.isasyncgenfunction(method)
            assert inspect.isgeneratorfunction(Client.iter_history)
            assert (
                inspect.signature(method).parameters
                == inspect.signature(Client.iter_history).parameters
            )
            continue
        assert inspect.iscoroutinefunction(method)
        assert inspect.signature(method) == inspect.signature(getattr(Client, name))


class TestAsyncClient(IsolatedAsyncioTestCase):
    async def test_five_in_flight_and_ordered_partial_results(self):
        session = AsyncMock()
        started = []
        ready = asyncio.Event()

        async def respond(method, url, **kwargs):
            name = url.rsplit("/", 1)[1]
            started.append(name)
            if len(started) == 5:
                ready.set()
            await ready.wait()
            if name == "B":
                return reply({}, status=404)
            return envelope("chart", [chart([1], close=[ord(name)])])

        session.request.side_effect = respond
        async with AsyncClient(session=session, workers=5) as client:
            result = await asyncio.wait_for(client.history("A B C D E A"), 3)
        session.close.assert_not_called()
        assert isinstance(result, Result)
        assert len(started) == 5
        assert list(result.errors) == ["B"]
        assert list(result.data) == ["A", "C", "D", "E"]
        assert result.coverage.requested == ("A", "B", "C", "D", "E")
        assert result.coverage.failed == ("B",)
        assert result.coverage.with_data == ("A", "C", "D", "E")
        assert session.request.await_count == 5
        with pytest.raises(YahooError, match="B"):
            result.to_records()
        rows = result.to_records(allow_partial=True)
        assert [r["close"] for r in rows] == [ord(s) for s in "ACDE"]

    async def test_limit_across_calls_and_rolling_refill(self):
        session = AsyncMock()
        active = peak = 0
        third = asyncio.Event()

        async def respond(method, url, **kwargs):
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            if url.endswith("/A"):
                await third.wait()
            if url.endswith("/C"):
                third.set()
            await asyncio.sleep(0)
            active -= 1
            return envelope("chart", [chart([1], close=[3])])

        session.request.side_effect = respond
        async with AsyncClient(workers=2, session=session) as client:
            first, second = await asyncio.wait_for(
                asyncio.gather(client.history("A B C"), client.history("D E")), 3
            )
        assert peak == 2
        assert list(first.data) == ["A", "B", "C"]
        assert list(second.data) == ["D", "E"]

    async def test_shared_authentication_and_single_refresh(self):
        session = AsyncMock()
        tokens = iter(["expired", "fresh"])
        seen = []
        both = asyncio.Event()

        async def respond(method, url, **kwargs):
            if url.endswith("/getcrumb"):
                await asyncio.sleep(0)
                return reply(text=next(tokens))
            token = kwargs["params"]["crumb"]
            seen.append(token)
            if token == "expired":
                if len(seen) == 2:
                    both.set()
                await both.wait()
                return reply({}, status=401)
            return envelope(
                "quoteSummary", [{"price": {"regularMarketPrice": {"raw": 2}}}]
            )

        session.request.side_effect = respond
        async with AsyncClient(session=session) as client:
            r = await asyncio.wait_for(client.price("A B"), 3)
        assert seen == ["expired", "expired", "fresh", "fresh"]
        assert [row["regularMarketPrice"] for row in r.to_records()] == [2, 2]
        assert session.request.await_count == 6

    async def test_cancelling_one_session_leaves_another_independent(self):
        started = asyncio.Event()
        first, second = AsyncMock(), AsyncMock()

        async def wait(*args, **kwargs):
            started.set()
            await asyncio.Event().wait()

        first.request.side_effect = wait
        second.request.return_value = envelope("chart", [chart([1], close=[3])])
        async with AsyncClient(session=first) as a, AsyncClient(session=second) as b:
            pending = asyncio.create_task(a.history("A"))
            await asyncio.wait_for(started.wait(), 3)
            result = await asyncio.wait_for(b.history("A"), 3)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
            assert result.data["A"][0]["close"] == 3
            second.request.assert_awaited_once()

    async def test_cancel_drains_workers_and_releases_slots(self):
        session = AsyncMock()
        ready = asyncio.Event()
        cancelled = []

        async def respond(method, url, **kwargs):
            if session.request.await_count == 2:
                ready.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.append(url.rsplit("/", 1)[1])

        session.request.side_effect = respond
        async with AsyncClient(session=session, workers=2) as client:
            task = asyncio.create_task(client.history("A B C"))
            await asyncio.wait_for(ready.wait(), 3)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert sorted(cancelled) == ["A", "B"]
            session.request.side_effect = None
            session.request.return_value = envelope("chart", [chart([1], close=[1])])
            assert (await asyncio.wait_for(client.history("C"), 3)).data["C"]

    async def test_rate_limit_cancels_pending_work(self):
        session = AsyncMock()
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def respond(method, url, **kwargs):
            if url.endswith("/A"):
                await started.wait()
                return reply({}, status=429)
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        session.request.side_effect = respond
        async with AsyncClient(session=session, workers=2, retries=0) as client:
            with pytest.raises(SessionError) as err:
                await asyncio.wait_for(client.history("A B C"), 3)
            assert err.value.status == 429
            assert stopped.is_set()
            assert session.request.await_count == 2

    async def test_immediate_fatal_error_stops_refill(self):
        session = AsyncMock()
        session.request.return_value = reply({}, status=429)
        async with AsyncClient(session=session, workers=2, retries=0) as client:
            with pytest.raises(SessionError):
                await client.history("A B C")
        session.request.assert_awaited_once()

    async def test_native_research_and_quotes_share_auth(self):
        session = AsyncMock()

        async def respond(method, url, **kwargs):
            if url.endswith("/getcrumb"):
                return reply(text="token")
            assert kwargs["params"]["crumb"] == "token"
            if method == "POST":
                offset = json.loads(kwargs["data"])["offset"]
                return envelope(
                    "finance",
                    [
                        {
                            "criteriaMeta": {"offset": offset},
                            "documents": [
                                {
                                    "columns": [{"id": "id"}],
                                    "rows": [[offset]],
                                }
                            ],
                        }
                    ],
                )
            return envelope("quoteResponse", [{"symbol": "A"}])

        session.request.side_effect = respond
        async with AsyncClient(session=session) as client:
            reports, quotes = await asyncio.gather(
                client.reports(sector="Tech", limit=2), client.quotes("A")
            )
        assert reports.to_records() == [{"id": 0}, {"id": 1}]
        assert list(quotes.data) == ["A"]
        assert session.request.await_count == 4

    async def test_owned_session_and_native_batch(self):
        session = AsyncMock()
        session.request.side_effect = [
            reply(),
            reply(text="token"),
            envelope("quoteResponse", [{"symbol": "B"}, {"symbol": "A"}]),
        ]
        with patch("curl_cffi.requests.AsyncSession", return_value=session) as factory:
            async with AsyncClient(workers=5) as client:
                factory.assert_not_called()
                assert list((await client.quotes(["A", "B"])).data) == ["A", "B"]
            await client.close()
            factory.assert_called_once_with(impersonate="chrome", max_clients=5)
            assert session.request.await_count == 3
            session.close.assert_awaited_once()
            with pytest.raises(SessionError, match="closed"):
                await client.history("A")

    async def test_async_pagination(self):
        session = AsyncMock()
        session.request.side_effect = [
            envelope(
                "finance",
                [
                    {
                        "start": i,
                        "id": "custom",
                        "count": 1,
                        "quotes": [{"symbol": symbol}],
                    }
                ],
            )
            for i, symbol in enumerate("AB")
        ]
        async with AsyncClient(session=session) as client:
            rows = (await client.screeners("custom", limit=2)).to_records()
        assert [r["symbol"] for r in rows] == ["A", "B"]
        assert session.request.await_count == 2


@pytest.mark.parametrize("engine", ["pandas", "polars"])
def test_async_financial_frames(engine):
    pytest.importorskip(engine)
    session = AsyncMock()
    session.request.return_value = envelope(
        "timeseries",
        [
            {
                "meta": {"type": ["EQT07_12M"]},
                "EQT07_12M": [
                    {"asOfDate": "2025-01-01", "restatedValue": {"raw": 123}}
                ],
            }
        ],
    )
    client = AsyncClient(session=session)

    async def fetch():
        async with client:
            return await client.income_statement("A B", metrics="TotalRevenue")

    result = asyncio.run(fetch())
    frame = getattr(result, "to_" + engine)(layout="wide")
    assert list(frame["TotalRevenue"]) == [123, 123]
    assert list(frame["symbol"]) == ["A", "B"]
    assert session.request.await_count == 2
