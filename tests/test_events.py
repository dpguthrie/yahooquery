"""HTTP-level events and safe callback handling."""

import asyncio
from dataclasses import FrozenInstanceError
from unittest.mock import AsyncMock

import pytest
from curl_cffi import requests

import yahooquery as yq

from .conftest import envelope, reply

EVENTS = ("request", "response", "retry", "rate_limit", "error")


def test_http_events_are_immutable_and_sanitized(session):
    events = []
    session.request.side_effect = [
        reply(text="hidden-crumb"),
        reply(status=429, headers={"Retry-After": "0"}),
        reply({"error": "hidden-message"}, status=404),
    ]
    with yq.Client(
        session=session, event_hooks={name: [events.append] for name in EVENTS}
    ) as client:
        assert "PRIVATE" in client.price("PRIVATE").errors
    assert [e.name for e in events] == [
        "request",
        "response",
        "request",
        "response",
        "rate_limit",
        "retry",
        "request",
        "response",
        "error",
    ]
    assert events[0].endpoint == "crumb"
    assert events[2].endpoint == "quoteSummary"
    assert events[3].status_code == 429 and events[3].elapsed >= 0
    assert events[4].delay == events[5].delay == 0
    assert events[-1].status_code == 404 and events[-1].attempt == 2
    assert "hidden" not in repr(events) and "PRIVATE" not in repr(events)
    with pytest.raises(FrozenInstanceError):
        events[0].attempt = 0


def test_hook_failures_and_mutable_lists_do_not_affect_results(session, caplog):
    events = []

    def broken(event):
        raise RuntimeError("sensitive")

    callbacks = [broken, events.append]
    session.request.return_value = envelope("chart", [])
    with yq.Client(session=session, event_hooks={"response": callbacks}) as client:
        callbacks.clear()
        assert client.history("A").data == {"A": []}
    assert len(events) == 1
    assert "Failed response hook" in caplog.text
    assert "sensitive" not in caplog.text


def test_async_timeout_and_cancel():
    async def run():
        events = []

        async def record(event):
            events.append(event)

        session = AsyncMock()
        session.request.side_effect = requests.exceptions.Timeout("private")
        async with yq.AsyncClient(
            session=session, retries=0, event_hooks={n: [record] for n in EVENTS}
        ) as client:
            assert (await client.history("A")).errors
        assert [e.name for e in events] == ["request", "error"]
        assert events[-1].error_type == "Timeout"
        assert events[-1].status_code is None
        assert "private" not in repr(events)

        async def cancel(event):
            raise asyncio.CancelledError

        async with yq.AsyncClient(
            session=session, event_hooks={"request": [cancel]}
        ) as client:
            with pytest.raises(asyncio.CancelledError):
                await client.history("A")
        session.request.assert_awaited_once()

    asyncio.run(run())


def test_wrong_callback_types_are_rejected():
    with pytest.raises(TypeError, match="async"):
        yq.AsyncClient(event_hooks={"error": [print]})
    with pytest.raises(TypeError, match="synchronous"):
        yq.Client(event_hooks={"request": [AsyncMock()]})
    with pytest.raises(TypeError, match="list"):
        yq.Client(event_hooks={"retry": print})
    with pytest.raises(ValueError, match="Unknown"):
        yq.Client(event_hooks={"start": [print]})


def test_refresh_is_a_retry_not_a_terminal_error(session):
    events = []
    session.request.side_effect = [
        reply(text="old"),
        reply(status=401),
        reply(text="fresh"),
        envelope("quoteResponse", [{"symbol": "A"}]),
    ]
    with yq.Client(
        session=session,
        retries=0,
        event_hooks={"retry": [events.append], "error": [events.append]},
    ) as client:
        assert client.quotes("A").data
    assert len(events) == 1
    assert events[0].name == "retry" and events[0].status_code == 401
