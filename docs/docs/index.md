# yahooquery

Get market and financial data into your Python application. Query Yahoo Finance for quotes, price history, financial statements, company data, funds, derivatives, events and research, using a single client for one symbol or a portfolio.

[Python quickstart](quickstart.md){ .md-button .md-button--primary } [Connect an AI agent](guide/mcp.md){ .md-button .md-button--primary } [API reference](api.md){ .md-button }

## Start here

<div class="grid cards" markdown>

-   **Fetch your first data**

    ---

    Install yahooquery, retrieve prices for two symbols, and inspect the result.

    [Quickstart →](quickstart.md)

-   **Explore market data**

    ---

    Find instruments, look up current quotes and history, screen markets, and research securities.

    [Find instruments →](guide/discovery.md)

-   **Analyze investments**

    ---

    Compare financials, analyze portfolios, work with DataFrames, and inspect price quality.

    [Work with a portfolio →](guide/index.md)

-   **Build an application**

    ---

    Manage clients, concurrency, retries, request observations, and streaming prices.

    [Use asyncio →](guide/async.md)

-   **Connect an AI agent**

    ---

    Connect an MCP host, configure limits, and analyze large datasets with pages or local files.

    [Connect an MCP host →](guide/mcp.md)

-   **Look up a method**

    ---

    Find every supported Python method, argument, default, return shape, and data catalog.

    [API reference →](api.md)

</div>

## Install yahooquery

Python 3.11 or later. Run `uv add yahooquery` in your project, or:

```sh
python -m pip install yahooquery
```

## Compare two closing prices

```python
import yahooquery as yq

with yq.Client() as client:
    result = client.history(["AAPL", "MSFT"], period="5d", events=None)

for symbol, bars in result.data.items():
    if bars:
        print(symbol, bars[-1]["date"], bars[-1]["close"])
for symbol, error in result.errors.items():
    print(symbol, error)
```

The [quickstart](quickstart.md) explains the result and how to handle incomplete data. Convert to [Python records, pandas, or Polars](guide/frames.md) locally.

## Choose your next task

| Workflow | What you can do |
| --- | --- |
| [Discover instruments and fields](guide/discovery.md) | Resolve symbols and ISINs, explore the offline catalogs, inspect markets and currencies |
| [Research companies](guide/research.md) | Read news, analyst rankings, earnings estimates, reports and trade ideas |
| [Track events](guide/events.md) | Find earnings, splits, IPOs and economic releases |
| [Explore funds](guide/funds.md) | Retrieve holdings, allocation and fund metrics |
| [Explore derivatives](guide/derivatives.md) | Inspect futures chains and option contracts |
| [Screen investments](guide/screening.md) | Use predefined screens and custom filters |
| [Compare historical prices](guide/history.md) | Select intervals and dates, corporate actions, adjusted prices and diagnostics |
| [Explore financial metrics](guide/discovery.md#inspect-a-financial-metric) | Check a metric's unit, reporting periods and position in a statement |
| [Compare financial statements](guide/financials.md) | Select metrics and periods, check coverage, preserve reporting basis |
| [Configure and observe a client](guide/configuration.md) | Reuse sessions, pace requests, handle retries and [measure HTTP attempts](guide/observability.md) |
| [Stream price updates](guide/streaming.md) | Subscribe to available WebSocket price updates |
| [Improve an MCP server](guide/mcp-observability/index.md) | Collect optional intent and feedback and validate changes to your tools |

## Markdown for agents

Guide an agent to the [versioned Markdown index](https://dpguthrie.github.io/yahooquery/3.13/llms.txt), the [combined documentation](https://dpguthrie.github.io/yahooquery/3.13/llms-full.txt), or the [agent integration guide](guide/agents.md). Use **View Markdown** on a current page to open its text directly. Every published documentation page in the navigation has a Markdown counterpart.

## Existing users

Use the [migration guide](guide/migration.md) when upgrading from 2.x. The version selector preserves the older guides and reference pages. See [release notes](release_notes.md) for changes.
