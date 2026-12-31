# Evaluate MCP tasks with Braintrust

Trace real coding-agent sessions to see how a host uses YahooQuery. For a
repeatable check of the server itself, [replay synthetic history](#run-locally)
without model calls or live market data. Both workflows use the
[Braintrust CLI](https://docs.braintrust.dev/reference/cli/quickstart).

## Trace a coding agent

[Connect your agent](mcp-agents.md) first. Verify the YahooQuery server is
available in that host. From a clean test directory, sign in to Braintrust and
check the destination organization.

```sh
bt login --oauth
bt status
bt trace doctor claude
bt trace doctor codex
```

Use the commands for the hosts you have installed. Create a dedicated test
project such as `yahooquery` if needed. Run one of these commands to trace a
single invocation. Replace `yahooquery` after `-p` with your project name.

```sh
bt trace run -p yahooquery --tag mcp-test claude -- -p "Use yahooquery to find the direct children of TotalAssets under layout N. Return their names."
bt trace run -p yahooquery --tag mcp-test codex -- exec "Use yahooquery to find the direct children of TotalAssets under layout N. Return their names."
```

This question uses the offline catalog. The expected children are
`TotalCurrentAssets` and `TotalNonCurrentAssets`. In the project's **Traces**
view, filter on `mcp-test`. Open the host session and inspect model calls, tool
calls and the final answer. A host that executes code may group several MCP
requests under a single execution step. Use [server observations](mcp-observability/index.md)
to count individual MCP calls.

Native agent tracing can capture prompts, tool arguments, results and workspace
context. Use synthetic tasks in an isolated directory with only the intended
servers enabled. Check your tracing settings, access policy and retention
before running it. Model calls and trace processing can incur costs.

## Test a conversation

Give the agent a role and a goal, then send each message separately in the
same session. For example, an analyst is checking whether the same financial
metric appears under different parents.

1. Ask which parent contains `CashAndCashEquivalents` under layout N.
2. Ask “How does that change for a bank?” without repeating the metric name.
3. Ask “Give me both parent names in the original order.”

Expect `CashCashEquivalentsAndShortTermInvestments` followed by `TotalAssets`.
Check that the agent kept the metric and changed the layout. A correct
follow-up may reuse an earlier result without another call. Group turns by
session ID when a host produces separate traces for a conversation.

## Capture intent and feedback

The standard launcher has no observation callback. Point your agent at
[an observed launcher](mcp-observability/index.md#1-opt-into-tool-observations)
and use a separate process per session. Put the following guidance in the
host's instructions so the user can ask an ordinary question.

```text
Include telemetry.intent with a brief purpose on each YahooQuery query.
Omit it for get_result_page. Do not include private data or internal reasoning.
Before replying, send one specific observation about tool usefulness, gaps
or workarounds through send_feedback. Keep telemetry out of the answer.
```

The last instruction assumes an application-owned feedback tool. The example
below adds one to a local launcher. It accepts a short note and returns a
receipt. The host trace records the call arguments. YahooQuery sends nothing
to a monitoring service, and this example stores no feedback on disk.

```python
import asyncio
import logging
from typing import Literal

from pydantic import BaseModel, Field

import yahooquery as yq
from yahooquery.mcp.models import Output
from yahooquery.mcp.server import ServerSettings, create_server, serve
from yahooquery.mcp.tools import Request, select_tools


class Receipt(BaseModel):
    accepted: bool


class Feedback(Request):
    """Describe one tool gap, workaround or useful behavior. Omit private data."""

    open_world = False
    output = Output[Receipt]
    category: Literal["helpful", "missing", "unclear", "workaround", "error"]
    feedback: str = Field(min_length=1, max_length=320)

    async def fetch(self, client):
        return yq.Result([{"accepted": True}])


async def observe(event):
    logging.info("%s %s %s", event.tool, event.outcome, event.returned_rows)


logging.basicConfig(level=logging.INFO)
tools = select_tools(ServerSettings(toolsets=("all",)), None)
tools["send_feedback"] = Feedback
asyncio.run(serve(create_server(tools=tools, on_tool_call=observe)))
```

Replace `("all",)` with `("default",)` or a smaller set for comparisons.
If you cannot add a tool, ask for feedback in a separate turn after saving
the answer and measure that turn separately.

Check the native trace for the feedback call. A host can also join its tool
events by session and turn, then attach approved fields to the original root
span. For example, a trace for a dividend question might contain this metadata.

```json
{
  "mcp_intents": [
    {"tool": "get_price_history", "intent": "Find cash dividends for a date range"}
  ],
  "agent_feedback": [
    {"category": "workaround", "feedback": "I had to filter daily prices for two payouts."}
  ]
}
```

Those keys are application-defined. The CLI and observer do not populate them
automatically. Use a host wrapper or MCP middleware to capture the feedback
arguments if the host only traces a general execution tool. The observation
callback deliberately excludes arguments. Collect free text only with consent
and review it for sensitive content. Confirm the note against the execution
before treating it as evidence.

## Use Patterns to prioritize changes

1. In the project that received the native traces, enable
   [Pattern discovery](https://docs.braintrust.dev/observe/patterns/configure).
   Review the time window, sampling, schedule and data policy. Discovery uses
   Braintrust credits. Keep the test project separate from production.
2. Let the schedule run or use [Run now](https://docs.braintrust.dev/observe/patterns/configure#review-discovery-runs)
   after the traces and annotations are visible. Continuous discovery may
   continue an existing thread. Check **Past runs** for completion. A submission
   confirmation only means the job was accepted.
3. Open a pattern's examples. Filter by catalog, host and session. Read the
   user request alongside the agent's intent, call arguments, rows, errors,
   feedback and final answer. A pattern can include older traces from a
   different configuration. Verify counts in the relevant cohort.
4. If using the Braintrust MCP server, find the project's active discovery
   automation with `list_automations`. Check its destination actions before
   starting a manual run. Find the matching thread in **Past runs**.
   After it finishes, use `search_patterns` and
   `sql_query` to compare examples with the underlying spans.
5. Turn a confirmed failure into a regression test. Rerun the same user
   request in a fresh session. Compare the answer and evidence before using
   cost or speed to select a configuration.

### What changed in YahooQuery

We traced Codex and Claude Code on watchlist imports, date bugs, statement
comparisons and follow-up questions. Both hosts received the same instructions
about intent and feedback. We kept experiment labels in metadata and used
public Yahoo responses cached by request. We compared shared tasks separately
from tasks that needed newly added tools.

| What we checked | Evidence | Change and follow-up |
| --- | --- | --- |
| Dividend import | An agent read 122 daily rows to find two payments. Its feedback asked for events alone. | Both hosts used `get_corporate_actions` on replay and each received two rows. The underlying Yahoo request still retrieves history. |
| Ranking by volume | Patterns grouped repeated local sorts and a provider row without volume. | Added equity sorting and explicit warnings. Check the skipped field, ranks and next offset. |
| Filing links | Patterns found agents treating a Yahoo listing as a direct filing link. | Expose the listing and matching document separately. Check the returned URL before citing it. |
| Missing reported numbers | A series existed even though reported values were null. | Warn about affected rows and keep restated figures separate. |

A smaller catalog reduced input tokens on some tasks. Estimated costs moved
in different directions across hosts. Measure cache reads, retries and
successful outcomes before choosing a default for your application.

## Run locally

This example runs a real MCP client and server in memory with synthetic prices.
It measures the effect of paging on a calculation. In a separate evaluation
project, install the Python dependencies.

```sh
uv init --bare --python 3.12
uv add 'yahooquery[mcp]' braintrust
```

Save the following as `history.eval.py`. The adjusted price rises from 100 to
110. The unadjusted price stays at 100. Reading just the first two rows would
give 1% instead of 10%.

```python
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import braintrust as bt
import mcp
import yahooquery as yq
from yahooquery.mcp.server import ServerSettings, create_server


async def compare(input):
    events = []

    async def observe(event):
        events.append(event)

    start = datetime(2026, 1, 5, tzinfo=UTC)
    rows = []
    for i, price in enumerate([100, 101, 110]):
        t = start + timedelta(days=i)
        rows.append({"date": t.date(), "timestamp": t, "adjclose": price, "close": 100})
    client = AsyncMock(spec=yq.AsyncClient)
    client.__aenter__.return_value = client
    client.history.return_value = yq.HistoryResult(
        yq.Result({"AAA": rows}, _key="symbol"), "1d"
    )
    server = create_server(
        settings=ServerSettings(max_inline_rows=input["limit"]),
        client_factory=lambda: client,
        on_tool_call=observe,
    )
    async with mcp.Client(server) as host:
        args = {"symbols": ["AAA"], "period": "5d", "fields": ["adjclose"]}
        result = await host.call_tool("get_price_history", args)
        prices = []
        while True:
            if result.is_error:
                raise ValueError("MCP request failed")
            page = result.structured_content
            if page["errors"] or page["meta"]["empty"]:
                raise ValueError("Incomplete result")
            prices.extend(row["adjclose"] for row in page["data"])
            cursor = page["meta"].get("next_cursor")
            if not cursor:
                break
            result = await host.call_tool("get_result_page", {"cursor": cursor})

    client.history.assert_awaited_once()
    metrics = {
        "mcp_calls": len(events),
        "mcp_bytes": sum(e.response_bytes for e in events),
        "tool_seconds": sum(e.elapsed for e in events),
    }
    bt.current_span().log(metrics=metrics)
    return {
        "rows": len(prices),
        "calls": len(events),
        "change_pct": round(100 * (prices[-1] / prices[0] - 1), 2),
    }


def Correct(output, expected):
    return float(output == expected)


bt.Eval(
    "yahooquery",
    data=[
        {
            "input": {"limit": n},
            "expected": {"rows": 3, "change_pct": 10, "calls": calls},
        }
        for n, calls in [(2, 2), (3, 1)]
    ],
    task=compare,
    scores=[Correct],
)
```

Run the [evaluation](https://docs.braintrust.dev/reference/cli/eval) without
uploading results.

```sh
uv run bt eval history.eval.py --no-send-logs
```

Expect a `Correct` score of 100%. Both cases use one upstream history fetch.
With a two-row limit, the second MCP call retrieves the last row from the
server snapshot. With a three-row limit the first reply is complete.

## Compare experiments

To save the synthetic cases and metrics, sign in and select the intended
organization. Change the project name in `bt.Eval` if needed.

```sh
bt login --oauth
bt status
uv run bt eval history.eval.py
```

Open the experiment link printed by the CLI. Compare rows by `input.limit`.
Inspect `mcp_calls`, `mcp_bytes` and `tool_seconds` on each task span. These
measure observed calls, JSON payload bytes and server processing time.
The host may add framing, duplicate structured data as text or process rows
in code before passing them to a model. Measure model tokens at the host.

To test projection, remove `"fields": ["adjclose"]` from the request and run
the same evaluation again. Compare payload bytes for the same row limit.
For a byte-limit experiment, set `max_inline_bytes`, use a larger fixture and
score answer correctness separately from the number of calls.

## Compare coding agents

Use a fresh session for every host, task and configuration. Give each session
the same prompt and data. Keep the expected answer outside the prompt. Restrict
the host to the evaluation server and disable alternative data sources.

1. Start with the default tools. Repeat with [only the core tools](mcp-settings.md#choose-tools).
   Choose tasks supported by both catalogs. Score unsupported tasks separately.
2. Keep the catalog fixed and reduce the inline byte limit until history spans
   several pages. Test a missing symbol as well as a complete response.
3. Record the host, model, effort, cache usage and elapsed time for each run.
   Record whether the host processes results in code. Alternate run order and
   repeat each case to separate configuration effects from run-to-run variation.
4. Score the first tool, final answer and handling of missing data independently.
   A partial response can still produce the right answer. Count all attempts,
   including failures, when dividing total spend by the number of correct answers.
   If the host omits cost, report token counts and cache reads separately.

For custom applications, correlate [server observations](mcp-observability/index.md)
with the host session using a run ID. Allowlist the fields you export. Omit raw
messages, tool payloads, credentials, paths, cursors and free-text intent.
YahooQuery sends no observations by default.
