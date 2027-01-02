"""Build navigable HTML and standalone Markdown from the same API inventory."""

import ast
import csv
import inspect
from io import StringIO
from pathlib import Path
from typing import get_args, get_type_hints

import yaml
from mkdocs.structure.files import File
from packaging.version import Version

from yahooquery import AsyncClient, Client, HistoryResult, Result, __version__
from yahooquery.constants import COUNTRIES, INTERVALS, MODULES_DICT, PERIODS, SCREENERS
from yahooquery.discovery import Market, ScreenType
from yahooquery.fields import FINANCIAL_FIELDS, METRICS, TEMPLATES
from yahooquery.financials import Frequency, Statement, frequencies
from yahooquery.history import HistoryEvent
from yahooquery.result import Layout
from yahooquery.screening import screen_fields

VERSION = Version(__version__).base_version
REFERENCE = yaml.safe_load(Path(__file__).with_name("reference.yml").read_text())
GROUPS = REFERENCE["groups"]


def choices(values):
    return ", ".join(f"`{v}`" for v in values)


OPTIONS = {
    "country": choices(sorted(COUNTRIES)),
    "period": choices(PERIODS),
    "interval": choices(INTERVALS),
    "events": choices(get_args(HistoryEvent)),
    "asset_type": choices(get_args(get_type_hints(Client.lookup)["asset_type"])),
    "screen.asset_type": choices(get_args(ScreenType)),
    "market_status.market": choices(sorted(c["region"] for c in COUNTRIES.values())),
    "market_summary.market": choices(get_args(Market)),
    "field": choices(get_args(get_type_hints(HistoryResult.prices)["field"])),
    "kind": choices(get_args(get_type_hints(Client.calendar)["kind"])),
    "statement": choices(get_args(Statement)),
    "frequency": choices(get_args(Frequency)),
    "layout": choices(get_args(Layout)),
    "metrics": "[Metric names by statement](metrics.md)",
    "modules": "`*` or [module names](../api.md#summary-modules)",
    "screens": "[Known screen names](screens.md)",
    "calendar": "Use `pandas_market_calendars.get_calendar_names()`.",
    "trade_calendar": "For example, `CME_TradeDate`.",
    "section": "For example, `assetProfile.companyOfficers`.",
    "report_type": "For example, `Analyst Report`.",
    "sector": "For example, `Technology`.",
    "term": "Examples include `Long term`, `Mid term` and `Short term`.",
    "investment_rating": "Examples include `Bullish`, `Bearish` and `Neutral`.",
    "trend": "Yahoo may omit this field. Verify any filtering you rely on.",
}

EXAMPLES = {
    "shares_outstanding": '"AAPL", start="2025-01-01"',
    "screen": 'yq.Equity.region == "us", yq.Equity.market_cap > 1e10, limit=5',
    "market_status": 'market="GB"',
    "market_summary": 'market="EUROPE"',
    "resolve_isin": '"US0378331005"',
    "futures_chain": '"CL=F"',
    "iter_history": '["AAPL", "MSFT"], batch_size=1, period="1mo"',
    "history": '["AAPL", "MSFT"], period="1mo", events=["dividends"]',
    "dividends": '"AAPL", start="2025-01-01"',
    "summary": '"AAPL", modules=["price", "assetProfile"]',
    "financial_templates": '["AAPL", "JPM", "MET"]',
    "financials": '"AAPL", metrics=["TotalRevenue", "TotalAssets"]',
    "calendar": '"earnings", start="2025-01-01", end="2025-02-01"',
    "screeners": '["day_gainers", "most_actives"], limit=5',
    "sectors": '"technology"',
    "industries": '"semiconductors"',
    "analyst_ratings": '"AAPL", limit=5',
    "lookup": '"Apple", asset_type="equity", limit=5',
    "search": '"Apple", quotes_count=3, news_count=0',
    "reports": 'report_type="Analyst Report", limit=5',
    "trade_ideas": 'term="Long term", limit=5',
    "report": 'listing["id"]',
    "trade_idea": 'listing["id"]',
    "fund_ownership": '"AAPL"',
    "fund_bond_holdings": '"BND"',
    "fund_bond_ratings": '"BND"',
    "diagnostics": "scale_threshold=10",
    "with_trade_dates": '"NASDAQ"',
}


