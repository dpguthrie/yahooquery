# Track market events

Combine corporate event calendars, earnings announcements and economic releases
with price and financial data to understand when market events occurred.

## Filter earnings and economic events

```python
import yahooquery as yq

with yq.Client() as client:
    earnings = client.calendar(
        "earnings", symbols=["AAPL", "MSFT"],
        start="2025-01-01", end="2026-01-01",
    )
    splits = client.calendar("splits", start="2025-01-01", end="2025-02-01")
    ipos = client.calendar("ipo", start="2025-01-01", end="2025-02-01")
    guidance = client.corporate_events(
        "AAPL", guidance_only=True, start="2025-01-01", end="2026-01-01",
    )
    company_calendar = client.calendar_events("AAPL")

print(earnings.to_records())
print(guidance.to_records(allow_partial=True))
```

`calendar(kind, start=..., end=..., symbols=None, country_code=None, limit=100,
offset=0)` accepts earnings, splits, ipo or economic. Dates use whole UTC days;
the start is inclusive and the end is exclusive. The optional symbol filter
replaces the default region for earnings. Geographic filters are available for
economic releases. A missing event contributes no row, and an absence does not
prove no event occurred.

`corporate_events()` retrieves dated topics and optional guidance.
`calendar_events()` returns company calendar details from summary data. Check
the announcement/source date and event type.

## Find global economic releases

```python
import yahooquery as yq

with yq.Client() as client:
    releases = client.calendar("economic", start="2026-12-01", end="2026-12-05")
print(releases.to_records()[:3])
```

This query covers December 1 through 4 in UTC. Rows use `econ_release`, `country_code`, `period` and `startdatetime`. Preserve the units in `after_release_actual`, `consensus_estimate`, `prior_release_actual` and `originally_reported_actual` before comparing them. An unpublished value can be null.

## Connect events to historical data

Use [historical prices and corporate actions](history.md#choose-corporate-actions)
to analyze dividends and splits reported with price history. Use
[dates and trading sessions](../dates.md) to interpret exchange-local bars
and overnight session labels. To compare expectations with actual earnings,
see [research companies](research.md#compare-earnings-estimates-and-shares).
