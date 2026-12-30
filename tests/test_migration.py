"""Check the quick start, migration example and public guide signatures."""

import ast
import inspect
import re
from pathlib import Path

import pytest

from yahooquery import Client

from .conftest import chart, envelope, reply

DOCS = Path(__file__).resolve().parents[1] / "docs/docs"
GUIDE = DOCS / "guide/migration.md"


def test_quick_start(monkeypatch, session, capsys):
    monkeypatch.setattr("curl_cffi.requests.Session", lambda **kwargs: session)

    def respond(method, url, **kwargs):
        assert "events" not in kwargs["params"]
        if url.endswith("/MSFT"):
            return reply({}, status=404)
        return envelope("chart", [chart([1704205800], close=[42.5])])

    session.request.side_effect = respond
    page = DOCS / "index.md"
    code = (
        page.read_text(encoding="utf-8").split("```python\n", 1)[1].split("```", 1)[0]
    )
    exec(compile(code, str(page), "exec"), {})
    output = capsys.readouterr().out
    assert "MSFT" in output
    assert "AAPL 2024-01-02 42.5" in output


def test_task_examples_bind_to_client():
    for page in DOCS.rglob("*.md"):
        if page.name == "release_notes.md":
            continue
        for code in re.findall(
            r"^```python\n(.*?)^```", page.read_text(encoding="utf-8"), re.M | re.S
        ):
            for call in ast.walk(ast.parse(code, filename=str(page))):
                if not isinstance(call, ast.Call) or not isinstance(
                    call.func, ast.Attribute
                ):
                    continue
                owner = call.func.value
                if isinstance(owner, ast.Name) and owner.id == "client":
                    bind_client_call(call)


def bind_client_call(call):
    method = getattr(Client, call.func.attr)
    inspect.signature(method).bind(
        None, *call.args, **{k.arg: k.value for k in call.keywords}
    )


def test_documented_replacement_signatures():
    calls = re.findall(r"`(c\.[a-z_]+\([^)`]*\))", GUIDE.read_text(encoding="utf-8"))
    assert len(calls) >= 30
    for expression in calls:
        call = ast.parse(expression, mode="eval").body
        bind_client_call(call)


def test_migration_example(monkeypatch, session):
    pytest.importorskip("pandas")
    monkeypatch.setattr("curl_cffi.requests.Session", lambda **kwargs: session)

    def respond(method, url, **kwargs):
        if "/chart/" in url:
            return envelope("chart", [chart([1], close=[1])])
        if "/quoteSummary/" in url:
            return envelope("quoteSummary", [{"price": {"symbol": "AAPL"}}])
        return reply(text="test")

    session.request.side_effect = respond
    source = (
        GUIDE.read_text(encoding="utf-8").split("```python\n", 1)[1].split("```", 1)[0]
    )
    namespace = {}
    exec(compile(source, str(GUIDE), "exec"), namespace)
    assert list(namespace["df"]["symbol"]) == ["AAPL", "MSFT"]
    assert namespace["profiles"].data["AAPL"]["price"]["symbol"] == "AAPL"