def display_type(annotation):
    kind = annotation.removesuffix(" | None")
    if kind in {"Names", "Events"}:
        kind = "str or iterable[str]"
    elif kind == "requests.Session":
        kind = "Session or AsyncSession"
    elif kind == "EventHooks":
        kind = "yq.EventHooks or yq.AsyncEventHooks"
    elif kind.startswith("Literal[") or kind in {
        "LookupType",
        "ScreenType",
        "SortField",
        "Basis",
        "Market",
        "Period",
        "Interval",
        "Frequency",
        "Statement",
        "Layout",
    }:
        kind = "str"
    if "None" in annotation or annotation == "Events":
        kind += " or None"
    return kind.replace(" | ", " or ")


def _default(param):
    if param.kind == inspect.Parameter.VAR_POSITIONAL:
        return "Optional"
    if param.default is inspect.Parameter.empty:
        return "Required"
    return f"`{param.default!r}`"


def argument_table(method, signature):
    if not signature.parameters:
        return "No arguments."
    descriptions = REFERENCE["arguments"]
    rows = [
        "| Argument | Type | Required or default | Meaning and accepted values |",
        "| --- | --- | --- | --- |",
    ]
    for name, param in signature.parameters.items():
        info = descriptions.get(f"{method}.{name}") or descriptions[name]
        annotation = str(param.annotation)
        kind = annotation.removesuffix(" | None")
        options = OPTIONS.get(f"{method}.{name}", OPTIONS.get(name, ""))
        if kind == "bool":
            options = "`True` or `False`."
        elif kind == "Date":
            options = "ISO string, date, datetime or integer Unix seconds. "
            if method in {"history", "iter_history", "dividends"}:
                options += (
                    "Date-only bounds filter daily and longer bars by exchange date. "
                    "Intraday dates and naive datetimes use UTC."
                )
            else:
                options += "Naive values use UTC."
            if method in {"calendar", "reports", "trade_ideas"}:
                info = (
                    "Inclusive first day." if name == "start" else "Exclusive last day."
                )
                options += " Filters use whole UTC dates."
        elif kind == "Names" and name != "symbols":
            if name in {"report_type", "sector", "investment_rating", "term", "trend"}:
                options += " Pass a single label or an iterable of labels."
            else:
                options += " Use a comma- or space-separated string or an iterable."
        elif name.endswith("_count"):
            options = "Non-negative integer."
        default = _default(param)
        variable = getattr(param.default, "variable", None)
        if variable:
            default += f" (env `{variable}`)"
        details = f"{info} {options}".strip()
        rows.append(
            f"| `{name}` | `{display_type(annotation)}` | {default} | {details} |"
        )
    return "\n".join(rows)


def method_page(owner, name, description, data, subscriber):
    method = getattr(owner, name)
    sig = inspect.signature(method)
    sig = sig.replace(parameters=list(sig.parameters.values())[1:])
    if str(sig.return_annotation).partition("[")[0] in {
        "Result",
        "HistoryResult",
        "FinancialResult",
    }:
        sig = sig.replace(return_annotation=f"yq.{sig.return_annotation}")
    yield f"# yq.{owner.__name__}.{name}"
    yield description
    if subscriber:
        yield (
            "**Subscriber access.** Supply an authorized session. "
            "The response shape has not been verified with an entitled account."
        )
    if name == "iter_history":
        yield "Use `async for` with `yq.AsyncClient.iter_history`."
    elif owner is Client:
        yield f"Await `yq.AsyncClient.{name}` with the same arguments."
    yield f"```text\n{name}{sig}\n```"
    yield "## Arguments"
    yield argument_table(name, sig)
    yield "## Example"
    yield from method_example(owner, name, sig)
    yield "## Return value"
    yield data.strip()
    if name in {"trade_ideas", "reports"}:
        yield (
            "Yahoo controls filter labels. A string is a single label, including "
            "spaces. Choices in one filter use OR. Different filters use AND."
        )
    if owner is Client and name != "close":
        if name != "calendar" and {"symbols", "screens", "keys", "isins"}.intersection(
            sig.parameters
        ):
            yield (
                "Inspect `result.data` for successes and `result.errors` for failures. "
                "Conversion raises on partial results unless you pass "
                "`allow_partial=True`. "
                "See [error handling](../errors.md)."
            )
        else:
            yield (
                "Read `result.data` for the whole response. "
                "Request failures raise [`yq.YahooError`](../errors.md)."
            )


