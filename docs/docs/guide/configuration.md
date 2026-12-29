# Configure Client and AsyncClient

Install `yahooquery` for either client. Both constructors accept exactly five keyword-only options. See [constructor signatures and country names](../api.md#clients).

| Option | Default | What it controls |
| --- | --- | --- |
| `country` | `"united states"` | Yahoo language and region. Country names ignore case. This does not convert prices, currencies or exchange time zones. |
| `timeout` | `10` | Positive finite seconds per HTTP attempt. A call can make several requests and wait between attempts. |
| `workers` | `4` | Positive integer limiting simultaneous HTTP requests across the client. Use 1 for sequential requests. |
| `retries` | `2` | Non-negative integer counting extra attempts for transient failures. Use 0 to disable them. Authentication has its own refresh limit. |
| `session` | `None` | Let the client create a session or supply the matching curl_cffi session. You own a session you supply. |

## Reuse a synchronous client

```python
from yahooquery import Client

with Client(country="Canada", timeout=15, workers=5, retries=1) as client:
    result = client.history(["RY.TO", "TD.TO"], period="1mo")
    trending = client.trending()

print(result.errors)
print(result.to_records(allow_partial=True)[:2])
```

Creating the client makes no requests. Reuse it for related calls so connections and authentication can be reused. If you do not use a context manager, call `client.close()` in a `finally` block. Do not reuse a closed client.

## Reuse an async client

```python
import asyncio
from yahooquery import AsyncClient

async def main():
    async with AsyncClient(country="Canada", timeout=15, workers=5, retries=1) as client:
        result = await client.history(["RY.TO", "TD.TO"], period="1mo")
    print(result.errors)
    print(result.to_records(allow_partial=True)[:2])

asyncio.run(main())
```

Use one event loop per client. In a notebook with a running loop, replace the last line with `await main()`. Outside a context manager, use `await client.close()`. See [async applications](async.md) for concurrent calls and cancellation, or [reuse a client in FastAPI](async.md#reuse-a-client-in-fastapi) for startup, request handling and shutdown.

## Bring an existing session

Configure headers, a proxy or an existing authorized session through curl_cffi. Import `requests` from `curl_cffi`. The client supplies its own timeout on each request. Keep the session open until all users have finished.

```python
from curl_cffi import requests
from yahooquery import Client

with requests.Session(impersonate="chrome") as session:
    with Client(session=session, timeout=20) as client:
        result = client.history("AAPL", period="5d")
    print(result.to_records()[:1])
```

```python
import asyncio
from curl_cffi import requests
from yahooquery import AsyncClient

async def main():
    async with requests.AsyncSession(impersonate="chrome", max_clients=5) as session:
        async with AsyncClient(session=session, workers=5) as client:
            result = await client.history("AAPL", period="5d")
    print(result.to_records()[:1])

asyncio.run(main())
```

With a supplied async session, its connection limit may reduce effective concurrency. To route requests through a proxy, pass `proxy=proxy_url` to the session constructor. Keep credentials and cookies out of source code and logs.

## Authentication and consent

By default the client creates a Chrome-profile session. It obtains a Yahoo crumb when an endpoint needs one. For a supplied session, the client skips the initial Yahoo home page visit. Prepare any required cookies, consent or subscriber authorization before passing the session in. The client accepts no username, password or browser-login arguments.

An authorization failure may trigger one refresh, even with `retries=0`. See [errors and retries](../errors.md) for rate limits and per-symbol failures. [Subscriber methods](discovery.md#subscriber-access) require the appropriate account permissions.
