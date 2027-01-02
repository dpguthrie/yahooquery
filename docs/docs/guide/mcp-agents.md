# Connect your agent to yahooquery

By default each host gets the same eleven tools. Enable
[optional toolsets](mcp-settings.md#choose-tools) for research, markets,
discovery, ownership, funds or derivatives. Restart your host after changes. These examples use the local stdio server and
[uv](https://docs.astral.sh/uv/) to launch the released MCP package. Python 3.11
or later is required. For an existing Python environment or a custom server
launcher, see [MCP setup](mcp.md).

For agents that can read the server’s filesystem, enable [temporary results](mcp-settings.md#use-local-files) in the server environment. Keep paging for isolated or remote hosts. If you restrict tools by name, include `get_result_page` to read larger responses.

## Codex

Add the server to your Codex configuration from the terminal:

```sh
codex mcp add yahooquery -- uvx --from 'yahooquery[mcp]==3.12.1' yahooquery-mcp
codex mcp list
```

Restart your Codex session and ask:

Use the yahooquery MCP server to find the canonical financial metric name for total revenue.

This uses the offline financial metrics tool, so it is a simple connection
check without requesting market data. Then try comparing the last five daily
closing prices for AAPL and MSFT.

If Codex cannot find `uvx`, use its absolute path when adding the server.
See the [Codex MCP configuration guide](https://developers.openai.com/codex/mcp)
for configuration and troubleshooting.

## Claude Code

From your project directory:

```sh
claude mcp add --transport stdio yahooquery -- uvx --from 'yahooquery[mcp]==3.12.1' yahooquery-mcp
claude mcp list
```

Claude Code uses project-local configuration by default. Use `--scope user`
before the server name if you want it available across projects. Open Claude
Code and run `/mcp` to inspect the connection. Approve the local server if
prompted, then ask the same financial metric or price-history question.

See the [Claude Code MCP guide](https://code.claude.com/docs/en/mcp) for
configuration scopes and approvals.

## Build your own agent with the OpenAI Agents SDK

A Python application can launch yahooquery's MCP server as a subprocess and
pass the connected server to an agent. This keeps the server's optional
dependencies separate from the agent environment.

Install the SDK in your agent project (the local MCP connection example was tested with version 0.30.0):

```sh
uv add openai-agents
```

Set `OPENAI_API_KEY` securely in your application environment and choose a
supported model by setting `OPENAI_MODEL`. The yahooquery MCP server does not
need those credentials. Save the following as `research_agent.py`:

```python
import asyncio
import os

from agents import Agent, Runner
from agents.mcp import MCPServerStdio


async def main():
    async with MCPServerStdio(
        name="yahooquery",
        params={
            "command": "uvx",
            "args": ["--from", "yahooquery[mcp]==3.12.1", "yahooquery-mcp"],
        },
        cache_tools_list=True,
        use_structured_content=True,
        client_session_timeout_seconds=30,
    ) as server:
        agent = Agent(
            name="Market research assistant",
            model=os.environ["OPENAI_MODEL"],
            instructions=(
                "Use yahooquery tools for market data. Verify symbols, dates, "
                "currency and missing data. Distinguish close from adjusted close. "
                "Follow next_cursor with get_result_page to read all pages. "
                "Never calculate totals from file previews. "
                "Explain unsupported requests instead of inventing answers."
            ),
            mcp_servers=[server],
        )
        result = await Runner.run(
            agent, "Compare AAPL and MSFT daily adjusted closes over the past five trading days."
        )
        print(result.final_output)


if __name__ == "__main__":
    asyncio.run(main())
```

Run:

```sh
uv run python research_agent.py
```

The SDK starts the server, reads its tool descriptions and invokes selected tools
as the agent handles the task. The model receives tool results as part of the
agent's context. Configure your host's own data handling and tracing according
to your application's policy. No trading or account-management tool is provided.

You can also point `MCPServerStdio` at your own
[custom launcher](mcp.md#extend-the-server-in-your-application). For other MCP
clients, use the equivalent stdio command and argument configuration.
See the [Agents SDK MCP documentation](https://openai.github.io/openai-agents-python/mcp/)
for the host SDK interface.

## Verify tool behavior

After connecting, verify the tool list and one local metric lookup. Then make
a small quote or history request. Inspect tool errors, currency and timestamps,
and distinguish partial data from a complete answer. Use the
[tool reference](mcp.md#choose-a-tool) for valid parameters.

To measure how agents use your server or capture approved intent and feedback,
see [Improve your MCP server](mcp-observability/index.md). For capabilities not
covered by the default tool set, use the [Python API](../api.md) or extend the
server in your application.