def method_example(owner, name, sig):
    args = EXAMPLES.get(name, "")
    if not args and "symbols" in sig.parameters:
        args = '"VTI"' if name.startswith("fund_") else '"AAPL"'
    call = f"{name}({args})"
    example = ast.parse(call, mode="eval").body
    sig.bind(*example.args, **{kw.arg: kw.value for kw in example.keywords})
    if name == "iter_history":
        yield (
            "```python\nimport yahooquery as yq\n\n"
            f"with yq.Client() as client:\n    for result in client.{call}:\n"
            "        print(result.coverage)\n\n"
            "async def run_async(client: yq.AsyncClient):\n"
            f"    async for result in client.{call}:\n"
            "        print(result.coverage)\n```"
        )
    elif owner is Client:
        if name in {"report", "trade_idea"}:
            source = "reports" if name == "report" else "trade_ideas"
            yield f"Use a row from `{source}()` as `listing`."
        yield "Pass an open [client](../guide/configuration.md) to either function."
        extra = ", listing" if name in {"report", "trade_idea"} else ""
        yield (
            "```python\nimport yahooquery as yq\n\n"
            f"def run(client: yq.Client{extra}):\n    return client.{call}\n\n"
            f"async def run_async(client: yq.AsyncClient{extra}):\n"
            f"    return await client.{call}\n```"
        )
    else:
        fetch = 'client.history("AAPL", period="5d", interval="15m")'
        yield "Conversion runs locally. With `yq.AsyncClient`, await the fetch first."
        yield (
            "```python\nimport yahooquery as yq\n\nwith yq.Client() as client:\n"
            f"    bars = {fetch}\n\noutput = bars.{call}\n```"
        )


def public_methods(cls):
    return {
        name
        for name, value in vars(cls).items()
        if not name.startswith("_") and inspect.isfunction(value)
    }


def on_config(config):
    if not config.extra.get("archive"):
        version = Version(VERSION)
        config.site_url += f"{version.major}.{version.minor}/"


def statement_group(row):
    labels: dict[str, list[str]] = {}
    for layout in TEMPLATES:
        parent = row[layout]
        if not parent:
            continue
        label = f"`{parent}`" if parent in METRICS else parent
        labels.setdefault(label, []).append(layout)
    return (
        " • ".join(
            f"{parent} ({', '.join(layouts)})" for parent, layouts in labels.items()
        )
        or "Outside statements"
    )


