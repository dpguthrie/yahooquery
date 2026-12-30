"""Async price updates from Yahoo's public WebSocket."""

from __future__ import annotations

import asyncio
import base64
import json
import math
import ssl
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Self

import certifi
from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.message import DecodeError
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException
from websockets.typing import Origin

from ._retry import retry_delay
from .data import Names, symbol_names
from .transport import HOME, ResponseError, SessionError


@dataclass(frozen=True, slots=True)
class QuoteTick:
    """One source update. Time is UTC and currency may be absent."""

    symbol: str
    price: float
    timestamp: datetime
    currency: str | None
    exchange: str | None


def _price_message():
    # Proto2 presence distinguishes an omitted price from an explicit zero.
    schema = descriptor_pb2.FileDescriptorProto(name="tick.proto", syntax="proto2")
    tick = schema.message_type.add(name="Tick")
    field = descriptor_pb2.FieldDescriptorProto
    for number, name, kind in (
        (1, "symbol", field.TYPE_STRING),
        (2, "price", field.TYPE_FLOAT),
        (3, "milliseconds", field.TYPE_SINT64),
        (4, "currency", field.TYPE_STRING),
        (5, "exchange", field.TYPE_STRING),
    ):
        tick.field.add(number=number, name=name, type=kind, label=field.LABEL_OPTIONAL)
    pool = descriptor_pool.DescriptorPool()
    pool.Add(schema)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("Tick"))


_Price = _price_message()


def _decode(raw: str | bytes) -> QuoteTick | None:
    try:
        envelope = json.loads(raw)
        if not isinstance(envelope, dict):
            raise ValueError
        if envelope.get("type") != "pricing":
            return None
        payload = base64.b64decode(envelope["message"], validate=True)
        msg = _Price.FromString(payload)
        if (
            not isinstance(msg.symbol, str)
            or not msg.symbol
            or not msg.HasField("price")
            or not math.isfinite(msg.price)
            or not msg.HasField("milliseconds")
        ):
            raise ValueError
        seconds, ms = divmod(msg.milliseconds, 1000)
        timestamp = datetime.fromtimestamp(seconds, UTC).replace(microsecond=ms * 1000)
        return QuoteTick(
            msg.symbol, msg.price, timestamp, msg.currency or None, msg.exchange or None
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        OSError,
        DecodeError,
    ):
        raise ResponseError("Invalid streaming price update") from None


class QuoteStream:
    """One bounded WebSocket subscription with a single async reader."""

    def __init__(self, symbols: Names, *, retries: int = 2):
        if type(retries) is not int or retries < 0:
            raise ValueError("retries must be a nonnegative integer")
        self._symbols = dict.fromkeys(symbol_names(symbols))
        self._retries = retries
        self._socket: ClientConnection | None = None
        self._lock = asyncio.Lock()
        self._closed = False
        self._reading = False

    async def __aenter__(self) -> Self:
        async with self._lock:
            if self._socket is not None or self._closed:
                raise SessionError("Use a fresh stream for each context")
            await self._open(0)
        return self

    async def __aexit__(self, *args) -> None:
        async with self._lock:
            self._closed = True
            if self._socket is not None:
                await self._socket.close()
                self._socket = None

    async def _open(self, attempt: int) -> int:
        while attempt <= self._retries:
            if attempt:
                await asyncio.sleep(retry_delay(attempt - 1))
            try:
                socket = await connect(
                    "wss://streamer.finance.yahoo.com/?version=2",
                    origin=Origin(HOME),
                    ssl=ssl.create_default_context(cafile=certifi.where()),
                    max_queue=16,
                    max_size=65536,
                )
                try:
                    if self._symbols:
                        await socket.send(
                            json.dumps({"subscribe": list(self._symbols)})
                        )
                except BaseException:
                    await socket.close()
                    raise
                self._socket = socket
                return attempt
            except InvalidStatus as exc:
                raise SessionError(
                    "Yahoo rejected the stream", status=exc.response.status_code
                ) from None
            except ssl.SSLError:
                raise SessionError("Stream TLS handshake failed") from None
            except (OSError, ConnectionClosed):
                attempt += 1
            except WebSocketException:
                raise SessionError("Stream handshake failed") from None
        raise SessionError("Stream disconnected and retry budget exhausted")

    async def subscribe(self, symbols: Names) -> None:
        """Add symbols without duplicating active subscriptions."""
        await self._change("subscribe", symbols)

    async def unsubscribe(self, symbols: Names) -> None:
        """Stop delivering symbols, including any queued updates."""
        await self._change("unsubscribe", symbols)

    async def _change(self, action: str, symbols: Names) -> None:
        names = symbol_names(symbols)
        async with self._lock:
            if self._socket is None or self._closed:
                raise SessionError("Open the stream with async with")
            adding = action == "subscribe"
            changed = [name for name in names if (name in self._symbols) != adding]
            if not changed:
                return
            try:
                await self._socket.send(json.dumps({action: changed}))
            except ConnectionClosed:
                # The next read resubscribes with the updated set.
                pass
            if adding:
                self._symbols.update(dict.fromkeys(changed))
            else:
                for name in changed:
                    del self._symbols[name]

    def __aiter__(self) -> Self:
        return self

    async def __anext__(self) -> QuoteTick:
        if self._reading:
            raise RuntimeError("Only one stream reader is supported")
        self._reading = True
        try:
            attempt = 0
            while not self._closed:
                if self._socket is None:
                    raise SessionError("Open the stream with async with")
                try:
                    tick = _decode(await self._socket.recv())
                except ConnectionClosed:
                    async with self._lock:
                        if not self._closed:
                            attempt = await self._open(attempt + 1)
                    continue
                if tick and tick.symbol in self._symbols and not self._closed:
                    return tick
            raise StopAsyncIteration
        finally:
            self._reading = False
