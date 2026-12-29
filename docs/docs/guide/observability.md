# Observe HTTP requests

Pass `event_hooks` to either client to measure latency, count retries and track rate limits without a monitoring dependency. Hooks observe individual HTTP attempts. One method call may fetch several symbols, authenticate or retry. An HTTP success can still contain a Yahoo data error. Check [result.errors](../errors.md) for the outcome of each symbol.

## Log responses and retries

```python
import yahooquery as yq


def observe(event: yq.Event):
    print(event.name, event.endpoint, event.attempt, event.status_code)
    if event.elapsed is not None:
        print("HTTP seconds", event.elapsed)
    if event.delay is not None:
        print("Delay in seconds", event.delay)


hooks: yq.EventHooks = {"response": [observe], "retry": [observe], "error": [observe]}
with yq.Client(event_hooks=hooks) as client:
    result = client.history(["AAPL", "MSFT"])
```

## Observe async requests

Use `async def` callbacks for `yq.AsyncClient`. Each callback receives one immutable `yq.Event`. The client awaits the callbacks in registration order for each event.

```python
import asyncio

import yahooquery as yq


async def report_limit(event: yq.Event):
    print(event.endpoint, event.status_code, event.delay)


async def main():
    hooks: yq.AsyncEventHooks = {"rate_limit": [report_limit]}
    async with yq.AsyncClient(event_hooks=hooks) as client:
        return await client.history(["AAPL", "MSFT"])


result = asyncio.run(main())
```

## Event reference

| `event.name` | Trigger | Additional fields |
| --- | --- | --- |
| `request` | After admission to a worker slot, before pacing and transmission | None |
| `response` | A response arrives, including failed HTTP statuses | `status_code`, `elapsed` |
| `retry` | A transient retry or authentication refresh is scheduled | `delay` and either `status_code` or `error_type` |
| `rate_limit` | Yahoo responds with HTTP 429, even when no retries remain | `status_code`, `delay` |
| `error` | Terminal HTTP failure, transport exception or client-wide session rejection | `status_code` or `error_type` when available |

Every event includes the HTTP `method`, an `endpoint` family such as `chart` or `quoteSummary`, and a one-based `attempt`. A fresh request after authentication starts a new attempt count. `elapsed` measures HTTP time in seconds. `delay` is the proposed wait in seconds. Pacing or another rate limit may extend the wait. `error_type` is an exception class name. Unavailable fields are `None`. Events omit raw URLs, symbols, query parameters, headers, cookies, bodies and exception messages.

For example, a 429 followed by a successful retry emits `request`, `response`, `rate_limit`, `retry`, `request`, `response`. With `retries=0` the same 429 ends with `rate_limit`, `error`.

## Callback behavior

Supply a list or tuple of callbacks per event name. The client copies the registration at construction. Use ordinary functions for `yq.Client` and coroutine functions for `yq.AsyncClient`. Unknown event names raise `ValueError`. Invalid registrations raise `TypeError`.

Keep callbacks short. They run inline and different attempts may overlap. Use thread-safe counters in synchronous callbacks. Avoid calling the same client from a hook, since it may already hold a request slot or authentication lock. If a callback raises an ordinary exception, the `yahooquery` logger emits a warning without exception details and the other callbacks continue. Task cancellation propagates.