def on_files(files, config):
    if config.extra.get("archive"):
        return
    owners = {
        name: cls
        for cls in (Client, Result, HistoryResult)
        for name in public_methods(cls)
    }
    documented = [name for methods in GROUPS.values() for name in methods]
    if set(documented) != set(owners) or len(documented) != len(owners):
        raise ValueError(
            f"Check duplicate or missing API entries: {set(owners) ^ set(documented)}"
        )
    if public_methods(Client) != public_methods(AsyncClient):
        raise ValueError("AsyncClient methods differ from Client")
    if (
        inspect.signature(Client).parameters.keys()
        != inspect.signature(AsyncClient).parameters.keys()
    ):
        raise ValueError("AsyncClient configuration differs from Client")

    def add(uri, content):
        files.append(File.generated(config, uri, content=content + "\n"))

    index = [
        f"# yahooquery {VERSION} API reference",
        "Start with `import yahooquery as yq`. "
        "Use [`yq.Client` or `yq.AsyncClient`](guide/configuration.md). "
        "Both accept the same arguments. "
        "Await async calls except `iter_history`, which uses `async for`. "
        "Methods on `yq.Result` are synchronous.",
        "## Clients",
        *(
            f"`yq.{cls.__name__}{inspect.signature(cls)}`"
            for cls in (Client, AsyncClient)
        ),
        "For curl_cffi, pass `Session` to `yq.Client` "
        "or `AsyncSession` to `yq.AsyncClient`.",
        "Explicit values override `YAHOOQUERY_*` settings, which override defaults. "
        "Use `trust_env=False` to skip environment settings. "
        "Configure headers and proxies directly on any session you supply. "
        "See [configuration precedence](guide/configuration.md#environment-variables).",
        argument_table("Client", inspect.signature(Client)),
        "See [request reuse](guide/configuration.md#reuse-requests) for "
        "`yq.MemoryCache(ttl, max_entries=128)` and the supported methods.",
        "## Streaming",
        "Use [`yq.stream_quotes(symbols, *, retries=2)`](guide/streaming.md) "
        "as an async context manager with the optional `stream` extra.",
        "## Inputs",
        "Arguments after `*` are keyword-only. "
        "`Names` accepts a string or an iterable of strings. "
        "`Date` accepts ISO strings, dates, datetimes or Unix seconds. "
        "Pass a list for multi-word research filters. "
        "Filter labels within one field use OR. "
        "Different fields use AND.",
        "## Results",
        "Symbol requests return `yq.Result` with `data` and `errors` keyed by symbol. "
        "Use [result.coverage](errors.md#check-coverage) for an immutable "
        "`yq.Coverage` snapshot with `requested`, `with_data`, `empty` and `failed` "
        "tuples. Unkeyed results return `None`. "
        "Saved screens use the requested screen key. Custom screens, calendars, "
        "search and market listings return "
        "one payload in `data`. See [errors and retries](errors.md). "
        "`yq.HistoryResult` adds `interval`, per-window `metadata`, "
        "[prices](api/prices.md), [actions](api/actions.md) and "
        "[with_trade_dates](api/with_trade_dates.md). "
        "All results support [local conversion](guide/frames.md).",
        "## Local catalogs",
        "Use `yq.financial_metrics()`, `yq.metric_info()`, `yq.metric_parents()`, "
        "`yq.metric_children()`, `yq.summary_modules()`, `yq.quote_fields()`, "
        "`yq.predefined_screeners()`, `yq.screener_fields()`, "
        "`yq.screener_schema()`, `yq.screen_fields()` and `yq.screen_values()` "
        "without a client. "
        "See [typed fields](api/screen-fields.md). "
        "See [catalog reference](guide/discovery.md#explore-names-offline).",
        "## Summary modules",
        choices(sorted(MODULES_DICT)),
        "See the [financial metric catalog](api/metrics.md) "
        "and [predefined screens](api/screens.md).",
    ]
    navigation = [{"API overview": "api.md"}]
    for group, methods in GROUPS.items():
        links, pages = [], []
        for name, (description, data) in methods.items():
            uri = f"api/{name}.md"
            sections = method_page(
                owners[name], name, description, data, group == "Subscriber methods"
            )
            add(uri, "\n\n".join(sections))
            links.append(f"- [`{name}`]({uri}) — {description}")
            pages.append({name: uri})
        navigation.append({group: pages})
        index.extend([f"## {group}", "\n".join(links)])
    add("api.md", "\n\n".join(index))
    # Preserve the existing seven-column download for CSV consumers.
    output = StringIO()
    columns = ("statement", "metric", "yahoo_id", *TEMPLATES)
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows([row[key] for key in columns] for row in METRICS.values())
    files.append(
        File.generated(config, "api/statement-groups.csv", content=output.getvalue())
    )
    metrics = [
        "# Financial metric names",
        f"The catalog contains {len(METRICS):,} metric names and Yahoo IDs. "
        "[Download the catalog with statement groups (CSV)](statement-groups.csv).",
        "Pass a metric name to `metrics` without a period prefix. "
        "Yahoo IDs identify the underlying series. Availability varies by instrument. "
        "See [financial statements](../guide/financials.md) or "
        "[match metrics to company filings](../guide/filings.md).",
        "Inspect a row offline with `yq.metric_info('StaffCosts')`. "
        "[Search by template or navigate the groups]"
        "(../guide/discovery.md#inspect-a-financial-metric). "
        "Unit describes the type of amount. Check currency and scale separately.",
        "**Shown under** gives the immediate parent in Yahoo's statement layout. "
        "The letters in parentheses identify which layouts use that parent.",
        "**Layout key**  \n"
        "`N` = Normal (general corporate), `B` = Bank, "
        "`I` = Insurance company, `V` = Investment company.",
        "Top level means no parent. Section means a heading without its own metric. "
        "Valuation measures sit outside the statements. "
        "A group can include overlapping or alternative rows. "
        "[Find your layout](../guide/filings.md#find-a-metrics-group).",
    ]
    for statement, fields in FINANCIAL_FIELDS.items():
        metrics.extend(
            [
                f"## {statement}",
                f"{len(fields)} metrics. "
                "Allowed frequencies include "
                + choices(frequencies(next(iter(fields))))
                + ".",
                "| Metric | Yahoo ID | Unit | Shown under |\n"
                "| --- | --- | --- | --- |\n"
                + "\n".join(
                    f"| `{key}` | `{value}` | {METRICS[key]['unit']} | "
                    f"{statement_group(METRICS[key])} |"
                    for key, value in sorted(fields.items())
                ),
            ]
        )
    add("api/metrics.md", "\n\n".join(metrics))
    add(
        "api/screens.md",
        "# Predefined screens\n\nUse a name with [screeners](screeners.md). "
        "Yahoo can change access and availability.\n\n| Name | Title |\n| --- | --- |\n"
        + "\n".join(
            f"| `{name}` | {screen['title']} |"
            for name, screen in sorted(SCREENERS.items())
        ),
    )
    catalog = [
        "# Custom screen fields",
        "Use a public field in [screen()](screen.md) by attribute or in MCP "
        "filters by name. Percent values use 15 for 15%. TTM means trailing "
        "12 months. A blank period means the catalog does not assign one. "
        "Listing units may differ across exchanges. See [discovery and "
        "verification](../guide/screening.md). Only public fields can be selected. "
        "An empty operator list means projection only for public fields.",
    ]
    for asset, namespace in (
        ("equity", "Equity"),
        ("etf", "ETF"),
        ("mutualfund", "MutualFund"),
    ):
        catalog.append(f"## yq.{namespace} (`{asset}`)")
        rows = [
            "| Field | Category | Type | Unit | Period | Operators "
            "| Sort | Access | Example value |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for item in sorted(
            screen_fields(asset, include_unavailable=True), key=lambda x: x["field"]
        ):
            example = item["example"]
            value = f"`{example['value']!r}`" if example else ""
            rows.append(
                f"| `{item['field']}` | {item['category']} | {item['kind']} | "
                f"{item['unit']} | {item['period'] or ''} | "
                f"{choices(item['operators'])} | "
                f"{'yes' if item['sortable'] else 'no'} | "
                f"{item['availability']} | {value} |"
            )
        catalog.append("\n".join(rows))
    add("api/screen-fields.md", "\n\n".join(catalog))
    navigation.extend(
        [
            {"Financial metrics": "api/metrics.md"},
            {"Custom screen fields": "api/screen-fields.md"},
            {"Predefined screens": "api/screens.md"},
        ]
    )
    for entry in config.nav:
        if "API reference" in entry:
            entry["API reference"] = navigation


