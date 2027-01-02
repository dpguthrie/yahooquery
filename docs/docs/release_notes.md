# Release Notes

3.13.0
------

- Process history incrementally with [`iter_history()`](guide/history.md#process-large-portfolios) on both clients.
- Run independent quote, validation and single-symbol financial batches concurrently within the worker limit.
- Opt into in-flight request sharing and time-limited, client-local reuse with [`MemoryCache`](guide/configuration.md#reuse-requests).
- Select columns during pandas and Polars conversion or use [`to_arrow()`](guide/frames.md#apache-arrow) with the optional `arrow` extra.
- See [performance measurements and trade-offs](benchmarks.md).

3.12.1
------

- Recover [empty futures charts](guide/history.md#short-futures-windows) for short daily and intraday windows in both clients and MCP. Returned bars and actions keep the original bounds.
- Start rolling 30-day minute requests at the first minute inside Yahoo's retention window. Explicit timestamps stay unchanged.
- Report a response error when Yahoo returns price values without timestamps.

3.12.0
------

- [Build a custom screen](guide/screening.md) with typed Python expressions on either client. Existing tuple queries keep their quote rows.
- [Discover fields](api/screen-fields.md), periods, units, operators and sort options offline. Inspect `ScreenResult.verified_symbols` and `unverified` before using the results.
- [Use MCP filters](guide/mcp.md#screen_instruments) with `select`. The default server adds `get_screen_fields` and `get_screen_values`. For the old positional field list, set `legacy=true` on `get_screen_fields`.

3.11.0
------

- [Choose MCP toolsets](guide/mcp-settings.md#choose-tools) or individual tools. Existing launchers keep the same nine tools. Enable `all` for the complete catalog.
- [Explore company data](guide/mcp.md#optional-tools), earnings and event calendars, filings, market data, ownership, top fund holdings, options and futures. Search the enabled columns and saved screens offline.
- Request additional quote fields explicitly. Compare yield units, check warnings about missing reported values and use suggested metric names when a lookup fails.
- Sort equity screens by `dayvolume` or `intradaymarketcap` in both Python clients and MCP. The MCP server flags skipped rows and preserves Yahoo's paging offsets.
- [Measure tool use](guide/mcp-observability/index.md) with agent intent, feedback and an optional [Braintrust walkthrough](guide/mcp-braintrust.md).

3.10.0
------

- Inspect requested, populated, empty and failed keys with [result.coverage](errors.md#check-coverage) on both Python clients.
- Select MCP history dates, intervals, adjustments, events and fields. Request financial statements, search scoped catalogs and use nested screen filters.
- Retrieve large results with [get_result_page](guide/mcp.md#get_result_page) without refetching Yahoo data. [Configure query and reply limits](guide/mcp-settings.md), opt into temporary JSON files or supply an application publisher.
- Observe delivery mode, counts, response size and error category. MCP hosts that allowlist tools should include get_result_page to use continuations.

3.9.0
-----

- Look up Yahoo's [statement layout for each symbol](api/financial_templates.md) with `Client` or `AsyncClient`.
- [Explore financial metrics offline](guide/discovery.md#inspect-a-financial-metric). Filter `financial_metrics()` by template, inspect units, aliases and frequencies with `metric_info()`, and navigate groups with `metric_parents()` and `metric_children()`.
- Use [MCP financial discovery](guide/mcp.md#get_financial_templates) to find a symbol's template, search by layout and inspect a metric before fetching values.
- Statement requests retain full coverage by default. Yahoo can return [metrics outside a symbol's layout](guide/filings.md#check-the-layout-for-a-symbol).

3.8.1
-----

- Fix historical price and corporate action timestamps before 1970 on Windows (issue #375).

3.8.0
-----

- Extend the optional MCP server with application-owned tools and client configuration without forking the package.
- Opt into tool observations with timing, outcomes and optional agent intent. The default server exports no telemetry.
- Learn to collect agent feedback, investigate recurring problems and evaluate changes in the MCP improvement guide.

3.7.0
-----

- Install yahooquery[stream] to receive price updates with the async stream_quotes() context manager.
- Add or remove symbols while reading. On a dropped connection, the stream retries within its budget and restores active subscriptions.
- Each update carries a symbol, price, UTC timestamp and optional exchange and currency. No streaming dependencies are required for ordinary requests.

3.6.0
-----

- Run history.diagnostics() to inspect missing closes, inconsistent price ranges and unusually large moves without changing the data.
- When requesting one option expiration, treat contracts with an absent or mismatched expiration as a symbol error.

3.5.0
-----

- Find eligible financial metrics by frequency and inspect missing and unsupported series separately from symbol errors.
- Filter equities by exchange, sector, industry, market capitalization and trading volume. Inspect field types, units and operators offline.
- Use the same frequency and equity filters through the optional MCP server.

3.4.1
-----

- Exclude bars at or after the requested end, including current prices appended to historical data.
- Filter daily and longer bars by exchange date when you supply dates without times. Intraday dates and naive datetimes use UTC.
- Filter corporate actions by their reported time when available, including actions in partial weeks and months.

3.4.0
-----

- Explore financial metrics, screeners, summary modules and core quote fields offline.
- Search for financial metric names by keyword, alias or Yahoo ID in Python and MCP.
- Reduce work when converting chart data into daily bars and matching corporate actions.

3.3.0
-----

- Install yahooquery[mcp] to run a local, read-only Model Context Protocol server over stdio.
- Look up instruments, retrieve quotes and daily price history, compare financial metrics and screen by region and price.
- Receive structured rows, per-symbol errors and paging metadata. The Python client has no new required dependencies.

3.2.0
-----

- Require Python 3.11 or later. Python 3.9 and 3.10 users can keep yahooquery 3.1.0.
- Configure client-owned proxies, headers, timeout pairs and environment defaults on both clients. Pass trust_env=False to opt out.
- Space requests with max_requests_per_second and control the retry delay ceiling with max_retry_wait.
- Observe requests, responses, retries, rate limits and HTTP failures with synchronous or asynchronous event hooks.

3.1.0
-----

- Run custom equity, ETF and mutual fund screens with nested filters. Existing saved screens still use screeners().
- Look up instruments by asset type, resolve ISINs to candidate listings and request fuzzy matches or report listings in search().
- Explore sectors, industries, analyst ratings, regional market summaries and current trading hours.
- Filter earnings by ticker and economic releases by country.
- Request share counts over time, futures chains and option expiration dates. Select GAAP or non-GAAP earnings estimates and history.
- Compare prices with history.prices(), read chart metadata and inspect individual events with history.actions(). When several events of the same kind share a bar, its scalar value is null and the individual events remain available.
- Use the same methods on Client and AsyncClient. No new dependencies are required.

3.0.0
-----

- Select corporate actions with history(events=...) or pass None for prices only.
- Reuse synchronous worker connections across calls on the same client.
- Keep Yahoo display values available through summary(formatted=True).
- Add Python 3.15 installation checks and a generated API reference.
- Replace Ticker, Research and Screener with a session-scoped Client.
- Add AsyncClient with native asyncio HTTP, bounded concurrency and cancellation.
- Add multi-symbol Results and independent optional pandas and Polars extras.
- Add company, fund and statement shortcuts alongside summary and financials.
- Use current Yahoo field IDs and preserve reported and restated values in long and wide tables.
- Match batch responses by symbol and reject conflicting quotes, invalid flags and contradictory financial periods.
- Use the exchange-local calendar date of each chart timestamp and preserve the original UTC timestamp.
- Add optional intraday trade dates through pandas_market_calendars.
- Reject mismatched instrument identifiers and malformed option and quote fields.
- Retry timeouts and transient HTTP failures with a shared rate-limit cooldown.
- Expose explicit statement signatures and preserve nullable table columns.
- Support public research listings, paginated screens and explicit date bounds.
- Require a caller-authorized session for subscriber endpoints.
- See [the migration guide](guide/migration.md) for breaking changes.


2.4.0
-----
## Update
- Update to use uv for packaging and publishing
- Folder, file structure
- `validate_symbols` method now returns a tuple of valid and invalid symbols

## Add
- `curl_cffi` to dependencies instead of `requests` for session management

2.3.7
-----
## Add
- Logic for handling setting up a session when a consent screen is encountered.  This is primarily seen in European countries
  and should allow for the continued use of this package.
- Keyword argument, `setup_url`, to the base `_YahooFinance` class that allows a user to override the url used in setting up the session.  As a default
  the Yahoo Finance home page is used (https://finance.yahoo.com).  You can also create an environment variable, `YF_SETUP_URL` that will be used if set.
  Example usage:
  ```python
  import yahooquery as yq

  t = yq.Ticker('aapl', setup_url='https://finance.yahoo.com/quote/AAPL')
  ```

## Remove
- Webdriver manager is no longer used internally.  Selenium Manager is now fully included with selenium `4.10.0`, so this package is no longer needed.

2.3.6
-----
## Fix
- Use the previously instantiated session within the `Ticker` class (that may also contain proxies, other important session info) to retrieve both cookies and a crumb

2.3.5
-----
## Fix
- Fix bad assignment to crumb when using username/password for premium access

2.3.4
-----
## Update
- Use a different url to try and obtain cookies (fc.yahoo.com no longer works)
- Refactor how a session is initialized
- Use the country as a way to make the request to obtain cookies be more location specific

2.3.3
-----
## Update
- Try and obtain cookies and a crumb during `Ticker` initialization so they can be used in further requests.

2.3.2
-----
## Update
- Update quote summary endpoint from v10 to v6.  The v10 endpoint currently requires a crumb as a query parameter, which is not something this library does not currently support.

## Fix
- Bug related to retrieving screen IDs with a number

2.3.1
-----
## Fix
- Fixes for history method

2.3.0
-----
## Added
- `dividend_history` method that returns historical dividends paid for a given symbol(s)

## Fixed
- `history` method has been refactored pretty heavily with the help of @maread99 (Thank you!).  Timezone info is now included in the `date` column.  Also, a dataframe will always be returned regardless of bad symbols existing.  Previously, a dictionary was returned with the json response for the bad symbol(s) and dataframes for successful responses.

2.2.15
------
- Updated the data available from the cash flow statement

2.2.14
------
- Updated the financials dataframes (cash_flow, income_statement, balance_sheet, all_financial_data,
  get_financial_data) to include another column titled "currencyCode".  This will identify the currency
  used in the financial statement.

2.2.13
------
- Fix bug related to dividends and stock splits.  The merge statement to combine the pandas dataframes
  was using a left join instead of an outer join, which caused stock splits to drop.

2.2.11
------
- Fix bug with async requests and :code:`symbols` as a query parameter

2.2.9
-----
- Fix internal method :code:`_format_data` in the :code:`_YahooFinance` class to account for dates held in lists
- Use flit to publish package to pypi.  Additionally, make selenium an optional package to install through :code:`pip install yahooquery[premium]`

## 2.2.8

- `Ticker`, `Screener`, and `Research` classes now accept the keyword argument `progress`.  If set to `True`, a progress bar will be displayed when downloading data.  The default value is `False`.
- Add a `search` function.  This allows you to query Yahoo Finance for anything.  Search for a company via cusip, ISIN number, name, etc.  The function returns a dictionary containing most relevant quotes and news items.  You can also provide an argument `first_quote` that returns only the most relevant quote from the query.
- Add a `currency_converter` function.  This will retrieve the current conversion rate between two specified currencies as well as historical rates over a specified period.
- Fix bug related to converting financials (income statement, balance sheet, cash flow) to dataframe.

## 2.2.7

- Fix bug related to ticker symbols with "&"
- Add functionality to retrieve most recent 30 days of one minute interval data
- Add Taiwan to the COUNTRIES dictionary

## 2.2.6

- Allow premium subscribers to set environment variables for their Yahoo login credentials,
  specifically `YF_USERNAME` and `YF_PASSWORD`
- Fix bug when validating symbols.  If too many symbols are passed, the URL that's constructed
  becomes too long and a 414 error occurs
- Fix bug related to login via Selenium
- Enable `country` argument in miscellaneous functions
- Add argument, `adj_ohlc`, to `history` method that allows user to adjust OHLC data based on adjusted close

## 2.2.5

- Add more data accessors for the `Ticker` class:  `quotes`,
  `corporate_events`, `all_financial_data`, `get_financial_data`,
  `corporate_guidance`, `p_all_financial_data`, and `p_get_financial_data`
- Financials methods now include optional argument to include / exclude the trailing
  tweleve month (TTM) data.
- The `history` method on the `Ticker` class now accepts an optional argument
  to adjust the timezone (`adj_timezone`) to the ticker's timezone. It defaults
  to `True`.
- Further documentation of acceptable keyword arguments to the `Ticker` class.
- `Ticker.news` is now a method.  It accepts two arguments:  `count` - 
  number of items to return; `start` - start date to begin retrieving news items from
- Bug fixes:  `Ticker.history` method no longer returns extra rows when retrieving
  intraday data.

## 2.2.4

- Increase the number of items available through the `income_statement`,
  `cash_flow`, `p_income_statement`, and `p_cash_flow` methods
  on the `Ticker` class.
- Update how the session is initialized; specifically, include a timeout in the
  requests that are made, include a hook for bad status codes, and mount the
  adapter / retry to https requests

## 2.2.3

- Add `valuation_measures` as a property to the `Ticker` class.
  Additionally, for Yahoo Finance premium subscribers, they can access the
  `p_valuation_measures` and supply either `a`, `q`, or
  `m` (annual, quarterly, monthly).  The data returned with these can
  be seen in the `Statistics` tab through the Yahoo Finance front-end.


## 2.2.2

- Fix bug in retrieving cash flow / income statement data.  Most recent month was 
  combining with TTM. A new column was created in the dataframe called 'periodType'.
  Annual data will be shown as '12M', quarterly data will be shown as '3M', and
  trailing 12 month data will be shown as 'TTM'.

## 2.2.1

- Fix timestamp conversion in the `_format_data` method of the `_YahooFinance` class

## 2.2.0

- New Research class that allows a user with a premium subscription to retrieve
  research reports and trade ideas from Yahoo Finance.  List of trade ideas
  through Yahoo Finance can be seen at: https://finance.yahoo.com/research/trade-ideas.
  Research reports can be seen at https://finance.yahoo.com/research.

## 2.1.0

- New Screener class that allows a user to retrieve predefined Yahoo
  Finance lists.  Some of these lists include most active, day gainers,
  day losers, cryptocurrencies, and sectors / industries

## 2.0.0

- Have Ticker class inherit from a base class, defined in base.py as
  `_YahooFinance`.  The base class contains the order of operations to
  retrieve data (construct parameters, construct URLs, validate response,
  and format the data).
- Yahoo login functionality, which allows a user to retrieve Premium data if they are a subscriber

  - All available financials data (income_statement, balance_sheet, cash_flow)
  - Company 360 (innovation score, significant developments, supply chain,
    hiring statistics, and company outlook)
  - Premium portal (research reports, trade ideas, technical events, value analyzer,
    and company snapshots)
  - Technical events
  - Value analyzer (High-level value analysis)
  - Value analyzer Drilldown (Detailed information about a symbol(s) value)
  - Research reports
  - Trade ideas

- New (free) data!

  - `news`
  - `page_views`
  - `recommendations`
  - `technical_insights`
  - `validation`

- Change several properties and methods (get_endpoints -> get_modules,
  all_endpoints -> all_modules)

## 1.1.3

- Fix bug related to symbols that have characters that need to be url
  encoded (^)

## 1.1.2

- Allow for user to use a string as a list of symbols to pass to Ticker class.
  For example, previous version would require user to pass
  `['fb', 'msft', 'goog']` to retrieve those three symbols.  Now, the user
  can pass `'fb msft goog'` or `'fb,msft,goog'`.
- Allow user to pass string, as well as list, to `get_endpoints` method.  For
  example, `['assetProfile', 'balanceSheetHistory']` is equivalent to
  `'assetProfile balanceSheetHistory'`.

## 1.1.1

- Fill NA values from history dataframe.  Event data (dividends and splits)
  will be filled with zeros.  Other columns (high, low, open, close,
  volume, adjclose) will be filled with prior day's data.
- Fill NA values from options dataframe.  Missing values are replaced with zero

## 1.1.0

- Entire library makes asynchronous requests (missing piece was the
  option_chain method).

## 1.0.15

- Missing required library requests-futures in setup.py file

## 1.0.14

- Add asynchronous requests with the requests-futures library
- Add "events" to the history dataframe (dividends and splits)

## 1.0.13

- Add `adjclose` column to dataframe returned from `yahooquery.Ticker.history`

## 1.0.12

- Changed private Ticker variables (_ENDPOINTS, _PERIODS, and _INTERVALS)
  to public
- Updated README for new multiple endpoint methods as well as a comparison
  to yfinance
- Forced dictionary return when formatted = False.

## 1.0.11

- Bug fix related to accessing the multiple endpoint methods
  (get_endpoints, all_endpoints).  Error would occur during
  formatting, specifically for the earningsTrend endpoint
- Bug fix related to passing one endpoint to the get_endpoints
  method.

## 1.0.10
-
- Added docstrings to each property / method
- Changed get_multiple_endpoints method to get_endpoints
- Added all known endpoints into Ticker class.  Missing
  endpoints were earnings, earnings_trend, and index_trend

## 1.0.9

- Removed combine_dataframes kwarg.  This is just the default behavior now.
- Removed ticker column in history method.  `symbol` is now part of
  a MultiIndex in the returned DataFrame

## 1.0.8

- Updated option_chain method for bugs as well as MultiIndex indexing
  to allow the user an easier way to make cross-sections of the
  resulting data.

## 1.0.7

- Made the symbols argument to the `Ticker` class a required argument
- Fixed bug related to the `fund_category_holdings` property.
- Fixed bug related to the `history` method.
- Added tests and initial attempt at Travis CI

## 1.0.6

- Added frequency arguments to `balance_sheet`, `cash_flow`, and
  `income_statement` methods.  They will default to annual, but can
  return quarterly statements with "q" or "Q" arguments.
- Added a `calendar_events` property to the `Ticker` class.
  Shows next earnings date, previous dividend date, and other metrics.

## 1.0.5

- Fixed bug related to formatting empty lists

## 1.0.4

- Add `fund_performance` property to the `Ticker` class.  Shows
  historical fund performance as well as category performance.
