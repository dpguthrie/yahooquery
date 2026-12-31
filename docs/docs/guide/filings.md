# Match financial metrics to company filings

If a number looks different from a company's annual report, first check
**what the number includes**. A company may list wages and insurance
separately while Yahoo groups them under selling, general and administrative
expenses (SG&A). A change in SG&A can leave total operating expenses unchanged.

yahooquery preserves the figures and signs Yahoo returns. The
[metric catalog](../api/metrics.md) maps each Python name to a Yahoo ID.
The filing examples below show how those metrics lined up for specific
companies and periods. Other companies can group the same costs differently.

## Choose a metric

| What do you want to compare? | Where to start |
| --- | --- |
| The same measure across companies | Request the same Yahoo metric for each company. Check which costs each company discloses before comparing ratios. |
| A total printed in an annual report | Look for a matching `AsReportedSupplemental` metric and compare it with the filing. Yahoo may omit it. |
| A line item that changed after upgrading from 2.x | Check the series ID, sign and components. [See the SG&A example](#why-sga-changed-in-3x). |
| The amount a company originally published | Check the dated filing itself. The available Yahoo value fields alone cannot establish what was public on a particular date. |

Search by name or Yahoo ID offline. Pass the Python name to `metrics` without
a frequency prefix. For example, the annual request for `StaffCosts` uses
`EQ0YG_12M` and returns `annualStaffCosts` in the `metric` column.

```python
import yahooquery as yq

print(yq.financial_metrics("income_statement", query="AsReported"))
print(yq.financial_metrics("income_statement", query="EQ0YG"))
```

## Find a metric's group

The [full metric catalog](../api/metrics.md) shows where Yahoo places each
statement metric. The [downloadable CSV](../api/statement-groups.csv) has
one row per metric. Its four layout columns use the same letters you see
in parentheses in the catalog.

| Code | Statement layout |
| --- | --- |
| `N` | Normal (general corporate) |
| `B` | Bank |
| `I` | Insurance company |
| `V` | Investment company |

The names come from [Morningstar's financial statement guidance, section 3](https://advhypo.morningstar.com/Enterprise/VTC/EquityData/EquityDataFeedsFinancialsGuidance.pdf#page=11).
The placements in the catalog come from Yahoo's public statement layouts.

For example, the `StaffCosts` row lists
`SellingGeneralAndAdministrativeExpenses` (N, B, I) and `TotalExpenses` (V).
Read that as “look under SG&A for the first three layouts, or under total
expenses for the investment company layout.” You still request `StaffCosts`
in all four cases.

### Check the layout for a symbol

Call [financial_templates](../api/financial_templates.md) once for the symbols
you want to compare. Use the returned codes with the offline catalog.

```python
import yahooquery as yq

with yq.Client() as client:
    result = client.financial_templates(["AAPL", "JPM", "MET"])

for symbol, row in result.data.items():
    layout = row["template"]
    assets = yq.metric_children("TotalAssets", template=layout)
    print(symbol, row["description"], list(assets))
print(result.errors)
```

In a sample request Apple returned `N`, JPMorgan Chase `B` and MetLife `I`.
A layout can differ from the company's industry. yahooquery reads
`financialsTemplate.codeV2` or falls back to `code` when the newer field is
missing, null or empty. If Yahoo omits the layout or returns an unfamiliar
code, check `result.errors` and leave the layout unknown. For the original
fields, use `client.summary(symbols, "financialsTemplate")`.

**Use the layout as a guide to grouping.** For example, Yahoo returned
`B` for MAIN, yet its annual statements included `CurrentDebt`, which the
bank layout omits. If a metric is missing from a filtered search, try
`yq.financial_metrics(query="CurrentDebt")` without a template. You can
request that metric by name regardless of layout.

### Read the table in either direction

- **Find the parent.** Look up the metric and read the column for your layout.
  Follow that name up the table until you reach `Top level` or a `Section /`
  heading. Headings have no requestable ID.
- **Find the components.** Filter the layout column for the parent name.
  For example, filter `N` for `SellingGeneralAndAdministrativeExpenses` to see
  the eight rows Yahoo can display directly beneath SG&A.
- **Interpret a blank.** The layout does not list the metric. The nine
  valuation measures belong to [Key Statistics](https://finance.yahoo.com/quote/AAPL/key-statistics/)
  and have no statement parent. A blank says nothing about the amount.

Use the [offline helpers](discovery.md#inspect-a-financial-metric) to move
from a line item to its group and then list the other rows in that group.
The package includes the catalog, so no CSV download is needed.

```python
import yahooquery as yq

parents = yq.metric_parents("StaffCosts")
print(parents["V"])  # TotalExpenses
parent = parents["N"]  # SellingGeneralAndAdministrativeExpenses
if parent is not None:
    children = yq.metric_children(parent, template="N")
    print(len(children), children["StaffCosts"])  # 8 EQ0YG
```

**Check the available rows before adding them.**
[Morningstar describes parent rows as subtotals in its templates](https://advhypo.morningstar.com/Enterprise/VTC/EquityData/EquityDataFeedsFinancialsGuidance.pdf#page=13).
Yahoo may supply only some of the rows for a symbol and period. For example,
Kalray had amounts for five of the eight possible SG&A rows in 2025.
Compare the direct children with the parent on the same basis. Adding both
a subtotal and its underlying rows double counts expenses. Some calculated
totals, such as gross profit, appear at the top level.
[Check the arithmetic against the filing](#check-how-totals-add-up).

The groups reflect the public layouts behind Yahoo's
[income statement](https://finance.yahoo.com/quote/AAPL/financials/),
[balance sheet](https://finance.yahoo.com/quote/AAPL/balance-sheet/) and
[cash flow statement](https://finance.yahoo.com/quote/AAPL/cash-flow/)
as observed on 30 December 2026. Yahoo can change these layouts. The client
requests the same metric ID regardless of its display group.

## Compare a filing total with Yahoo's standard total

[Kalray's 2025 consolidated income statement, page 5](https://www.actusnews.com/documents/ACTUS-0-17663-2025-kalray-comptes-conso-def.pdf#page=5)
shows operating expenses of **€38.618 million**. Yahoo's standard measure
for the same year has a magnitude of **€32.900 million**. Request both
series to see which one matches the report.

```python
import yahooquery as yq

with yq.Client() as client:
    result = client.income_statement(
        "ALKAL.PA",
        metrics=["OperatingIncomeExpenses", "OperatingExpenseAsReportedSupplemental"],
        frequency="annual",
        start="2025-01-01",
        end="2026-01-01",
    )

for row in result.to_records():
    print(row["metric"], row.get("dataIdV2"), row["asOfDate"], row["periodType"],
          row.get("currencyCode"), row.get("reportedValue"), row.get("restatedValue"))
print(result.missing)
```

For the year ended 31 December 2025, Yahoo returned these amounts in EUR.

| Metric | Yahoo ID | `reportedValue` | `restatedValue` |
| --- | --- | ---: | ---: |
| `OperatingIncomeExpenses` | `EQNIG` | absent | −32,900,000 |
| `OperatingExpenseAsReportedSupplemental` | `EQKB9` | absent | −38,618,000 |

**Choose the metric first.** Yahoo labels values as reported
(`reportedValue`) or restated (`restatedValue`). The word “reported” in a
metric name does not tell you which field will be populated.
Even the series that matches the filing came back in
`restatedValue`. Selecting only `reportedValue` would lose both observations.

**Does a restated value mean the company corrected an error?** A populated
`restatedValue` alone cannot tell you that. For example,
[Morningstar's guidance on comparative periods, section 2.1](https://advhypo.morningstar.com/Enterprise/VTC/EquityData/EquityDataFeedsFinancialsGuidance.pdf#page=5)
explains that its restated series can include unchanged figures from a
later filing. To verify a revision, compare the original filing with the
same period in a later report and check the notes.

Keep both fields when comparing data. A blank field means Yahoo supplied no
value there. A zero is a value. Use [the long layout](financials.md#choose-a-table-layout)
to see the two fields side by side. In the wide layout, check `valueType`
before comparing rows.

## Why SG&A changed in 3.x

Kalray lists expenses by type and gives no SG&A subtotal. Its
[2025 expense notes 6.5 and 6.6, pages 43–44](https://www.actusnews.com/documents/ACTUS-0-17663-2025-kalray-comptes-conso-def.pdf#page=43)
let us reconstruct both Yahoo figures from the same filing. This table uses
positive amounts in thousands of euros so you can add the rows directly.

| Expense in Kalray's notes | Corresponding 3.x metric | Yahoo ID | € thousands |
| --- | --- | --- | ---: |
| Advertising, publications and public relations | `SellingAndMarketingExpenses` | `EQ56S` | 132 |
| Postage and telecommunications | `TelecommunicationExpense` | `EQ2CK` | 79 |
| Insurance premiums | `InsuranceAndClaims` | `EQEC0` | 147 |
| Personnel (14,518) plus external staff (23) | `StaffCosts` | `EQ0YG` | 14,541 |
| Property service charges | `RentExpense` | `EQCRC` | 202 |

- **2.x** returned €358,000 for `SellingGeneralAndAdministration` (ID `20159`).
  That matches the first three rows.
- **3.x** returned −€15,101,000 for `SellingGeneralAndAdministrativeExpenses`
  (ID `EQYWG`). Its magnitude matches all five rows.
- **Both** Yahoo datasets showed €32.9 million in standard operating expenses
  by magnitude. Adding staff costs to the 3.x SG&A subtotal again would
  double count them in this example.

The same pattern appears in [Kalray's FY2022 figures, pages 46–47](https://www.actusnews.com/documents/ACTUS-0-14696-plaquette-kalray-conso-2023.pdf#page=46).
The SG&A magnitudes were €709,000 in 2.x and €17,292,000 in 3.x.
Both versions showed €40,727,000 in standard operating expenses by magnitude.
The [company's own operating expenses on page 5](https://www.actusnews.com/documents/ACTUS-0-14696-plaquette-kalray-conso-2023.pdf#page=5)
were €50,328,000, matching `OperatingExpenseAsReportedSupplemental` in magnitude.

The FY2025 amount of €202,000 matches *charges locatives et de copropriété*.
Kalray lists
€4,405,000 in rentals separately. This is why a literal translation of a
metric name can lead you to the wrong line in the notes.

These sums explain the observed difference for Kalray. They do not establish
a formula for other companies. The series ID and the populated value field
both changed, so this comparison cannot isolate the effect of a restatement.
When [migrating from 2.x](migration.md), recheck historical periods with one
consistent series before joining old and new data.

## Look up common filing labels

These examples match [Apple's fiscal 2025 Form 10-K, Item 8](https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20250927.htm)
to Yahoo's annual data for `AAPL`. The amounts below use Yahoo's signs and
are divided by one million to match the filing's scale. For example, Apple
shows cost of sales as a positive expense. Yahoo supplies a negative amount.

| Statement | Filing label | Metric | Yahoo ID | USD millions |
| --- | --- | --- | --- | ---: |
| Income | Net sales | `TotalRevenue` | `EQT07` | 416,161 |
| Income | Cost of sales | `CostOfRevenue` | `EQ8Y4` | −220,960 |
| Income | Gross margin in dollars | `GrossProfit` | `EQ46Q` | 195,201 |
| Income | Research and development | `ResearchAndDevelopmentExpenses` | `EQWH1` | −34,550 |
| Income | SG&A | `SellingGeneralAndAdministrativeExpenses` | `EQYWG` | −27,601 |
| Income | Operating expenses | `OperatingIncomeExpenses` | `EQNIG` | −62,151 |
| Income | Operating income | `TotalOperatingProfitLoss` | `EQIEA` | 133,050 |
| Income | Net income | `NetIncomeAfterNonControllingMinorityInterests` | `EQ7WE` | 112,010 |
| Balance sheet | Cash and cash equivalents | `CashAndCashEquivalents` | `EQWXW` | 35,934 |
| Balance sheet | Current assets | `TotalCurrentAssets` | `EQGNO` | 147,957 |
| Balance sheet | Noncurrent assets | `TotalNonCurrentAssets` | `EQLPU` | 211,284 |
| Balance sheet | Total assets | `TotalAssets` | `EQYZU` | 359,241 |
| Balance sheet | Current liabilities | `TotalCurrentLiabilities` | `EQVQ9` | 165,631 |
| Balance sheet | Noncurrent liabilities | `TotalNonCurrentLiabilities` | `EQ7SO` | 119,877 |
| Balance sheet | Total liabilities | `TotalLiabilities` | `EQRG7` | 285,508 |
| Balance sheet | Shareholders’ equity | `TotalEquity` | `EQE13` | 73,733 |
| Cash flow | Operating activities | `CashFlowFromOperatingActivitiesIndirect` | `EQ9RO` | 111,482 |
| Cash flow | Investing activities | `CashFlowFromInvestingActivities` | `EQ1HW` | 15,195 |
| Cash flow | Financing activities | `CashFlowFromFinancingActivities` | `EQZNP` | −120,686 |
| Cash flow | Purchases of property, plant and equipment | `PurchaseOfPropertyPlantAndEquipment` | `EQW10` | −12,715 |
| Cash flow | Beginning cash balance, including restricted cash | `CashAndCashEquivalentsBeginningOfPeriod` | `EQECK` | 29,943 |
| Cash flow | Increase in cash | `ChangeInCash` | `EQHH0` | 5,991 |
| Cash flow | Ending cash balance, including restricted cash | `CashAndCashEquivalentsEndOfPeriod` | `EQU9Z` | 35,934 |

## Check how totals add up

These rollups use the **signed** Apple FY2025 amounts above, in USD millions.
Each row shows one way to reconstruct a total for that filing. Use either
the total or its components in a calculation, never both.

| Total | Components in this filing | Calculation |
| --- | --- | --- |
| Gross profit | Net sales plus signed cost of sales | 416,161 − 220,960 = 195,201 |
| Operating expenses | R&D plus SG&A | −34,550 − 27,601 = −62,151 |
| Operating income | Gross profit plus signed operating expenses | 195,201 − 62,151 = 133,050 |
| Total assets | Current plus noncurrent assets | 147,957 + 211,284 = 359,241 |
| Total liabilities | Current plus noncurrent liabilities | 165,631 + 119,877 = 285,508 |
| Total assets, cross-check | Liabilities plus equity | 285,508 + 73,733 = 359,241 |
| Change in cash | Operating, investing and financing cash flows | 111,482 + 15,195 − 120,686 = 5,991 |
| Ending cash | Beginning cash plus change in cash | 29,943 + 5,991 = 35,934 |

For another company, check the notes for extra items. For example, exchange
rate movements can affect ending cash. The cash flow statement may also
include restricted cash that the balance sheet lists separately.

To test the operating expense rollup, request the three metrics together.
The wide layout keeps each period, currency and value field on a separate row.
Skip incomplete rows, since a missing expense could change the result.

```python
import yahooquery as yq

rd = "ResearchAndDevelopmentExpenses"
sga = "SellingGeneralAndAdministrativeExpenses"
total = "OperatingIncomeExpenses"
with yq.Client() as client:
    result = client.income_statement(
        "AAPL", metrics=[rd, sga, total], start="2025-01-01", end="2026-01-01"
    )

for row in result.to_records(layout="wide"):
    if all(row.get(key) is not None for key in (rd, sga, total)):
        difference = row[total] - (row[rd] + row[sga])
        print(row["symbol"], row["asOfDate"], row["currencyCode"],
              row["valueType"], difference)
print(result.missing)
```

A zero difference confirms the arithmetic for that observation. A difference
can reflect other costs, rounding or a different definition. Check the filing
before carrying the same formula over to another company.

## Check a mismatch

1. Match the company and reporting scope. Consolidated accounts cover the
   group. A parent company or business segment can show different amounts.
2. Check the fiscal period and `periodType`. A year and a trailing twelve
   months can share an end date. Yahoo can also label a fiscal period by
   month end. Apple's fiscal year ended 27 September 2025, while Yahoo
   returned `2025-09-30` as `asOfDate` for the examples above.
3. Check `currencyCode`, units and expense signs. Preserve the original
   sign when calculating totals. Compare a subtotal with its components
   before adding any rows together.
4. Check [missing metrics and errors](financials.md#check-coverage-before-comparing-periods).
   If the difference remains, compare the same Yahoo ID and value field.
   When reporting a mismatch, include the symbol, method, metric, period,
   package version and a link to the filing page. Omit session details.