def on_nav(nav, config, files):
    """Mirror all pages and group the Markdown index by workflow."""
    site = Path(config.site_dir)
    version = config.extra.get("archive", VERSION)
    index = [f"# yahooquery {version}", ""]
    if not config.extra.get("archive"):
        index.extend(
            [
                "> Python access to Yahoo Finance data: quotes, prices, statements, "
                "screening, research, streaming, and a local MCP server.",
                "",
                "Use `yq.Client` for synchronous requests or await "
                "`yq.AsyncClient` calls except `iter_history`, which uses `async for`. "
                "Check `result.errors` before conversion. "
                "Use the documentation matching your installed version.",
                "",
            ]
        )
    full = []
    previous_group = None
    for page in nav.pages:
        uri = page.file.src_uri
        source = page.file.content_string
        target = site / uri
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
        title = page.title or target.stem.replace("_", " ").title()
        if uri == "guide/mcp-observability/index.md":
            # Keep the original Markdown URL and its relative links for existing agents.
            target.parent.with_suffix(".md").write_text(
                source.replace("](../", "]("), encoding="utf-8"
            )
        if uri == "guide/index.md" and not page.title:
            title = "Ticker, Screener and Research"
        if uri == "index.md":
            title = f"Getting started with yahooquery {version}"
        group = (
            " / ".join(ancestor.title for ancestor in reversed(list(page.ancestors)))
            or "Documentation"
        )
        if group != previous_group:
            index.extend(["", f"## {group}", ""])
            previous_group = group
        index.append(f"- [{title}]({config.site_url}{uri})")
        if uri != "release_notes.md":
            full.append(source)
    (site / "llms.txt").write_text("\n".join(index) + "\n", encoding="utf-8")
    (site / "llms-full.txt").write_text("\n\n".join(full), encoding="utf-8")
