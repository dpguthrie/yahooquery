"""Allowlisted, JSON-ready fields shared by MCP tools."""

from datetime import date
from typing import Generic, TypeVar

from pydantic import AliasChoices, AwareDatetime, BaseModel, Field, FiniteFloat
from pydantic.alias_generators import to_camel

from yahooquery.fields import Template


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
    exchange_timezone: str | None = None
    dividends: FiniteFloat | None = None
    splits: FiniteFloat | None = None
    capital_gains: FiniteFloat | None = None
    open: FiniteFloat | None = None
    high: FiniteFloat | None = None
    low: FiniteFloat | None = None
    close: FiniteFloat | None = None
    adjclose: FiniteFloat | None = None
    volume: int | None = None


class FinancialTemplate(Record):
    symbol: str
    template: Template
    description: str


class MetricName(Record):
    metric: str
    statement: str
    yahoo_id: str
    frequencies: list[str]


class MetricDetails(MetricName):
    unit: str = Field(description="Display category only. Check currency and scale.")
    aliases: list[str]
    parents: dict[str, str | None] = Field(
        description=(
            "Parent metric by layout (N normal, B bank, I insurance, V investment "
            "company). A missing key means absent. Null means a root or heading."
        )
    )
    sections: dict[str, str] = Field(
        description="Heading paths by layout. Headings have no metric ID."
    )
    children: dict[str, list[str]] = Field(
        description="Direct metric names by layout. Rows can overlap. Do not sum."
    )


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


class Artifact(BaseModel):
    uri: str
    media_type: str
    bytes: int
    rows: int
    expires_at: AwareDatetime | None = None
    path: str | None = None


class Metadata(BaseModel):
    requested: list[str] | None = None
    with_data: list[str] | None = None
    failed: list[str] | None = None
    fields: list[str] | None = None
    interval: str | None = None
    period: str | None = None
    start: str | int | None = None
    end: str | int | None = None
    adjust: bool | None = None
    timezones: dict[str, str] | None = None
    origin_tool: str | None = None
    delivery: str | None = None
    returned_rows: int | None = None
    total_rows: int | None = None
    page_rows: int | None = None
    has_more: bool | None = None
    next_cursor: str | None = None
    expires_at: AwareDatetime | None = None
    artifact: Artifact | None = None
    preview_only: bool | None = None
    coverage_in_file: bool | None = None
    warning: str | None = None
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
