import asyncio
from email.utils import formatdate
from threading import Barrier, Event
from unittest.mock import AsyncMock, Mock

import pytest
from curl_cffi import requests

from yahooquery import AsyncClient, Client, SessionError, _retry
from yahooquery.transport import AsyncConnection, Connection

from .conftest import chart, envelope, reply


@pytest.fixture
def clock(monkeypatch):
    now = Mock()
    now.monotonic.return_value = 100.0
    now.time.return_value = 1700000000
    monkeypatch.setattr(_retry, "time", now)

    def sleep(seconds):
        now.monotonic.return_value += seconds

    now.sleep.side_effect = sleep
    monkeypatch.setattr(Connection, "sleep", now.sleep)
    return now


@pytest.mark.parametrize("retries", [-1, True, 1.5])
def test_bad_budget(retries):
    for factory in (Client, AsyncClient):
        with pytest.raises(ValueError, match="retries"):
            factory(retries=retries)


def test_jitter_and_delay_headers(clock):
    for attempt in range(5):
        assert (
            0.25 * 2**attempt
            <= _retry.retry_delay(attempt, "invalid")
            <= 0.5 * 2**attempt
        )
    assert _retry.retry_delay(1000) <= 30
    assert _retry.retry_delay(0, formatdate(clock.time() + 8, usegmt=True)) == 8
    assert _retry.retry_delay(0, formatdate(clock.time() - 8, usegmt=True)) == 0


@pytest.mark.parametrize("status", [502, 503, 504, 429])
def test_transient_recovery(clock, session, status):
    session.request.side_effect = [
        reply(status=status, headers={"Retry-After": "2"}),
        reply(
            status=status,
            headers={"Retry-After": formatdate(clock.time() + 5, usegmt=True)},
        ),
        envelope("chart", [chart([1], close=[10])]),
    ]
    with Client(session=session) as client:
        assert client.history("A").data["A"][0]["close"] == 10
    assert [call.args[0] for call in clock.sleep.call_args_list] == [2, 5]
    assert session.request.call_count == 3


def test_timeout_redaction_and_exhaustion(clock, session):
    session.request.side_effect = requests.exceptions.Timeout("secret")
    with Client(session=session, retries=1) as client:
        result = client.history("A")
    assert "secret" not in str(result.errors["A"])
    assert session.request.call_count == 2
    clock.sleep.assert_called_once()


def test_read_only_post_retries_same_page(clock, session):
    session.request.side_effect = [
        reply(text="token"),
        reply(status=503),
        envelope("finance", [{"criteriaMeta": {"offset": 17}, "documents": []}]),
    ]
    with Client(session=session) as client:
        assert not client.reports(offset=17).data
    _, first, retry = session.request.call_args_list
    assert first == retry and retry.args[0] == "POST"
    clock.sleep.assert_called_once()


def test_long_cooldown_is_shared_only_within_client(clock, session):
    session.request.side_effect = [
        reply(status=429, headers={"Retry-After": "75"}),
        envelope("chart", []),
        envelope("chart", []),
    ]
    with Client(session=session) as client:
        for symbol in "AB":
            with pytest.raises(SessionError) as err:
                client.history(symbol)
            assert err.value.status == 429
        session.request.assert_called_once()
        clock.sleep.assert_not_called()
        with Client(session=session) as other:
            assert other.history("B").data == {"B": []}
        clock.monotonic.return_value += 75
        assert client.history("C").data == {"C": []}


def test_retry_after_never_shortened(clock, session):
    session.request.return_value = reply({}, status=503, headers={"Retry-After": "60"})
    with Client(session=session) as client:
        assert client.history("A").errors["A"].status == 503
    clock.sleep.assert_not_called()
    session.request.assert_called_once()


def test_rate_limit_one_probe_across_threads(clock, session):
    first = Barrier(2, timeout=3)
    second_limited = Event()
    probe = Event()

    def respond(method, url, **kwargs):
        if session.request.call_count <= 2:
            first.wait()
            return reply(status=429, headers={"Retry-After": "2"})
        if not probe.is_set():
            assert second_limited.wait(3)
            probe.set()
        return envelope("chart", [])

    with Client(session=session, workers=2) as client:
        session.request.side_effect = respond
        pause = client._http._rate.pause
        both = Barrier(2, timeout=3)

        def paused(*args, **kwargs):
            pause(*args, **kwargs)
            both.wait()
            second_limited.set()

        client._http._rate.pause = paused
        assert list(client.history("A B").data) == ["A", "B"]
    clock.sleep.assert_called_once_with(2)
    assert session.request.call_count == 4


def test_async_cooldown_cancellation(clock, monkeypatch):
    async def run():
        session = AsyncMock()
        session.request.side_effect = [
            reply(status=429, headers={"Retry-After": "3"}),
            envelope("chart", []),
        ]
        waiting = asyncio.Event()

        async def delay(seconds):
            waiting.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(AsyncConnection, "sleep", staticmethod(delay))
        async with AsyncClient(session=session, workers=1) as client:
            pending = asyncio.create_task(client.history("A"))
            await asyncio.wait_for(waiting.wait(), 3)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
            clock.monotonic.return_value += 3
            assert (await asyncio.wait_for(client.history("B"), 3)).data == {"B": []}

    asyncio.run(run())


