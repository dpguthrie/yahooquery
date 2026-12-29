# Screen symbols and search public listings

```python
from yahooquery import Client

with Client() as client:
    leaders = client.screeners(["most_actives", "day_gainers"], limit=10)
    reports = client.reports(report_type="Analyst Report", limit=10)
    ideas = client.trade_ideas(term="Long term", limit=10)
    matches = client.search("Apple").to_records("quotes")

print(leaders.to_records()[:2])
print(matches[:2])
```

- `screeners(screens, limit=25, offset=0)` accepts names or UUIDs. The limit applies to each screen. Tables include screen, rank and symbol. See the [screen catalog](../api/screens.md) or `yahooquery.constants.SCREENERS` for known names. Unlisted names are passed through to Yahoo. If Yahoo marks a screen as premium and omits quotes, the screen appears in `result.errors`.
- `reports()` accepts report_type, sector and investment_rating. `trade_ideas()` accepts term, sector and trend. Multiple choices within a field use OR. Different fields use AND. Both take start, end, limit and offset. Public results are listings and may lack subscriber fields. Yahoo controls which filters are available.
- `calendar(kind, start=..., end=..., limit=100, offset=0)` requests earnings, splits or ipo. Visualization date filters use whole days.
- `search(query, quotes_count=10, news_count=10)` returns a mapping. Choose the quotes or news section for a table.
- `currencies()`, `exchanges()`, `market_summary()` and `trending()` return lists. Country defaults are in `yahooquery.constants.COUNTRIES`.

## Subscriber access

Use a session already authorized for the service. The client does not collect passwords or complete verification. Use `premium=True` on financials, corporate_events, insights, reports or trade_ideas. Other subscriber routes are `report(report_id)`, `trade_idea(idea_id)`, `company_360(symbols)`, `technical_events(symbols)`, `portal(symbols)`, `fair_value(symbols)` and `value_analyzer(symbols, drilldown=False)`.

Subscriber responses have not been verified with an entitled account. These routes may have changed. A denied subscriber request never falls back to public listings.
