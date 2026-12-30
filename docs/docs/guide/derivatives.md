# Explore futures and option contracts

Find available contract symbols or option expirations before requesting
contract-level data. Options and futures are different instruments from the
underlying security; verify symbol, market and timestamp before comparisons.

## Select an option expiration

```python
import yahooquery as yq

with yq.Client() as client:
    expirations = client.option_expirations("AAPL")
    dates = expirations.data.get("AAPL", [])
    if dates:
        selected = dates[0]["expiration"]
        contracts = client.options("AAPL", expiration=selected)
        print(contracts.to_records(allow_partial=True)[:5])
    else:
        print(expirations.errors)
```

The expiration is an exact UTC instant. With `options("AAPL")`, all available
expirations are requested, which can return a much larger result. When selecting
one expiration, a missing or mismatched contract expiration is treated as a
symbol error rather than accepting a different contract. Verify contract
identity, strike, expiration, option type and quote availability. Check
[option expirations](../api/option_expirations.md) and
[options](../api/options.md) for full result shapes.

## Find futures contracts

```python
with yq.Client() as client:
    chain = client.futures_chain("CL=F")
    contracts = chain.to_records(allow_partial=True)
    symbols = [row["contractSymbol"] for row in contracts if row.get("contractSymbol")]
    if symbols:
        snapshots = client.quotes(symbols[:3])
        print(snapshots.to_records(allow_partial=True))
```

A futures chain contains Yahoo's available contract symbols and expiration
information. Do not treat a continuous symbol or its price series as an
individual expiring contract. Use [historical data](history.md) for individual
recognized symbols, and [trading sessions](../dates.md) to label overnight bars.

These routes retrieve market information; they do not place trades.
