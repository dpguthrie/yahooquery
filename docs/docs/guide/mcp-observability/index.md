# Improve your MCP server with intent and feedback

A successful tool call does not necessarily mean an agent solved the user's task.
An agent may encounter incomplete data, choose the wrong tool, or work around an
unsupported operation. Observing the tool call and understanding why the agent
made it can help you decide what to improve.

YahooQuery supports opt-in observations through a Python launcher you own. No
observations are exported by default, and the package does not require a
monitoring service.

## How we evaluated YahooQuery

We compared actual Codex and Claude Code sessions with different toolsets.
We put intent and feedback instructions in the host configuration, gave
the agents a small project with a watchlist or Python script, and asked
ordinary questions. We carried the same session into follow-ups such as
asking for the last quarterly filing before an annual report.

We checked whether feedback matched the tool calls. One agent described
reading a half year of price history just to extract two dividends. We
added [event-only results](../mcp.md#get_corporate_actions) and repeated the
request. Two rows answered it. A separate ranking test exposed a missing
volume on an otherwise successful screen. The server now explains skipped
rows without changing the provider's offsets.

See the [Braintrust walkthrough](../mcp-braintrust.md#use-patterns-to-prioritize-changes)
for tracing, a feedback tool, automated discovery and checks against
individual sessions. Use the steps below with any host or telemetry system.

## 1. Opt into tool observations

Install the MCP extra as described in [Connect an MCP host](../mcp.md). Create a
launcher in your application:

```python
# observed_mcp.py
import asyncio
import logging

from yahooquery.mcp.server import ToolObservation, create_server, serve

logger = logging.getLogger(__name__)


async def observe(event: ToolObservation) -> None:
    logger.info("%s %s %.3fs", event.tool, event.outcome, event.elapsed)


logging.basicConfig(level=logging.INFO)
asyncio.run(serve(create_server(on_tool_call=observe)))
```

Point your MCP host at the launcher (for example, `/path/to/python
/path/to/observed_mcp.py`) instead of the ordinary command. Python logging sends
messages to stderr by default; keep diagnostic output off stdout, which carries
the MCP protocol. Configure a logging handler or your own monitoring callback to
store observations where you choose.

| Observation field | What it tells you |
| --- | --- |
| `tool` | Which tool ran |
| `elapsed` | Elapsed seconds for the completed call, excluding the observer |
| `outcome` | `success`, `partial` (incomplete data or financial coverage), `empty`, or `error` |
| `intent` | The optional purpose supplied by the agent |
| `delivery` | `inline`, `page`, `artifact` or `None` when unavailable |
| `returned_rows` | Row count in this response, including previews |
| `total_rows` | Known result count or provider page size. Can be `None`. |
| `response_bytes` | UTF-8 length of the text block, excluding duplicate structured content and protocol framing |
| `error_category` | `validation`, `limit`, `upstream`, `internal` or `None` |

Continuation reads have tool name `get_result_page`. Count them separately from the original request. They never contact Yahoo and accept only a cursor. Observations exclude cursors, paths and links.

The callback receives no raw arguments, result rows, credentials or transport
exception details. For request-level diagnostics such as retries and rate limits,
pass a `client_factory` returning a `yq.AsyncClient` with
[HTTP event hooks](../observability.md).

Callbacks are awaited after completed, recognized tool calls. Keep them fast;
handle export timeouts in your application. Callback exceptions produce a warning
without changing the tool result. Unknown tools, malformed telemetry and cancelled
calls do not produce an observation.

## 2. Capture why the agent made a call

With a callback configured, the server's query tool schemas advertise an optional
`telemetry.intent` argument. A host can instruct its agent to supply a short,
non-sensitive description of its purpose, where approved:

```json
{
  "symbols": ["AAPL", "MSFT"],
  "period": "5d",
  "telemetry": {
    "intent": "Compare adjusted closing prices over the last five trading days"
  }
}
```

This is a call to `get_price_history`. The intent is validated (1–500 characters)
and removed before the tool runs; it is never forwarded to Yahoo Finance. Calls
without intent still work. Without a configured callback, the telemetry argument
is neither advertised nor accepted.

To capture approved intent, make a deliberate choice in your callback. For
example, in a synthetic or consented setting:

```python
import json
import logging

from yahooquery.mcp.server import ToolObservation

logger = logging.getLogger(__name__)


async def observe(event: ToolObservation) -> None:
    logger.info(json.dumps({
        "tool": event.tool,
        "outcome": event.outcome,
        "elapsed": event.elapsed,
        "intent": event.intent,
    }))
```

Replace the callback in the launcher with this one only when you have approved
intent capture. Treat intent as untrusted, user-derived text. Do not include
secrets, private account information or full conversations. Redact or omit
sensitive fields before storage, and define access and retention in your
application.

## 3. Capture feedback from the agent

Tool observations tell you how the operation behaved, not whether the user's
overall goal was achieved. The application running the agent can record
task-level outcomes and feedback, including gaps that the agent worked around.

For example, ask agents in an approved evaluation session to report a short
structured note when a requested capability is missing, a result is confusing,
or a workaround was necessary:

```json
{
  "task_id": "eval-returns-001",
  "tool": "get_price_history",
  "category": "incomplete_comparison",
  "feedback": "The agent used only the first page of a six-month comparison.",
  "task_outcome": "missed_continuation"
}
```

This is an illustrative **application-owned** record, not an argument to a
YahooQuery tool or a built-in feedback endpoint. Your agent host can save it in
its own evaluation log or pass it to its existing feedback system, subject to
your data policy. Only retain user-derived feedback with appropriate consent.
There is no automatic submission to YahooQuery or its maintainers.

Include a task identifier in your host's records to associate the feedback with
that task's tool calls. If you use a tracing system, correlate the host's
task-level trace and server calls there; the observation callback alone does not
provide cross-process trace correlation. Agent-reported feedback is a hypothesis,
not proof that the tool is wrong.

## 4. Turn repeated problems into better tools

Suppose an agent is asked to compare six-month adjusted returns for two stocks.
Ask for `period="6mo"` and `fields=["adjclose"]`. If the agent repeatedly
fetches every price field or stops on the first page, inspect how it uses the
schema and [delivery metadata](../mcp.md#paging).

Use the observations and feedback to decide whether this is a recurring problem:

| Signal | What to investigate |
| --- | --- |
| Many invalid requests for longer periods | Are agents asking for a genuine missing capability or misreading the schema? |
| Many partial or empty results | Is the agent choosing the right symbols, venue and data fields? |
| Repeated calls for the same intent | Is a bounded summary or clearer tool description more useful? |
| High latency and retries | Is the delay in the tool, the provider, or an unnecessary sequence of calls? |
| Successful calls but poor answers | Does the agent misinterpret dates, adjusted prices, currencies or missing values? |

For the longer-horizon example, you could add a custom summary tool that uses
YahooQuery's existing [historical price API](../history.md) to return just the
adjusted start/end prices and percentage change, instead of returning hundreds
of individual bars. Use the [extension interface](../mcp.md#extend-the-server-in-your-application)
to register this tool in your own launcher without forking the package. It should
check the date window, currency and missing data before computing returns. This
example is a possible extension, not a bundled tool.

## 5. Verify that the change helps

[Trace Claude Code or Codex with Braintrust](../mcp-braintrust.md) or replay a
synthetic history task to check paging, payload size and answer correctness.

Capture a small baseline of representative tasks and replay the same tasks after
changing a tool or its description. Use deterministic fixtures where possible,
rather than relying on changing market data.

| Test case | Expected behavior |
| --- | --- |
| Known adjusted start/end prices of 100 and 110 | Report a 10% adjusted price change |
| Missing start or end price | Explain that the comparison cannot be computed |
| Zero starting price | Do not divide by zero |
| Different listing currencies or date windows | Explain the mismatch before comparing |
| Previously supported five-day quote/history task | Preserve the existing correct answer |

Compare task completion and answer correctness first; then look at partial/error
rates, calls per task and p95 tool latency. Track honest abstentions separately
from incorrect answers. An HTTP 200, or a successful MCP response, is not by
itself a correct financial answer.

The goal is to improve the agent's ability to solve real tasks, not simply to
reduce tool errors.
