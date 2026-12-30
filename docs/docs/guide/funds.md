# Explore funds and holdings

Inspect ETFs and mutual funds, compare cost and allocation data, and examine
holdings reported by Yahoo. Fields and reporting dates vary by fund.

## Compare fund profiles and allocations

```python
import yahooquery as yq

with yq.Client() as client:
    symbols = ["VTI", "SPY"]
    profiles = client.fund_profile(symbols)
    performance = client.fund_performance(symbols)
    sectors = client.fund_sector_weightings(symbols)
    holdings = client.fund_top_holdings(symbols)

print(profiles.to_records(allow_partial=True))
print(holdings.to_records(allow_partial=True))
```

Use these methods according to the data you need.

| Goal | Methods |
| --- | --- |
| Profile and performance | `fund_profile()`, `fund_performance()` |
| Holdings and ownership | `fund_top_holdings()`, `fund_holding_info()`, `fund_ownership()` |
| Equity, bond and ratings breakdowns | `fund_equity_holdings()`, `fund_bond_holdings()`, `fund_bond_ratings()` |
| Portfolio composition | `fund_sector_weightings()`, `fund_category_holdings()` |

## Fetch several fund modules at once

```python
with yq.Client() as client:
    result = client.summary("VTI", modules=["topHoldings", "fundProfile"])

holdings = result.to_records("topHoldings.holdings")
```

Use [summary module names](../api.md#summary-modules) to select other sections.
Check currency, value units, percentage scale, and reporting period before
comparing funds. A returned top-holdings list is not necessarily the entire portfolio.

To discover ETFs and mutual funds using region or price criteria, see
[screen investments](screening.md). For historical fund prices or distributions,
see [historical prices](history.md). The complete method signatures and result
shapes are in the [API reference](../api.md).
