# Convert results to pandas, Polars or Apache Arrow

Choose the engine you need. Run `uv add 'yahooquery[pandas]'`, `uv add 'yahooquery[polars]'` or `uv add 'yahooquery[arrow]'`. Combine extras as needed, for example `python -m pip install 'yahooquery[pandas,polars]'`. The base package provides `to_records()`, which returns a list of dictionaries.

## Get a table directly

```python
import yahooquery as yq

with yq.Client() as client:
    df = client.history(["AAPL", "MSFT"]).to_polars(columns=["symbol", "date", "close"])

print(df.head())
```

Pass the same `columns` argument to `to_pandas()` or `to_arrow()`. This selects columns during conversion. Yahoo still sends the original data. Column names must be distinct and present in the schema or data. Unknown names raise `ValueError`. Include `symbol` to preserve identity. Both DataFrame engines use ordinary columns. To recreate a pandas index, use `df.set_index(["symbol", "timestamp"])` on the pandas frame. Intraday bars can share a date.

## Convert one response several ways

The following example uses both extras. Conversion works after the session closes and sends no requests. By default it raises `yq.YahooError` if any symbol failed. Inspect failures before choosing `allow_partial=True`.

```python
import yahooquery as yq

with yq.Client() as client:
    bars = client.history(["AAPL", "MSFT"], period="1mo")

for symbol, error in bars.errors.items():
    print(symbol, error)

records = bars.to_records(allow_partial=True)
pandas_frame = bars.to_pandas(allow_partial=True)
polars_frame = bars.to_polars(allow_partial=True)
assert len(records) == len(pandas_frame) == polars_frame.height
```

## Select a nested section

Pass a dotted path to select one object or repeated list under each symbol. Missing or null sections produce no rows. In pandas and Polars, unselected nested values remain objects.

```python
import yahooquery as yq

with yq.Client() as client:
    companies = client.summary(["AAPL", "MSFT"], ["price", "assetProfile"])

officers = companies.to_pandas("assetProfile.companyOfficers")
prices = companies.to_pandas("price")
print(officers.head())
```

For financial results, [choose a long or wide layout](financials.md). A wide layout and a dotted path cannot be combined.

## Understand empty columns and data types

Declared columns survive empty results. For example, an empty validation table still has `symbol` and `valid`. Dynamic columns such as individual financial metrics appear when Yahoo supplies observations. The pandas and Polars adapters preserve extra fields and use Python objects for mixed values or integers that would lose precision.

If a nested holding identifies another instrument, `symbol` identifies the requested parent and `sourceSymbol` retains the holding’s identifier.

## Apache Arrow

Install with `uv add 'yahooquery[arrow]'`. No pandas or Polars installation is required. Use a table directly in an Arrow pipeline or write it to Parquet.

```python
import pyarrow.parquet as pq
import yahooquery as yq

with yq.Client() as client:
    bars = client.history(["MSFT", "AAPL"], period="1y")

table = bars.to_arrow(columns=["symbol", "timestamp", "close", "volume"])
pq.write_table(table, "prices.parquet")
```

`to_arrow()` accepts the same `section`, `layout`, `columns` and `allow_partial` options as both DataFrame conversions. It builds an in-memory table from Python values. It allocates Arrow buffers and preserves nulls, dates, UTC timestamps at microsecond resolution, booleans, strings, signed 64-bit integers and double-precision prices.

Choose a dotted section or select just the scalar columns for nested results. A mixed column that would lose precision, a nested object or an integer outside the supported range raises `ValueError`. Use `to_records()` to preserve arbitrary Python values. See [conversion timings](../benchmarks.md).
