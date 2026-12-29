"""Client configuration, precedence and owned session behavior."""

import asyncio
import inspect
from unittest.mock import AsyncMock, Mock, patch

import pytest
from curl_cffi import CurlOpt

import yahooquery as yq

from .conftest import envelope, reply


def test_defaults_and_environment_are_shared():
    sync = inspect.signature(yq.Client).parameters
    native = inspect.signature(yq.AsyncClient).parameters
    assert native.keys() == sync.keys()
    for name, param in sync.items():
        assert native[name].default == param.default
        assert param.kind == inspect.Parameter.KEYWORD_ONLY


@pytest.mark.parametrize("factory", [yq.Client, yq.AsyncClient])
def test_environment_is_resolved_at_construction(factory, monkeypatch, session):
    for key, value in {
        "COUNTRY": "Canada",
        "TIMEOUT": "1.5, 9",
        "WORKERS": "6",
        "RETRIES": "0",
        "MAX_RETRY_WAIT": "45",
        "MAX_REQUESTS_PER_SECOND": "0.5",
        "PROXY": "http://proxy.example:8080",
    }.items():
        monkeypatch.setenv("YAHOOQUERY_" + key, value)
    client = factory(session=session)
    assert client._http.locale["region"] == "CA"
    assert client._http.timeout == (1.5, 9.0)
    assert client._scheduler.workers == 6
    assert client._http.retries == 0
    assert client._http.max_wait == 45.0
    assert client._http._rate._interval == 2
    monkeypatch.setenv("YAHOOQUERY_WORKERS", "invalid")
    assert client._scheduler.workers == 6
    with pytest.raises(ValueError, match="YAHOOQUERY_WORKERS"):
        factory(session=session)
    other = factory(
        session=session,
        country="united states",
        timeout=10,
        retries=2,
        workers=4,
        max_retry_wait=30,
        max_requests_per_second=None,
    )
    for default in (other, factory(session=session, trust_env=False)):
        assert default._http.locale["region"] == "US"
        assert default._http.timeout == 10
        assert default._scheduler.workers == 4
        assert default._http.retries == 2
        assert default._http.max_wait == 30
        assert default._http._rate._interval == 0
    session.assert_not_called()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("country", "unknown"),
        ("country", None),
        ("timeout", (1,)),
        ("timeout", 0.0001),
        ("timeout", (0, 2)),
        ("timeout", (1, False)),
        ("timeout", float("nan")),
        ("timeout", (1, float("inf"))),
        ("max_retry_wait", -1),
        ("max_requests_per_second", 0),
        ("max_requests_per_second", True),
        ("max_requests_per_second", float("inf")),
        ("trust_env", 0),
        ("headers", {"x": "a\r\nX: b"}),
        ("headers", {"bad:key": "a"}),
        ("headers", {"X": 123}),
        ("proxy", "https://private@invalid:port"),
        ("proxy", "file:///private"),
        ("proxy", 123),
    ],
)
def test_rejected_settings(key, value):
    for factory in (yq.Client, yq.AsyncClient):
        with pytest.raises(ValueError, match=key) as error:
            factory(**{key: value})
        assert "private" not in str(error.value)


def test_injected_session_owns_network_options(session, monkeypatch):
    monkeypatch.setenv("YAHOOQUERY_PROXY", "invalid")
    for factory in (yq.Client, yq.AsyncClient):
        for settings in ({"headers": {}}, {"proxy": "http://proxy.example"}):
            with pytest.raises(ValueError, match="supplied session"):
                factory(session=session, **settings)
    with yq.Client(session=session):
        pass
    session.close.assert_not_called()


def test_owned_proxy_does_not_skip_session_setup(monkeypatch):
    monkeypatch.setenv("YAHOOQUERY_PROXY", "http://proxy.example")
    monkeypatch.setenv("YAHOOQUERY_TIMEOUT", "2,8")
    session = Mock()
    session.request.side_effect = [
        reply(),
        reply(text="token"),
        envelope("quoteResponse", [{"symbol": "A"}]),
    ]
    with patch("curl_cffi.requests.Session", return_value=session) as create:
        with yq.Client(headers={"X-Test": "yes"}) as client:
            assert client.quotes("A").data["A"]["symbol"] == "A"
    create.assert_called_once_with(
        impersonate="chrome", headers={"X-Test": "yes"}, proxy="http://proxy.example"
    )
    assert session.request.call_count == 3
    assert all(c.kwargs["timeout"] == (2, 8) for c in session.request.call_args_list)
    session.close.assert_called_once()


def test_async_session_copies_options_and_overrides_proxy(monkeypatch):
    monkeypatch.setenv("YAHOOQUERY_PROXY", "invalid")
    session = AsyncMock()
    session.request.return_value = envelope("chart", [])

    async def run():
        headers = {"X-Test": "first"}
        async with yq.AsyncClient(
            headers=headers, proxy="http://proxy.example", workers=7
        ) as client:
            headers.clear()
            await client.history("A")

    with patch("curl_cffi.requests.AsyncSession", return_value=session) as create:
        asyncio.run(run())
    create.assert_called_once_with(
        impersonate="chrome",
        headers={"X-Test": "first"},
        proxy="http://proxy.example",
        max_clients=7,
    )
    session.close.assert_awaited_once()


def test_disable_environment_and_explicit_no_proxy(monkeypatch):
    monkeypatch.setenv("YAHOOQUERY_PROXY", "http://proxy.example")
    with patch("curl_cffi.requests.Session") as create:
        with yq.Client(trust_env=False):
            options = create.call_args.kwargs
            assert options["trust_env"] is False
            assert options["verify"]
            assert options["curl_options"] == {CurlOpt.PROXY: "", CurlOpt.NOPROXY: ""}
        with yq.Client(proxy=None):
            assert create.call_args.kwargs["curl_options"] == {CurlOpt.PROXY: ""}
        with yq.Client(proxy="http://explicit.example", trust_env=False):
            assert create.call_args.kwargs["curl_options"] == {CurlOpt.NOPROXY: ""}
