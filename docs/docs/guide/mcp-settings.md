# Configure MCP tools, limits and files

Start with [the standard launcher](mcp.md#launch-with-uvx). It returns small results inline and keeps larger results in memory for paging. By default it writes no result files. Python `Client` and `AsyncClient` have no MCP delivery limits.

## Choose tools

You can limit what a host can discover and call. Leave both
settings unset for the standard tools. For a price assistant that also needs
metric definitions, add these entries to the launcher's `env` object and restart
the host.

```json
{
  "YAHOOQUERY_MCP_TOOLSETS": "core",
  "YAHOOQUERY_MCP_TOOLS": "get_financial_metric"
}
```

| Toolset | Query tools |
| --- | --- |
| `core` | `lookup_instruments`, `get_quotes`, `get_price_history` |
| `financials` | `get_financial_templates`, `search_financial_metrics`, `get_financial_metric`, `get_financials` |
| `screening` | `screen_instruments`, `get_screen_fields`, `get_screen_values` |
| `research` | `get_company_profile`, `get_key_statistics`, `get_earnings_history`, `get_analyst_estimates`, `get_sec_filings`, `get_news`, `get_calendar` |
| `markets` | `get_market_summary`, `get_related_symbols`, `get_corporate_actions` |
| `discovery` | `search_fields`, `get_field`, `search_screeners`, `get_screen_fields`, `get_screen_values` |
| `ownership` | `get_ownership`, `get_insider_transactions` |
| `funds` | `get_fund_profile`, `get_fund_holdings` |
| `derivatives` | `get_option_expirations`, `get_options`, `get_futures_chain` |
| `default` | `core`, `financials` and `screening` |
| `all` | All registered tools, including any added in future versions |

Use comma-separated names in either setting. The server combines the two lists,
removes duplicates and keeps registry order. Setting only `YAHOOQUERY_MCP_TOOLS`
selects exactly those query tools. The server adds `get_result_page` automatically
when a selected tool supports paging and overflow is not `error`. Leave it out of
your selection. Blank entries, unknown names and selections that leave no tools
stop startup.

In a Python launcher, use the same names as tuples. This example enables the two
offline financial discovery tools and paging.

```python
from yahooquery.mcp.server import ServerSettings, create_server

settings = ServerSettings(tools=("search_financial_metrics", "get_financial_metric"))
server = create_server(settings=settings)
```

If you [register custom tools](mcp.md#extend-the-server-in-your-application),
`create_server(tools=...)` replaces the registry. With no selection, every tool
in that registry is available. Settings filter the replacement registry by name.
Even `all` cannot restore removed tools. Call `tools/list` to check the effective
catalog.

## Use local files

Enable files when the server and agent share a filesystem and the agent can run code. A server in a container or on another machine may need a shared mount. For an agent that can only call tools, keep the default paging behavior.

```json
{
  "mcpServers": {
    "yahooquery": {
      "command": "uvx",
      "args": ["--from", "yahooquery[mcp]==3.13.0", "yahooquery-mcp"],
      "env": {
        "YAHOOQUERY_MCP_LOCAL_RESULTS": "true"
      }
    }
  }
}
```

Restart the host. Request five years of daily history, or ask for a file explicitly with these arguments to `get_price_history`.

```json
{"symbols":["AAPL","MSFT"],"period":"5y","fields":["close"],"delivery":"artifact"}
```

When `meta.preview_only` is true, the inline rows are a sample. Read the complete JSON envelope in the same session. The following example uses the structured tool response as `page`.

```python
import json
from pathlib import Path

artifact = page["meta"]["artifact"]
result = json.loads(Path(artifact["path"]).read_bytes())
assert len(result["data"]) == artifact["rows"]
if result["errors"] or result["meta"]["empty"]:
    print(result["errors"], result["meta"]["empty"])
else:
    print(len(result["data"]))
```

The artifact contains the full selected data for this fetch, errors and metadata. Its descriptor includes `uri`, `media_type`, `bytes`, `rows`, local `path` when applicable and `expires_at` when known. If the list of missing series alone exceeds the preview budget, `meta.coverage_in_file=true` signals that the reply omits those lists. Read `meta.missing` and `meta.unsupported` in the file before using any values. Keep paths and private URLs out of logs and chat. Process the file locally and return the calculation. If the path is inaccessible, discard the preview and follow `next_cursor` from the first row when available. Otherwise request a smaller page or narrower fields.

A private session folder is created on first use in the system temporary directory. To choose its parent, set `YAHOOQUERY_MCP_RESULT_DIR` to an existing absolute directory writable by the server. This enables local results on its own. Tools cannot supply a destination. Files and cursors expire, can be evicted early, and are removed on normal shutdown. Copy files you need to keep before closing the session. A hard process kill may leave temporary files behind.

## Settings reference

The command-line launcher reads the following environment variables at startup. In Python use `ServerSettings(...)` with the names in the first column. All numeric settings are positive integers. Omit optional values to use the defaults. For booleans use `true`, `false`, `1` or `0` in the environment. Invalid settings stop startup.

| Python setting | Environment variable | Default | Effect |
| --- | --- | --- | --- |
| `toolsets` | `YAHOOQUERY_MCP_TOOLSETS` | Unset | [Groups of tools](#choose-tools) to enable |
| `tools` | `YAHOOQUERY_MCP_TOOLS` | Unset | Individual query tools to enable |
| `max_symbols` | `YAHOOQUERY_MCP_MAX_SYMBOLS` | 20 | Entries per symbol input array |
| `max_metrics` | `YAHOOQUERY_MCP_MAX_METRICS` | 32 | Explicit financial names per call |
| `max_upstream_requests` | `YAHOOQUERY_MCP_MAX_UPSTREAM_REQUESTS` | 20 | Planned data requests including symbol fan-out, chart windows and financial batches |
| `max_history_bars` | `YAHOOQUERY_MCP_MAX_HISTORY_BARS` | 50,000 | Estimated total across symbols. Assumes continuous trading, so short trading days may return fewer rows. |
| `max_inline_rows` | `YAHOOQUERY_MCP_MAX_INLINE_ROWS` | Unset | Optional row ceiling per reply |
| `max_inline_bytes` | `YAHOOQUERY_MCP_MAX_INLINE_BYTES` | 65,536 | Compact UTF-8 JSON bytes including metadata, errors and cursor |
| `max_result_bytes` | `YAHOOQUERY_MCP_MAX_RESULT_BYTES` | 8,388,608 | Maximum complete selected JSON result per fetch, even when paging |
| `max_snapshot_bytes` | `YAHOOQUERY_MCP_MAX_SNAPSHOT_BYTES` | 16,777,216 | Retained serialized results per session. Least recently used results are evicted first. |
| `snapshot_ttl_seconds` | `YAHOOQUERY_MCP_SNAPSHOT_TTL_SECONDS` | 300 | Fixed lifetime of a snapshot or temporary file. Reads do not extend it. |
| `preview_rows` | `YAHOOQUERY_MCP_PREVIEW_ROWS` | 5 | Maximum whole rows in a file preview, subject to reply limits |
| `overflow` | `YAHOOQUERY_MCP_OVERFLOW` | `page`, or `artifact` for local results | `page`, `artifact` or `error` |
| `local_results` | `YAHOOQUERY_MCP_LOCAL_RESULTS` | `false` | Enable local JSON output |
| `result_dir` | `YAHOOQUERY_MCP_RESULT_DIR` | Unset | Absolute parent path. Conflicts with explicit `local_results=false`. |

Require inline bytes ≤ result bytes ≤ snapshot bytes. The serialized size excludes Python object overhead, concurrent work and protocol framing. A host may receive both text and structured content. Lower the inline byte limit for smaller context windows. The request budget excludes authentication and retries, including [one recovery request per eligible empty futures window](history.md#short-futures-windows). Configure [client timeouts, pacing and retries](configuration.md#environment-variables) separately.

## Choose the delivery policy

1. Explicit `delivery="artifact"` requests a file when a destination is enabled. An explicit publication failure returns a tool error.
2. Explicit `page_size` requests at most that many rows per reply. The byte limit can make a page smaller. Omit `delivery`.
3. Otherwise a result that fits returns inline. For an oversized result, `page` enables [continuations](mcp.md#get_result_page), `artifact` publishes the result, and `error` rejects it. Automatic publication failure falls back to pages with `meta.warning` when possible.

An explicit overflow setting takes precedence over the local default. Use `overflow="page"` with files enabled to save only on explicit requests. Strict `error` mode disables continuations and is incompatible with a publisher or local files. If even one row cannot fit, select fewer columns or request a file. A smaller reply does not reduce the cost of fetching a large dataset. Reduce the range or use a coarser interval to stay within query limits.

## Embed in Python

```python
import asyncio

from yahooquery.mcp.server import ServerSettings, create_server, serve

settings = ServerSettings(max_symbols=10, max_inline_bytes=32768, local_results=True)
asyncio.run(serve(create_server(settings=settings)))
```

`create_server()` uses deterministic defaults for MCP. Pass `settings=ServerSettings.from_env()` to read the launcher environment. Supply `tools` for an application registry, `client_factory` for an async client, and `on_tool_call` for [observations](mcp-observability/index.md). Give each connection its own server lifespan. Keep the same connection open while using a cursor.

## Publish to your own storage

Pass an async `publish_result` callback instead of enabling local files. The host controls the destination and access policy. This example assumes your application's `store.put_private` uploads bytes and returns a private HTTPS URL and a timezone-aware expiration.

```python
from yahooquery.mcp.server import ResultLink, ResultPayload, ServerSettings, create_server

async def publish(payload: ResultPayload) -> ResultLink:
    url, expiry = await store.put_private(payload.content, content_type=payload.media_type)
    return ResultLink(uri=url, expires_at=expiry)

server = create_server(
    settings=ServerSettings(overflow="artifact"),
    publish_result=publish,
)
```

`ResultPayload` includes `tool`, `rows`, `content` (UTF-8 JSON bytes) and `media_type`. The callback owns cleanup and access control. The server accepts HTTPS links without embedded credentials. Publishing is disabled until you configure a destination. Tools that can publish are marked as capable of writes.

## Measure an integration

From the repository, run `uv run --extra mcp python tools/benchmark_mcp.py`. The benchmark replays synthetic price bars through an in-process MCP client, checks that both delivery modes return identical values, and reports calls, compact and protocol bytes, traced peak memory and elapsed time. It excludes Yahoo latency and model inference. Compare results with the [observer](mcp-observability/index.md) in your host.
