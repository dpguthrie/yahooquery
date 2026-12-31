"""Allowlisted, JSON-ready fields shared by MCP tools."""

from datetime import date
from typing import Generic, TypeVar

from pydantic import (
    AliasChoices,
    AliasPath,
    AwareDatetime,
    BaseModel,
    Field,
    FiniteFloat,
)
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


class CompanyProfile(Record):
    symbol: str
    sector: str | None = None
    industry: str | None = None
    country: str | None = None
    city: str | None = None
    website: str | None = None
    full_time_employees: int | None = None
    long_business_summary: str | None = None


class KeyStatistics(Record):
    symbol: str
    beta: FiniteFloat | None = None
    forward_pe: FiniteFloat | None = Field(default=None, alias="forwardPE")
    price_to_book: FiniteFloat | None = None
    profit_margins: FiniteFloat | None = None
    shares_outstanding: int | None = None
    float_shares: int | None = None
    short_percent_of_float: FiniteFloat | None = None
    held_percent_institutions: FiniteFloat | None = Field(
        None, description="Fraction of shares held by institutions."
    )
    fund_family: str | None = None
    category: str | None = None


class Earnings(Record):
    symbol: str
    quarter: date = Field(
        description="Quarter end. Use the earnings calendar for announcement dates."
    )
    currency: str | None = None
    eps_actual: FiniteFloat | None = None
    eps_estimate: FiniteFloat | None = None
    eps_difference: FiniteFloat | None = None
    surprise_percent: FiniteFloat | None = Field(
        None, description="EPS surprise as a fraction."
    )


class Estimate(Record):
    avg: int | FiniteFloat | None = None
    low: int | FiniteFloat | None = None
    high: int | FiniteFloat | None = None
    number_of_analysts: int | None = None
    growth: FiniteFloat | None = None


class EpsEstimate(Estimate):
    earnings_currency: str | None = None


class RevenueEstimate(Estimate):
    revenue_currency: str | None = None


class AnalystEstimates(Record):
    symbol: str
    period: str
    end_date: date | None = None
    earnings_estimate: EpsEstimate | None = None
    revenue_estimate: RevenueEstimate | None = None


class Filing(Record):
    symbol: str
    date: date
    type: str
    title: str | None = None
    filing_url: str | None = Field(
        None,
        validation_alias="edgarUrl",
        description="Listing URL from Yahoo. May point to Yahoo Finance.",
    )
    document_url: str | None = Field(
        None,
        description="Matching document from the supplied exhibits, when available.",
    )


class Article(Record):
    symbol: str
    title: str
    publisher: str | None = None
    link: str | None = None
    provider_publish_time: AwareDatetime | None = None
    related_tickers: list[str] | None = None


class QuoteDetails(Quote):
    """Extra fields must be requested explicitly."""

    regular_market_change: FiniteFloat | None = Field(
        None, description="Price change in listing currency."
    )
    regular_market_change_percent: FiniteFloat | None = Field(
        None, description="Regular session change in percentage points."
    )
    regular_market_volume: int | None = Field(
        None, description="Regular session trading volume."
    )
    regular_market_open: FiniteFloat | None = None
    regular_market_previous_close: FiniteFloat | None = None
    market_cap: int | None = Field(
        None, description="Market capitalization in Yahoo listing units. Verify scale."
    )
    fifty_two_week_high: FiniteFloat | None = None
    fifty_two_week_low: FiniteFloat | None = None
    trailing_pe: FiniteFloat | None = Field(
        None, alias="trailingPE", description="Trailing price to earnings ratio."
    )
    forward_pe: FiniteFloat | None = Field(
        None, alias="forwardPE", description="Forward price to earnings ratio."
    )
    dividend_yield: FiniteFloat | None = Field(
        None, description="Indicated annual yield in percent."
    )
    trailing_annual_dividend_yield: FiniteFloat | None = Field(
        None,
        description="Trailing annual yield as a fraction. Multiply by 100 for percent.",
    )


class Match(Quote):
    values: dict[str, str | float | int | None] | None = None
    verified: bool | None = None
    unverified: list[str] | None = None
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
    adjclose: FiniteFloat | None = Field(
        None, description="Adjusted close. Select close instead when adjust is true."
    )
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
    reported_value: int | FiniteFloat | None = Field(
        None,
        description="Reported basis. A restatement can exist when this is null.",
    )
    restated_value: int | FiniteFloat | None = None


class FieldInfo(Record):
    tool: str
    field: str
    description: str
    identity: bool
    nullable: bool


class SavedScreen(Record):
    name: str
    title: str


class Predicate(Record):
    field: str
    kind: str
    unit: str
    operators: list[str]
    category: str | None = None
    period: str | None = None
    availability: str | None = None
    sortable: bool | None = None
    example: dict | None = None


