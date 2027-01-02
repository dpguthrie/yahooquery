# yahooquery

A Python library for retrieving market and financial data from Yahoo Finance. Get quotes, historical prices, financial statements, options, funds, news and screeners through one consistent interface, whether you are analyzing a single symbol, tracking a portfolio, building an async application or connecting an AI agent.

[Documentation](https://dpguthrie.github.io/yahooquery/) · [Python quickstart](https://dpguthrie.github.io/yahooquery/3.13/quickstart/) · [Connect an AI agent](https://dpguthrie.github.io/yahooquery/3.13/guide/mcp/) · [API reference](https://dpguthrie.github.io/yahooquery/3.13/api/) · [PyPI](https://pypi.org/project/yahooquery/) · [Changelog](https://dpguthrie.github.io/yahooquery/3.13/release_notes/)

## Get started

Requires Python 3.11 or later. Install with [uv](https://docs.astral.sh/uv/) in an existing project:

```sh
uv add yahooquery
```

Or use pip:

```sh
python -m pip install yahooquery
```

Retrieve the last available daily close for Apple and Microsoft:

```python
import yahooquery as yq

with yq.Client() as client:
    history = client.history(["AAPL", "MSFT"], period="5d", events=None)

for symbol, bars in history.data.items():
    if bars:
        print(symbol, bars[-1]["date"], bars[-1]["close"])

for symbol, error in history.errors.items():
    print(symbol, error)
```

Request many symbols with the same client. Results retain successful data and per-symbol failures, and can be converted to Python records, pandas or Polars without another network request.

## Connect an AI agent

Use market data from a coding agent without writing Python. Add this server to your MCP configuration.

```json
{
  "mcpServers": {
    "yahooquery": {
      "command": "uvx",
      "args": ["--from", "yahooquery[mcp]==3.13.0", "yahooquery-mcp"]
    }
  }
}
```

See [Codex, Claude Code and OpenAI Agents SDK setup](https://dpguthrie.github.io/yahooquery/3.13/guide/mcp-agents/) and the [MCP tool reference](https://dpguthrie.github.io/yahooquery/3.13/guide/mcp/). [Select MCP toolsets](https://dpguthrie.github.io/yahooquery/3.13/guide/mcp-settings/#choose-tools) for earnings, news, filings, funds and options. Large replies support paging. Enable [temporary JSON files](https://dpguthrie.github.io/yahooquery/3.13/guide/mcp-settings/) for agents that can analyze files locally.

## Choose your workflow

| I want to… | Start here |
| --- | --- |
| Find the right ticker, exchange or financial metric | [Discover instruments and fields](https://dpguthrie.github.io/yahooquery/3.13/guide/discovery/) |
| Retrieve quotes, company profiles or fund holdings | [Get quotes and company data](https://dpguthrie.github.io/yahooquery/3.13/guide/quotes/) · [Explore funds](https://dpguthrie.github.io/yahooquery/3.13/guide/funds/) |
| Process large portfolios | [Incremental history](https://dpguthrie.github.io/yahooquery/3.13/guide/history/#process-large-portfolios) · [Performance measurements](https://dpguthrie.github.io/yahooquery/3.13/benchmarks/) |
| Analyze prices, dividends or corporate actions | [Retrieve historical prices](https://dpguthrie.github.io/yahooquery/3.13/guide/history/) |
| Compare revenue, earnings and valuations | [Compare financial statements](https://dpguthrie.github.io/yahooquery/3.13/guide/financials/) |
| Find investments that meet my criteria | [Build a screen](https://dpguthrie.github.io/yahooquery/3.13/guide/screening/) |
| Research news, analyst ratings and market events | [Research companies](https://dpguthrie.github.io/yahooquery/3.13/guide/research/) · [Track events](https://dpguthrie.github.io/yahooquery/3.13/guide/events/) |
| Explore futures and option contracts | [Explore derivatives](https://dpguthrie.github.io/yahooquery/3.13/guide/derivatives/) |
| Build a notebook, service or data pipeline | [Work with a portfolio](https://dpguthrie.github.io/yahooquery/3.13/guide/) · [Async applications](https://dpguthrie.github.io/yahooquery/3.13/guide/async/) · [Stream prices](https://dpguthrie.github.io/yahooquery/3.13/guide/streaming/) |
| Give an AI agent access to market data | [MCP server](https://dpguthrie.github.io/yahooquery/3.13/guide/mcp/) · [Improve MCP tools](https://dpguthrie.github.io/yahooquery/3.13/guide/mcp-observability/) |

## Optional extras

Install only the integrations you need.

| Extra | Purpose |
| --- | --- |
| `yahooquery[arrow]` | Convert scalar columns to Apache Arrow tables |
| `yahooquery[pandas]` | Convert results to pandas DataFrames |
| `yahooquery[polars]` | Convert results to Polars DataFrames |
| `yahooquery[calendars]` | Label intraday bars using trading calendars |
| `yahooquery[stream]` | Receive price updates over a WebSocket |
| `yahooquery[mcp]` | Run the read-only local MCP server |

For example, `uv add "yahooquery[polars]"` or `python -m pip install "yahooquery[polars]"`.

## Documentation for coding agents

Use the [current Markdown index](https://dpguthrie.github.io/yahooquery/llms.txt) to locate the documentation for your installed version. The [3.13 combined guide](https://dpguthrie.github.io/yahooquery/3.13/llms-full.txt) includes examples and the generated API reference. Individual pages are also available as Markdown. Read the [agent integration guide](https://dpguthrie.github.io/yahooquery/3.13/guide/agents/) before choosing an API or tool.

## Existing users

Upgrading from the previous `Ticker`, `Screener` or `Research` API? Read the [migration guide](https://dpguthrie.github.io/yahooquery/3.13/guide/migration/) or use the [archived 2.x documentation](https://dpguthrie.github.io/yahooquery/2.x/). Python 3.9 and 3.10 users can use version 3.1.0 and its [versioned guide](https://dpguthrie.github.io/yahooquery/3.1/).

Yahoo Finance's unofficial endpoints may change or restrict content; data availability varies by instrument. Subscriber methods require an authorized session. See [errors and retries](https://dpguthrie.github.io/yahooquery/3.13/errors/) and the [MIT license](LICENSE.txt).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the development environment, offline tests, live checks and documentation build.
