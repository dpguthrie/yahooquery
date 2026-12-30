"""Allowlisted, JSON-ready fields shared by MCP tools."""

from datetime import date
from typing import Generic, TypeVar

from pydantic import AliasChoices, AwareDatetime, BaseModel, Field, FiniteFloat
from pydantic.alias_generators import to_camel


class Record(BaseModel, alias_generator=to_camel, serialize_by_alias=True):
    """Keep field names consistent with yahooquery records."""


class Listing(Record):
    symbol: str
    name: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "longName", "shortName", "longname", "shortname", "name"
        ),
    )
    exchange: str | None = None
    venue: str | None = Field(
        default=None, validation_alias=AliasChoices("fullExchangeName", "exchDisp")
    )
    quote_type: str | None = None
    currency: str | None = None


class Quote(Listing):
    regular_market_price: FiniteFloat | None = None
    regular_market_time: AwareDatetime | None = None
    exchange_data_delayed_by: int | None = None
    market_state: str | None = None


class Match(Quote):
    rank: int
    market_cap: int | None = None
    regular_market_volume: int | None = None


class Bar(Record):
    symbol: str
    currency: str | None
    date: date
    timestamp: AwareDatetime
    exchange_timezone: str
    open: FiniteFloat | None = None
    high: FiniteFloat | None = None
    low: FiniteFloat | None = None
    close: FiniteFloat | None = None
    adjclose: FiniteFloat | None = None
    volume: int | None = None


class MetricName(Record):
    metric: str
    statement: str
    yahoo_id: str
    frequencies: list[str]


class Observation(Record):
    symbol: str
    metric: str
    as_of_date: date
    period_type: str
    currency_code: str | None = None
    reported_value: int | FiniteFloat | None = None
    restated_value: int | FiniteFloat | None = None


class Failure(BaseModel):
    message: str
    status: int | None


class Metadata(BaseModel):
    source: str = "Yahoo Finance"
    empty: list[str] = Field(default_factory=list)
    next_offset: int | None = None
    unsupported: list[str] = Field(default_factory=list)
    missing: dict[str, list[str]] = Field(default_factory=dict)


Row = TypeVar("Row", bound=BaseModel)


class Output(BaseModel, Generic[Row]):
    data: list[Row]
    errors: dict[str, Failure]
    meta: Metadata