class ScreenValue(Record):
    value: str
    label: str


class MarketPrice(Quote):
    regular_market_change: FiniteFloat | None = None
    regular_market_change_percent: FiniteFloat | None = Field(
        None, description="Change in percent."
    )


class Related(Record):
    symbol: str
    related_symbol: str
    score: FiniteFloat | None = None


class Action(Record):
    symbol: str
    event: str
    timestamp: AwareDatetime | None
    bar_date: date | None = None
    currency: str | None = None
    amount: FiniteFloat | None = None
    numerator: FiniteFloat | None = None
    denominator: FiniteFloat | None = None
    split_ratio: str | None = None


class CompanyEvent(Record):
    ticker: str
    company: str | None = Field(None, validation_alias="companyshortname")
    time: AwareDatetime = Field(validation_alias="startdatetime")


class EarningsEvent(CompanyEvent):
    estimated_date: bool | None = Field(validation_alias="dateisestimate")
    eps_estimate: FiniteFloat | None = Field(None, validation_alias="epsestimate")
    eps_actual: FiniteFloat | None = Field(None, validation_alias="epsactual")
    surprise_percent: FiniteFloat | None = Field(
        None, validation_alias="epssurprisepct", description="Percentage points."
    )


class SplitEvent(CompanyEvent):
    old_shares: FiniteFloat | None = Field(validation_alias="old_share_worth")
    new_shares: FiniteFloat | None = Field(None, validation_alias="share_worth")


class IpoEvent(CompanyEvent):
    exchange: str | None = Field(validation_alias="exchange_short_name")
    offer_price: FiniteFloat | None = Field(None, validation_alias="offerprice")
    currency: str | None = Field(None, validation_alias="currencyname")
    deal_type: str | None = Field(None, validation_alias="dealtype")


class EconomicEvent(Record):
    time: AwareDatetime = Field(validation_alias="startdatetime")
    release: str = Field(validation_alias="econ_release")
    country: str = Field(validation_alias="country_code")
    period: str | None = None
    actual: str | FiniteFloat | None = Field(
        None, validation_alias="after_release_actual"
    )
    consensus: str | FiniteFloat | None = Field(
        None, validation_alias="consensus_estimate"
    )
    prior: str | FiniteFloat | None = Field(
        None, validation_alias="prior_release_actual"
    )


class Owner(Record):
    symbol: str
    organization: str
    report_date: date | None = None
    position: int | None = None
    pct_held: FiniteFloat | None = Field(None, description="Fraction of shares held.")
    pct_change: FiniteFloat | None = Field(
        None, description="Fractional change in position."
    )


class Transaction(Record):
    symbol: str
    filer_name: str | None = None
    filer_relation: str | None = None
    start_date: date | None = None
    transaction_text: str | None = None
    shares: int | None = None
    ownership: str | None = None


class Holding(Record):
    symbol: str
    source_symbol: str | None = Field(
        None, description="Constituent ticker. The parent symbol identifies the fund."
    )
    holding_name: str | None = None
    holding_percent: FiniteFloat | None = Field(
        None, description="Portfolio weight as a fraction."
    )


class Fund(Record):
    symbol: str
    category_name: str | None = None
    family: str | None = None
    legal_type: str | None = None
    expense_ratio: FiniteFloat | None = Field(
        None,
        validation_alias=AliasPath(
            "feesExpensesInvestment", "annualReportExpenseRatio"
        ),
        description="Annual report expense ratio as a fraction.",
    )
    turnover: FiniteFloat | None = Field(
        None,
        validation_alias=AliasPath("feesExpensesInvestment", "annualHoldingsTurnover"),
        description="Annual holdings turnover as a fraction.",
    )


class Expiry(Record):
    symbol: str
    expiration: date


class Contract(Expiry):
    contract_symbol: str
    option_type: str
    strike: FiniteFloat
    currency: str | None = None
    bid: FiniteFloat | None = None
    ask: FiniteFloat | None = None
    last_price: FiniteFloat | None = None
    last_trade_date: AwareDatetime | None = None
    volume: int | None = None
    open_interest: int | None = None
    implied_volatility: FiniteFloat | None = Field(
        None, description="Annualized volatility as a fraction."
    )
    in_the_money: bool | None = None


class Future(Record):
    symbol: str
    contract_symbol: str
    expire_date: AwareDatetime | None = None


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
    provider_total: int | None = None
    has_more: bool | None = None
    next_cursor: str | None = None
    expires_at: AwareDatetime | None = None
    artifact: Artifact | None = None
    preview_only: bool | None = None
    coverage_in_file: bool | None = None
    warning: str | None = None
    skipped: dict[str, list[str]] | None = None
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
