"""Bounded, read-only operations on the public async client."""

from __future__ import annotations

import re
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, Field, StringConstraints

import yahooquery as yq

from .models import Bar, Listing, Match, Metadata, Observation, Output, Quote

Symbol = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, max_length=32, pattern=r"^[A-Za-z0-9^][A-Za-z0-9.^=_-]*$"
    ),
]
Metric = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9]{0,99}$")]
Price = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Region = Annotated[str, StringConstraints(pattern=r"^[a-z]{2}$")]
MAX_OFFSET = 1000


class Request(BaseModel, extra="forbid", strict=True):
    output: ClassVar[type[Output]]
    invalid_input: ClassVar[str] = "Check ticker symbols against lookup_instruments."

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        raise NotImplementedError

    def project(self, result: yq.Result, meta: Metadata) -> list[dict]:
        if isinstance(result.data, dict):
            meta.empty = [key for key, value in result.data.items() if not value]
        return result.to_records(allow_partial=True)


class Page(Request):
    limit: int = Field(default=10, ge=1, le=20)
    offset: int = Field(default=0, ge=0, le=MAX_OFFSET)

    def project(self, result: yq.Result, meta: Metadata) -> list[dict]:
        rows = super().project(result, meta)
        end = self.offset + self.limit
        # ISIN candidates arrive in one keyed response without upstream paging.
        if isinstance(result.data, dict):
            more = len(rows) > end
            rows = rows[self.offset : end]
        else:
            more = len(rows) == self.limit
        if more and end <= MAX_OFFSET:
            meta.next_offset = end
        return rows


class Lookup(Page):
    """Find listings by name, ticker or ISIN. Check exchange and currency."""

    output = Output[Listing]
    invalid_input = "Check the ISIN format and check digit."
    query: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        if re.fullmatch("[A-Za-z]{2}[A-Za-z0-9]{9}[0-9]", self.query):
            return await client.resolve_isin(self.query)
        return await client.lookup(self.query, limit=self.limit, offset=self.offset)


class Quotes(Request):
    """Get recent regular-market prices and times. Quotes may be delayed."""

    output = Output[Quote]
    symbols: list[Symbol] = Field(min_length=1, max_length=20)

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.quotes(self.symbols)


class History(Request):
    """Get daily bars with close, adjusted close, local dates and UTC times."""

    output = Output[Bar]
    symbols: list[Symbol] = Field(min_length=1, max_length=3)
    period: Literal["5d", "1mo"] = "5d"

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.history(self.symbols, period=self.period, events=None)

    def project(self, result, meta):
        rows = super().project(result, meta)
        for row in rows:
            windows = result.metadata.get(row["symbol"], [])
            row["currency"] = windows[0].get("currency") if windows else None
        return rows


class Financials(Request):
    """Get reported and restated statement metrics by fiscal period."""

    output = Output[Observation]
    invalid_input = (
        "Check metric names and frequency. Try TotalRevenue with annual frequency."
    )
    symbols: list[Symbol] = Field(min_length=1, max_length=3)
    metrics: list[Metric] = Field(
        min_length=1,
        max_length=4,
        description=(
            "Metric names without frequency prefixes, e.g. "
            "TotalRevenue, BasicEPS or TotalAssets."
        ),
    )
    frequency: Literal["annual", "quarterly", "trailing"] = "annual"

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        return await client.financials(
            self.symbols, metrics=self.metrics, frequency=self.frequency
        )


class Screen(Page):
    """Screen by region and inclusive price bounds in listing currency."""

    output = Output[Match]
    invalid_input = "Check the region and ensure min_price does not exceed max_price."
    regions: list[Region] = Field(
        min_length=1,
        max_length=5,
        description="Lowercase two-letter regions, e.g. us, ca.",
    )
    asset_type: Literal["equity", "etf", "mutualfund"] = "equity"
    min_price: Price | None = None
    max_price: Price | None = None
    sort_by: Literal["ticker", "intradayprice"] = "ticker"
    descending: bool = True

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        regions = [("region", "eq", region) for region in self.regions]
        criteria = regions[0] if len(regions) == 1 else ("any", *regions)
        price: tuple | None
        if self.min_price is not None and self.max_price is not None:
            price = ("intradayprice", "between", self.min_price, self.max_price)
        elif self.min_price is not None:
            price = ("intradayprice", "gte", self.min_price)
        elif self.max_price is not None:
            price = ("intradayprice", "lte", self.max_price)
        else:
            price = None
        return await client.screen(
            ("all", criteria, price) if price else criteria,
            asset_type=self.asset_type,
            sort_by=self.sort_by,
            descending=self.descending,
            limit=self.limit,
            offset=self.offset,
        )


TOOLS: dict[str, type[Request]] = {
    "lookup_instruments": Lookup,
    "get_quotes": Quotes,
    "get_price_history": History,
    "get_financials": Financials,
    "screen_instruments": Screen,
}
