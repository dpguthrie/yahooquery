from unittest.mock import Mock

import pytest

from yahooquery import Client


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "live: public checks requiring YAHOOQUERY_LIVE=1"
    )
    config.addinivalue_line("markers", "live_smoke: daily subset of live checks")


def reply(body=None, *, status=200, text="", headers=None):
    response = Mock(
        status_code=status,
        headers=headers or {},
        ok=status < 400,
        text=text,
        url="https://finance.yahoo.com",
    )
    if body is None:
        response.json.side_effect = ValueError
    else:
        response.json.return_value = body
    return response


def envelope(field, result):
    return reply({field: {"result": result, "error": None}})


@pytest.fixture
def session():
    return Mock()


@pytest.fixture
def client(session):
    return Client(session=session, workers=1, retries=0)


def chart(times, **columns):
    return {
        "timestamp": times,
        "meta": {"exchangeTimezoneName": "America/New_York"},
        "indicators": {"quote": [columns]},
    }
