# Convert results to pandas or Polars

Choose the engine you need. Run `python -m pip install 'yahooquery[pandas]'`, `python -m pip install 'yahooquery[polars]'` or install both with `python -m pip install 'yahooquery[pandas,polars]'`. The base package provides `to_records()`, which returns a list of dictionaries.

## Get a table directly

```python
from yahooquery import Client

with Client() as client:
    df = client.history(["AAPL", "MSFT"]).to_polars()

print(df.select("symbol", "date", "close").head())
```

For pandas, use `to_pandas()` and select columns with `df[["symbol", "date", "close"]].head()`. Both engines use ordinary columns. To recreate a pandas index, use `df.set_index(["symbol", "timestamp"])` on the pandas frame. Intraday bars can share a date.

## Convert one response several ways

The following example uses both extras. Conversion works after the session closes and sends no requests. By default it raises `YahooError` if any symbol failed. Inspect failures before choosing `allow_partial=True`.

```python
from yahooquery import Client

with Client() as client:
    bars = client.history(["AAPL", "MSFT"], period="1mo")

for symbol, error in bars.errors.items():
    print(symbol, error)

records = bars.to_records(allow_partial=True)
pandas_frame = bars.to_pandas(allow_partial=True)
polars_frame = bars.to_polars(allow_partial=True)
assert len(records) == len(pandas_frame) == polars_frame.height
```

## Select a nested section

Pass a dotted path to select one object or repeated list under each symbol. Missing or null sections produce no rows. Unselected nested values remain objects.

```python
from yahooquery import Client

with Client() as client:
    companies = client.summary(["AAPL", "MSFT"], ["price", "assetProfile"])

officers = companies.to_pandas("assetProfile.companyOfficers")
prices = companies.to_pandas("price")
print(officers.head())
```

For financial results, [choose a long or wide layout](financials.md). A wide layout and a dotted path cannot be combined.

## Understand empty columns and data types

Declared columns survive empty results. For example, an empty validation table still has `symbol` and `valid`. Dynamic columns such as individual financial metrics appear when Yahoo supplies observations. The adapters preserve extra fields and use Python objects for mixed values or integers that would lose precision.

If a nested holding identifies another instrument, `symbol` identifies the requested parent and `sourceSymbol` retains the holding’s identifier.
