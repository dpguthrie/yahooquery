import inspect
from typing import get_args

import pytest

from yahooquery import AsyncClient, Client
from yahooquery.fields import FINANCIAL_FIELDS
from yahooquery.financials import PERIODS, Frequency, Statement


def test_statement_signatures_are_discoverable():
    assert set(get_args(Frequency)) == set(PERIODS)
    assert set(get_args(Statement)) == {*FINANCIAL_FIELDS, "all"}
    for client in (Client, AsyncClient):
        general = dict(inspect.signature(client.financials).parameters)
        del general["statement"]
        for name in (
            "income_statement",
            "cash_flow",
            "balance_sheet",
            "valuation_measures",
        ):
            assert inspect.signature(getattr(client, name)).parameters == general


@pytest.mark.parametrize(
    ("method", "args", "kwargs"),
    [
        ("search", ("A",), {"news_count": 1.5}),
        ("search", ("A",), {"quotes_count": False}),
        ("insights", ("A",), {"reports_count": True}),
        ("history", ("A",), {"end": False}),
        ("history", (None,), {}),
    ],
)
def test_invalid_inputs_do_not_request(client, session, method, args, kwargs):
    with pytest.raises(ValueError):
        getattr(client, method)(*args, **kwargs)
    session.request.assert_not_called()