def test_async_waiters_share_recovery(clock, monkeypatch):
    async def run():
        session = AsyncMock()
        waiting = asyncio.Event()
        release = asyncio.Event()
        probe = asyncio.Event()
        finish = asyncio.Event()

        async def delay(seconds):
            waiting.set()
            await release.wait()
            clock.sleep(seconds)

        async def respond(method, url, **kwargs):
            if session.request.await_count == 1:
                return reply(status=429, headers={"Retry-After": "2"})
            if session.request.await_count == 2:
                probe.set()
                await finish.wait()
            return envelope("chart", [])

        monkeypatch.setattr(AsyncConnection, "sleep", staticmethod(delay))
        session.request.side_effect = respond
        async with AsyncClient(session=session) as client:
            a = asyncio.create_task(client.history("A"))
            await waiting.wait()
            b = asyncio.create_task(client.history("B"))
            await asyncio.sleep(0)
            assert session.request.await_count == 1
            release.set()
            await probe.wait()
            await asyncio.sleep(0)
            assert session.request.await_count == 2
            finish.set()
            assert [r.data for r in await asyncio.gather(a, b)] == [
                {"A": []},
                {"B": []},
            ]

    async def bounded():
        await asyncio.wait_for(run(), 3)

    asyncio.run(bounded())


def test_recovery_after_exhausted_budget(clock, session):
    throttled = reply(status=429, headers={"Retry-After": "2"})
    session.request.side_effect = [
        throttled,
        throttled,
        throttled,
        envelope("chart", []),
    ]
    with Client(session=session, retries=1) as client:
        with pytest.raises(SessionError):
            client.history("A")
        clock.monotonic.return_value += 3
        assert client.history("B").data == {"B": []}
    assert clock.sleep.call_count == 2


def test_later_response_extends_cooldown(clock):
    rate = _retry.RateLimit()
    rate.pause(3, exhausted=False)
    clock.monotonic.return_value += 2
    rate.pause(6, exhausted=False)
    rate.pause(1, exhausted=False)
    clock.monotonic.return_value += 1
    rate.resume()
    assert rate.remaining() == 5


@pytest.mark.parametrize("status", [429, 503])
def test_configurable_retry_wait(clock, session, status):
    session.request.side_effect = [
        reply({}, status=status, headers={"Retry-After": "31"}),
        envelope("chart", []),
    ]
    with Client(session=session, max_retry_wait=35) as client:
        assert client.history("A").data == {"A": []}
    clock.sleep.assert_called_once_with(31)
    clock.sleep.reset_mock()
    session.request.side_effect = [
        reply({}, status=status, headers={"Retry-After": "2"})
    ]
    with Client(session=session, max_retry_wait=1) as client:
        if status == 429:
            with pytest.raises(SessionError):
                client.history("B")
        else:
            assert client.history("B").errors["B"].status == 503
    clock.sleep.assert_not_called()
    assert 0 < _retry.retry_delay(10, max_wait=0.1) <= 0.1


def test_pacing_includes_setup_retries_and_regular_calls(clock, session):
    starts = []
    responses = iter(
        [
            reply(text="token"),
            reply(status=503, headers={"Retry-After": "0"}),
            envelope("quoteResponse", [{"symbol": "A"}]),
            envelope("chart", []),
        ]
    )

    def respond(*args, **kwargs):
        starts.append(clock.monotonic())
        return next(responses)

    session.request.side_effect = respond
    with Client(session=session, max_requests_per_second=2) as client:
        assert client.quotes("A").data
        assert client.history("B").data
    assert starts == [100, 100.5, 101, 101.5]


def test_async_pacing_overlaps_and_recovers_after_cancellation(clock, monkeypatch):
    async def run():
        session = AsyncMock()
        starts = []
        waiting = asyncio.Event()

        async def delay(seconds):
            waiting.set()
            await asyncio.Event().wait()

        async def advance(seconds):
            clock.sleep(seconds)
            await asyncio.sleep(0)

        async def respond(*args, **kwargs):
            starts.append(clock.monotonic())
            await asyncio.sleep(0)
            return envelope("chart", [])

        session.request.side_effect = respond
        monkeypatch.setattr(AsyncConnection, "sleep", staticmethod(delay))
        async with AsyncClient(session=session, max_requests_per_second=2) as client:
            await client.history("A")
            blocked = asyncio.create_task(client.history("B"))
            await asyncio.wait_for(waiting.wait(), 1)
            blocked.cancel()
            with pytest.raises(asyncio.CancelledError):
                await blocked
            monkeypatch.setattr(AsyncConnection, "sleep", staticmethod(advance))
            await asyncio.gather(client.history("C D"), client.history("E"))
        assert starts == [100, 100.5, 101, 101.5]

    asyncio.run(run())
