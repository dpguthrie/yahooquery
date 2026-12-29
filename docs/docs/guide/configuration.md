# Configure yq.Client and yq.AsyncClient

Both clients accept the same keyword-only settings. See [all argument types, defaults and country names](../api.md#clients). Use [event hooks](observability.md) to measure HTTP attempts.

## Environment variables

The clients read these variables once at construction. Explicit arguments win, even if you supply the default value. Invalid settings raise `ValueError`. Use `trust_env=False` to ignore all seven variables and disable environment proxy and CA bundle discovery for sessions yahooquery creates.

| Argument | Environment variable | Default | Example value in the environment |
| --- | --- | --- | --- |
| `country` | `YAHOOQUERY_COUNTRY` | `"united states"` | `Canada` |
| `timeout` | `YAHOOQUERY_TIMEOUT` | `10` | `15` or `3,12` |
| `workers` | `YAHOOQUERY_WORKERS` | `4` | `8` |
| `retries` | `YAHOOQUERY_RETRIES` | `2` | `0` |
| `max_retry_wait` | `YAHOOQUERY_MAX_RETRY_WAIT` | `30` | `60` |
| `max_requests_per_second` | `YAHOOQUERY_MAX_REQUESTS_PER_SECOND` | `None` | `2.5` |
| `proxy` | `YAHOOQUERY_PROXY` | Automatic | `http://proxy.example:8080` |

Set `headers`, `trust_env`, `event_hooks` and `session` in Python. Country names ignore case and select Yahoo language and region. They do not convert prices, currencies or exchange time zones.

```sh
export YAHOOQUERY_TIMEOUT=15
export YAHOOQUERY_WORKERS=8
```

```python
import yahooquery as yq

with yq.Client(workers=4) as client:
    result = client.history(["AAPL", "MSFT"])  # Four workers, 15-second timeout.
```

## Pace requests

Use `workers` for simultaneous requests and `max_requests_per_second` for the frequency of new starts. For example, `workers=5, max_requests_per_second=2` allows up to five in flight and spaces starts at least half a second apart. The first starts immediately. A positive fractional rate such as `0.5` allows one start every two seconds. Pass `None` to disable pacing. Authentication, retries and concurrent calls share the same budget on a client. Separate clients have independent budgets.

A single `timeout` applies to each HTTP attempt. Each timeout value must be at least 0.001 seconds because curl_cffi uses millisecond precision. For `timeout=(3, 12)`, curl_cffi allows up to three seconds to connect and fifteen seconds for the whole attempt. Queueing, retries, hooks and pacing can extend the total time of a method call. Use `retries=0` to disable transient retries. The [retry policy](../errors.md#retry-behavior) honors Yahoo cooldowns independently of pacing.

## Configure network access

For a client-owned session, `proxy` overrides `YAHOOQUERY_PROXY`. Otherwise libcurl can use standard proxy variables such as `HTTPS_PROXY` and `ALL_PROXY`. With `trust_env=True`, `NO_PROXY` can bypass a proxy for listed hosts. Explicit `proxy=None` disables proxy discovery. An explicit URL still works with `trust_env=False`. Supported schemes are `http`, `https`, `socks4`, `socks4a`, `socks5` and `socks5h`.

```python
import yahooquery as yq

with yq.Client(headers={"Accept-Language": "en-GB"}, timeout=(3, 12)) as client:
    result = client.history("VOD.L")
```

The client copies custom headers at construction. They apply to every request, including session setup, and override matching browser defaults. Keep credentials out of global headers, source code and logs.

## Load a configuration file

Your application chooses the file. yahooquery never searches the working directory or home directory for configuration. Save this example as `settings.toml`.

```toml
[yahooquery]
workers = 5
timeout = 15
max_requests_per_second = 2
```

```python
import tomllib

import yahooquery as yq

with open("settings.toml", "rb") as file:
    settings = tomllib.load(file)["yahooquery"]

with yq.Client(**settings) as client:
    result = client.history("AAPL")
```

File values passed this way are explicit arguments. For a timeout pair, convert a TOML array to a tuple first. For a `.env` file, optionally install `python-dotenv` in your application and load it before creating clients. Existing environment variables take precedence by default.

```python
import yahooquery as yq
from dotenv import load_dotenv

load_dotenv(".env")
with yq.Client() as client:
    result = client.history("AAPL")
```

## Reuse a synchronous client

```python
import yahooquery as yq

with yq.Client(country="Canada", timeout=15, workers=5, retries=1) as client:
    result = client.history(["RY.TO", "TD.TO"], period="1mo")
    trending = client.trending()

print(result.errors)
print(result.to_records(allow_partial=True)[:2])
```

Creating the client makes no requests. Reuse it for related calls so connections and authentication can be reused. If you do not use a context manager, call `client.close()` in a `finally` block. Do not reuse a closed client.

## Reuse an async client

```python
import asyncio

import yahooquery as yq

async def main():
    async with yq.AsyncClient(country="Canada", timeout=15, workers=5, retries=1) as client:
        result = await client.history(["RY.TO", "TD.TO"], period="1mo")
    print(result.errors)
    print(result.to_records(allow_partial=True)[:2])

asyncio.run(main())
```

Use one event loop per client. In a notebook with a running loop, replace the last line with `await main()`. Outside a context manager, use `await client.close()`. See [async applications](async.md) for concurrent calls and cancellation, or [reuse a client in FastAPI](async.md#reuse-a-client-in-fastapi) for startup, request handling and shutdown.

## Bring an existing session

A supplied curl_cffi session owns its proxy, headers and environment policy. The client ignores `YAHOOQUERY_PROXY` for that session and rejects a proxy URL or headers passed alongside `session`. Setting `trust_env=False` on the client skips package variables but cannot change the supplied session. The client supplies its own timeout on each request. Keep the session open until all users have finished.

```python
import yahooquery as yq
from curl_cffi import requests

with requests.Session(impersonate="chrome") as session:
    with yq.Client(session=session, timeout=20) as client:
        result = client.history("AAPL", period="5d")
    print(result.to_records()[:1])
```

```python
import asyncio

import yahooquery as yq
from curl_cffi import requests

async def main():
    async with requests.AsyncSession(impersonate="chrome", max_clients=5) as session:
        async with yq.AsyncClient(session=session, workers=5) as client:
            result = await client.history("AAPL", period="5d")
    print(result.to_records()[:1])

asyncio.run(main())
```

With a supplied async session, its connection limit may reduce effective concurrency. To route requests through a proxy, pass `proxy=proxy_url` to the session constructor. Keep credentials and cookies out of source code and logs.

## Authentication and consent

By default the client creates a Chrome-profile session. It obtains a Yahoo crumb when an endpoint needs one. For a supplied session, the client skips the initial Yahoo home page visit. Prepare any required cookies, consent or subscriber authorization before passing the session in. The client accepts no username, password or browser-login arguments.

An authorization failure may trigger one refresh, even with `retries=0`. See [errors and retries](../errors.md) for rate limits and per-symbol failures. [Subscriber methods](discovery.md#subscriber-access) require the appropriate account permissions.
