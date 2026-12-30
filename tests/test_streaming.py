"""Exercise subscriptions and transport failures with synthetic prices."""

import asyncio
import base64
import json
import os
import ssl
import struct
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

import yahooquery as yq

pytest.importorskip("google.protobuf")
pytest.importorskip("websockets")
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.exceptions import InvalidStatus
from websockets.http11 import Response

from yahooquery import streaming


def message(data):
    return json.dumps({"type": "pricing", "message": base64.b64encode(data).decode()})


def tick(symbol="A", price=10):
    # One ASCII symbol, a float, 1,500 milliseconds and an unknown future field.
    return message(
        b"\x0a\x01"
        + symbol.encode()
        + b"\x15"
        + struct.pack("<f", price)
        + b"\x18\xb8\x17\x70\x01"
    )


def test_decode_presence_units_and_optional_fields():
    update = streaming._decode(tick(price=0))
    assert update.price == 0 and update.symbol == "A"
    assert update.timestamp == datetime(1970, 1, 1, 0, 0, 1, 500000, tzinfo=UTC)
    assert update.currency is update.exchange is None
    assert streaming._decode('{"type":"heartbeat"}') is None
    other = streaming._decode(
        message(b"\x0a\x01B\x15\x00\x00\x80?\x18\x00\x22\x03USD\x2a\x03XYZ")
    )
    assert (other.exchange, other.currency, other.price) == ("XYZ", "USD", 1)


@pytest.mark.parametrize(
    "raw",
    [
        "[]",
        "invalid",
        '{"type":"pricing","message":"%"}',
        message(b"\x0a\x01B\x18\x00"),
        message(b"\x0a\x01B\x15\x00\x00\x00\x00"),
        message(b"\xff"),
        tick(price=float("nan")),
    ],
)
def test_invalid_tick(raw):
    with pytest.raises(yq.ResponseError):
        streaming._decode(raw)


def test_loopback_subscriptions_and_reconnect(monkeypatch):
    commands = []

    async def handle(socket):
        commands.append(json.loads(await socket.recv()))
        if len(commands) == 1:
            await socket.send(tick())
            commands.append(json.loads(await socket.recv()))
            commands.append(json.loads(await socket.recv()))
            await socket.send(tick("A", 42))
            await socket.close(code=1011)
        else:
            for n in range(40):
                await socket.send(tick("B", n))
            await socket.wait_closed()

    async def run():
        async with serve(handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]

            def local(uri, **kwargs):
                assert (
                    uri.startswith("wss://")
                    and kwargs["ssl"].verify_mode == ssl.CERT_REQUIRED
                )
                return connect(
                    f"ws://127.0.0.1:{port}", proxy=None, max_queue=kwargs["max_queue"]
                )

            monkeypatch.setattr(streaming, "connect", local)
            monkeypatch.setattr(streaming, "retry_delay", lambda _: 0)
            async with yq.stream_quotes("a A") as stream:
                assert (await anext(stream)).symbol == "A"
                await stream.subscribe(["a", "b"])
                await stream.unsubscribe("A")
                await stream.unsubscribe("A")
                prices = []
                async for update in stream:
                    assert update.symbol == "B"
                    prices.append(update.price)
                    await asyncio.sleep(0.001)
                    if len(prices) == 40:
                        break
                assert prices == list(range(40))
            with pytest.raises(StopAsyncIteration):
                await anext(stream)
            with pytest.raises(yq.SessionError):
                await stream.subscribe("A")
            with pytest.raises(yq.SessionError):
                async with stream:
                    pass

    async def bounded():
        async with asyncio.timeout(5):
            await run()

    asyncio.run(bounded())
    assert commands == [
        {"subscribe": ["A"]},
        {"subscribe": ["B"]},
        {"unsubscribe": ["A"]},
        {"subscribe": ["B"]},
    ]


def test_cancel_pending_read(monkeypatch):
    async def run():
        socket = AsyncMock()
        waiting = asyncio.Event()

        async def block():
            waiting.set()
            await asyncio.Event().wait()

        socket.recv.side_effect = block
        monkeypatch.setattr(streaming, "connect", AsyncMock(return_value=socket))
        async with yq.stream_quotes("A") as stream:
            task = asyncio.create_task(anext(stream))
            await asyncio.wait_for(waiting.wait(), 1)
            with pytest.raises(RuntimeError, match="reader"):
                await anext(stream)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            socket.recv.side_effect = [tick()]
            assert (await anext(stream)).price == 10
        socket.close.assert_awaited_once()

    asyncio.run(run())


@pytest.mark.parametrize(
    ("failure", "attempts"),
    [
        (OSError("private"), 3),
        (ssl.SSLError("private"), 1),
        (InvalidStatus(Response(429, "private", Headers())), 1),
    ],
)
def test_connection_failure(monkeypatch, failure, attempts):
    connect_mock = AsyncMock(side_effect=failure)
    monkeypatch.setattr(streaming, "connect", connect_mock)
    monkeypatch.setattr(streaming, "retry_delay", lambda _: 0)

    async def run():
        async with yq.stream_quotes("A", retries=2):
            pytest.fail("unexpected open")

    with pytest.raises(yq.SessionError) as exc:
        asyncio.run(run())
    assert "private" not in str(exc.value)
    assert connect_mock.await_count == attempts
    if isinstance(failure, InvalidStatus):
        assert exc.value.status == 429


def test_stream_validation():
    for bad in (-1, True, 1.5):
        with pytest.raises(ValueError):
            yq.stream_quotes("A", retries=bad)
    with pytest.raises(ValueError):
        yq.stream_quotes([])


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("YAHOOQUERY_LIVE") != "1", reason="requires public Yahoo requests"
)
def test_public_stream():
    async def run():
        async with (
            asyncio.timeout(45),
            yq.stream_quotes(["BTC-USD", "ETH-USD"]) as stream,
        ):
            first = await anext(stream)
            assert first.price > 0 and first.timestamp.tzinfo is UTC
            await stream.unsubscribe(first.symbol)
            other = await anext(stream)
            assert {first.symbol, other.symbol} == {"BTC-USD", "ETH-USD"}

    asyncio.run(run())
