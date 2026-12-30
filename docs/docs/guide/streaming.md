# Stream price updates

Use `yq.stream_quotes()` to receive price updates over one public Yahoo WebSocket. Install the optional dependencies with `uv add "yahooquery[stream]"` or `python -m pip install "yahooquery[stream]"`.

## Read one update

Save this example as `prices.py` and run `uv run python prices.py`. In a notebook with a running event loop, use `await main()` in place of `asyncio.run(main())`.

```python
import asyncio

import yahooquery as yq


async def main():
    async with yq.stream_quotes(["BTC-USD", "ETH-USD"]) as stream:
        try:
            async with asyncio.timeout(30):
                tick = await anext(stream)
        except TimeoutError:
            print("No price arrived in 30 seconds")
            return
        print(tick.symbol, tick.price, tick.currency, tick.timestamp)


asyncio.run(main())
```

Yahoo can delay quotes, send repeated values or leave a symbol silent. An inactive market, a bad symbol and a listing with no feed can all look alike. Check [quotes](../api/quotes.md) for a snapshot and [validate](../api/validate.md) to check symbol recognition.

## Change subscriptions

```python
import yahooquery as yq


async def watch():
    async with yq.stream_quotes("AAPL", retries=2) as stream:
        await stream.subscribe(["MSFT", "NVDA"])
        await stream.unsubscribe("AAPL")
        async for tick in stream:
            print(tick.symbol, tick.price, tick.timestamp)
```

Use a single reader. Another task can change subscriptions on the open stream. A slow reader falls behind as the transport buffers messages. The socket uses a high-water mark of 16 frames and a maximum message size of 64 KiB. No separate background task collects updates for you. If you hand ticks to other tasks, bound your own queue.

## API reference

`yq.stream_quotes(symbols, *, retries=2)` returns a `yahooquery.streaming.QuoteStream`. Constructing it makes no network request. Entering `async with` opens the connection and sends the initial subscription. Leaving the context closes the connection, including on cancellation. Create a new stream for a new context. It owns its connection independently of your HTTP clients and their settings, hooks and sessions.

| Argument | Accepted values | Default |
| --- | --- | --- |
| `symbols` | A ticker, a comma- or space-separated string, or an iterable of ticker strings. Names are trimmed, uppercased and deduplicated. | Required |
| `retries` | Nonnegative integer. Maximum additional connection attempts on opening or between delivered updates. Use 0 to disable retries. | 2 |

- `await stream.subscribe(symbols)` adds names using the same input format. Already active names are ignored.
- `await stream.unsubscribe(symbols)` removes names. Unknown names are ignored. Both operations return `None`. If you remove every symbol, reading waits for another subscription and update.
- `await anext(stream)` or `async for tick in stream` returns one immutable `yahooquery.streaming.QuoteTick` at a time. Concurrent reads raise `RuntimeError`. Use `asyncio.timeout()` to bound a wait.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `symbol` | `str` | Active symbol that produced the update |
| `price` | `float` | Price at the precision sent by Yahoo, without rounding or currency conversion |
| `timestamp` | aware `datetime` | Source time in UTC, decoded from Unix milliseconds. This may precede receipt by several minutes. |
| `currency` | `str` or `None` | Currency when supplied. No inference from the ticker. |
| `exchange` | `str` or `None` | Yahoo exchange code when supplied |

After a disconnection, the reader retries with increasing delays and resubscribes to the active names. Updates during a gap can be lost. There is no replay or guarantee of unique or ordered timestamps. A rejected handshake, TLS failure or exhausted retries raises `yq.SessionError`. Malformed price messages raise `yq.ResponseError`. Invalid inputs raise `ValueError`. Installing without the extra keeps the HTTP APIs available and calling `stream_quotes()` raises `ImportError`.
