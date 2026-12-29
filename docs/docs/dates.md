# Calendar dates and trading sessions

Each bar retains its UTC `timestamp` and `exchangeTimezone`. The `date` column is the calendar date of that timestamp in Yahoo's exchange time zone, with UTC used when the zone is absent. A Sunday evening intraday futures bar can have a Sunday date even when it belongs to a Monday trading session. Different timestamps can share a date. Use `symbol` and `timestamp` as the bar key. Repeated identical bars at window boundaries are merged. Conflicting bars at the same timestamp produce a symbol error.

## Intraday trade dates

Run `python -m pip install 'yahooquery[calendars]'` on Python 3.10 or later. This extra installs [pandas_market_calendars](https://pandas-market-calendars.readthedocs.io/en/latest/usage.html) and pandas. Install `yahooquery[calendars,polars]` for Polars output. Ordinary history and Polars conversion alone still work without pandas.

`history()` returns a `yq.HistoryResult`, a `yq.Result` with a local `with_trade_dates(calendar, *, trade_calendar=None)` method. It accepts names from `pandas_market_calendars.get_calendar_names()`. Choose a calendar that matches every instrument in the call. Fetch instruments with different schedules separately.

```python
import yahooquery as yq

with yq.Client() as client:
    stocks = client.history(["AAPL", "MSFT"], period="5d", interval="15m")
    futures = client.history(["ES=F", "NQ=F"], period="5d", interval="1h")

rows = stocks.with_trade_dates("NASDAQ").to_records()
labeled = futures.with_trade_dates("CME Globex Equity", trade_calendar="CME_TradeDate")
df = labeled.to_pandas()
```

- `calendar` defines session hours and labels. A Sunday evening futures bar normally belongs to Monday's session.
- `trade_calendar` optionally rolls each session label forward to the first eligible date on or after it. For CME equity futures, use both calendars as shown above. The hours calendar includes shortened holiday sessions. The trade calendar determines which business day receives those trades.
- The method checks where each UTC timestamp falls, including the open and excluding the close. A bar starting outside regular hours, during a scheduled break or in a listed interruption keeps its row and gets `tradeDate=None`. Check for nulls before grouping. A bar spanning a boundary is never split.
- The returned result keeps the original `timestamp`, exchange-local `date` and per-symbol errors. The original result stays unchanged. Daily and longer bars raise `ValueError` because a period label may represent many trades.
- With `yq.AsyncClient`, await `history()` first. Labeling is synchronous and performs no Yahoo requests. You can use the result after the client closes.

The installed calendar package supplies schedules and holiday rules. Yahooquery does not infer a calendar from a symbol or apply exchange-specific corrections. Check the exchange's notices for recent changes or unscheduled closures.
