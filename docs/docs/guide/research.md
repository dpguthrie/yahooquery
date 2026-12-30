# Research companies and investments

Build context around a security: recent articles, reported and expected
earnings, analyst ratings, research report listings and trade ideas.

## News and analyst views

```python
import yahooquery as yq

with yq.Client() as client:
    news = client.news(["AAPL", "MSFT"], limit=5)
    ratings = client.analyst_ratings(["AAPL", "MSFT"], limit=3)
    insights = client.insights("AAPL", reports_count=5)
    related = client.recommendations("AAPL")
    changes = client.grading_history("AAPL")
    trend = client.recommendation_trend("AAPL")
```

News is limited to retrieved articles; its start-date filter applies locally.
Check publication dates and source URLs before using articles as evidence.
Analyst rankings use one-based positions ordered by Yahoo's score; distinguish
a zero score from missing coverage. Recommendations and ratings are provider
data, not predictions of future performance.

## Explore research listings

```python
with yq.Client() as client:
    reports = client.reports(report_type="Analyst Report", limit=10)
    ideas = client.trade_ideas(term="Long term", limit=10)
    search = client.search("AAPL", research=True)

print(reports.to_records(allow_partial=True))
print(ideas.to_records(allow_partial=True))
print(search.to_records("researchReports"))
```

`reports()` accepts report_type, sector and investment_rating.
`trade_ideas()` accepts term, sector and trend. Multiple choices within a
field use OR; different fields use AND. Both take start, end, limit and offset.
Public results are listings and may lack subscriber fields. Yahoo controls
filter availability.

## Compare earnings estimates and shares

```python
import yahooquery as yq

with yq.Client() as client:
    estimates = client.earnings_trend("MSFT", basis="gaap").to_records()
    actuals = client.earning_history("MSFT", basis="gaap").to_records()
    shares = client.shares_outstanding("AAPL", start="2025-01-01", end="2026-01-01")
    notices = client.summary("VZ", "corporateActions")
    targets = client.financial_data("MSFT").to_records()
    weights = client.fund_sector_weightings("SPY")
print([r.get("epsRevisions") for r in estimates])
print(notices.to_records("corporateActions.corporateActions"))
print(targets[0].get("targetMeanPrice"))
```

Use the same basis when comparing actuals with estimates. Omit it for Yahoo’s default. For both bases in one request use `summary()` with `earningsTrendGaap`, `earningsTrendNonGaap`, `earningsHistoryGaap` and `earningsHistoryNonGaap`. Select the `trend` or `history` section within the requested module. The company default can differ from your requested basis.

Compare `earningsEstimate`, `revenueEstimate`, `epsTrend` and `epsRevisions` by `period`. Use industry and index trends for peer context. Retain missing periods. For fund costs and holdings see `fund_profile()` and `fund_top_holdings()`. An announced dividend and a historical distribution describe different events.

Share observations run from the inclusive start to the exclusive end. Each source observation has an index. Counts can repeat or disagree at one instant. They differ from weighted-average shares used for EPS. Keep `TotalRevenue` and `TotalRevenueAsReportedSupplemental` separate because they can differ for financial institutions.

## Subscriber access

Use a session already authorized for the service. The client does not collect passwords or complete verification. Use `premium=True` on financials, corporate_events, insights, reports or trade_ideas. Other subscriber routes are `report(report_id)`, `trade_idea(idea_id)`, `company_360(symbols)`, `technical_events(symbols)`, `portal(symbols)`, `fair_value(symbols)` and `value_analyzer(symbols, drilldown=False)`.

Subscriber responses have not been verified with an entitled account. These routes may have changed. A denied subscriber request never falls back to public listings.


For current corporate announcements and economic releases, see
[Track market events](events.md). For historical income, expenses and valuation
metrics, use [Compare financial statements](financials.md).
