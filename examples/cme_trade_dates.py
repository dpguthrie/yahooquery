"""Run with uv run --extra calendars python examples/cme_trade_dates.py."""

import yahooquery as yq

if __name__ == "__main__":
    with yq.Client() as client:
        bars = client.history(["ES=F", "NQ=F"], period="5d", interval="1h")

    labeled = bars.with_trade_dates("CME Globex Equity", trade_calendar="CME_TradeDate")
    for row in labeled.to_records():
        if row["tradeDate"] and row["date"] != row["tradeDate"]:
            print(row["symbol"], row["timestamp"], row["date"], row["tradeDate"])
