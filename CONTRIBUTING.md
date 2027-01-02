# Contributing to yahooquery

Report bugs in [GitHub Issues](https://github.com/dpguthrie/yahooquery/issues) with a minimal example and package versions. Remove credentials and cookies before sharing output.

Branch from `main` and install [uv](https://docs.astral.sh/uv/). Use Python 3.12 or newer for the documentation tools. Run `make install_dev` to install all extras. To enable optional local checks, run `uvx pre-commit install --hook-type pre-push`.

Include tests and documentation for public changes. Run `make test`, `make typecheck` and `make docs` before opening a pull request against `main`. Contributions use the [MIT license](LICENSE.txt).

## Working on both clients

Edit `yahooquery/async_client.py`, `async_endpoints.py` and `async_transport.py` for endpoint changes. Run `make sync-client` to regenerate `client.py`, `endpoints.py` and `_sync_transport.py` using the development dependency `unasync`. Include the generated files in your change. CI checks that regeneration leaves no diff.

For a new endpoint, put the Yahoo path, authentication policy and any paging in `async_endpoints.py`. Put response parsing in a pure function beside the relevant domain code. The public method in `async_client.py` should choose a collection strategy and a result shape. Use `_batch` when Yahoo accepts a group of symbols and `_collect` for independent requests. Give the parser a test that includes a malformed response and verify the outcome for unaffected symbols.

Keep parsing and validation independent of I/O. The clients use separate schedulers in `_concurrency.py` and session implementations in `transport.py`. Run `make test_with_warnings` to check both clients. Public network tests require `YAHOOQUERY_LIVE=1`.

## Live Yahoo checks

The read-only Live Yahoo checks workflow runs at 22:17 UTC. Monday through Saturday it checks quotes, daily bars, financial metrics and invalid symbols. Sunday and manual runs include the full live suite, including MCP. These checks run separately from pull requests and publishing.

Run the daily subset locally with `YAHOOQUERY_LIVE=1 uv run --locked --all-extras pytest -m live_smoke`. Use `-m live` for the full suite. If a run fails, check for throttling, consent or connectivity errors before treating it as a change to the data. Confirm a reproducible change locally and add a synthetic regression test. Keep session details out of logs.

## Checking a release build

Use a clean output directory for each build. The wheel checker copies the offline tests and the public guides to a temporary directory, installs the selected wheel there and verifies the installed module, metadata, type marker and optional imports.

```sh
make sync-client
uv lock --check
make lint
make typecheck
make test_with_warnings
uv run --locked --extra dev python docs/build.py
uv build --out-dir dist/check
python3 tools/check_wheel.py dist/check/*.whl --python 3.11
python3 tools/check_wheel.py dist/check/*.whl --python 3.11 --extras mcp
python3 tools/check_wheel.py dist/check/*.whl --python 3.11 --extras stream
python3 tools/check_wheel.py dist/check/*.whl --python 3.11 --extras calendars
python3 tools/check_wheel.py dist/check/*.whl --python 3.11 --extras polars
python3 tools/check_wheel.py dist/check/*.whl --python 3.11 --extras arrow
python3 tools/check_wheel.py dist/check/*.whl --python 3.12 --extras calendars,pandas,polars,mcp,stream,arrow
python3 tools/check_wheel.py dist/check/*.whl --python 3.13 --extras pandas
python3 tools/check_wheel.py dist/check/*.whl --python 3.14 --extras calendars,pandas,polars,mcp,stream,arrow
python3 tools/check_wheel.py dist/check/*.whl --python 3.15
python3 tools/check_wheel.py dist/check/*.whl --python 3.15 --extras calendars,pandas,polars,mcp,stream,arrow
```

Run `YAHOOQUERY_LIVE=1 uv run --all-extras pytest -W error` separately for public Yahoo checks. Run `uv run --all-extras python tools/benchmark_history.py` for the synthetic [history benchmark](docs/docs/benchmarks.md). The publish workflow runs on a published GitHub release with a tag matching the package version, optionally prefixed by `v`.

## Reproduce the 3.13 benchmarks

Run on Linux or macOS. Use one Python and dependency environment for both
versions. The benchmark starts a new process per sample and reports the median
of three samples. The first column confirms which version was imported.

```bash
set -eu
uv sync --locked --all-extras --python 3.12
baseline=$(mktemp -d)
git archive v3.12.1 yahooquery | tar -x -C "$baseline"
for source in "$baseline" "$PWD"; do
  PYTHONPATH="$source" .venv/bin/python tools/benchmark_performance.py \
    --sizes 10 100 1000 --modes quotes validate history pandas polars
  PYTHONPATH="$source" .venv/bin/python tools/benchmark_performance.py \
    --sizes 1 8 --modes balance
done
.venv/bin/python tools/benchmark_performance.py
.venv/bin/python tools/benchmark_performance.py --sizes 1 8 --modes repeat cache overlap shared balance
.venv/bin/python tools/benchmark_performance.py --sizes 100 --modes repeat cache
```

Compare request counts and output checks before timing. Look at first and
total time together for incremental exports. Peak memory includes interpreter,
imports and input data, even for conversion-only timings. Report both the
benefit and the added cost against the same workload. See the
[measurements](docs/docs/benchmarks.md) for the fixture and trade-offs.
The Performance workflow posts results to the run summary weekly and on
manual runs. Its separate live step makes two public history calls.

## Live history comparison

Run this Bash snippet from the repository root to compare the [live history timings](docs/docs/benchmarks.md). It makes public Yahoo requests in separate processes with shared dependency versions. The 2.4.1 source comes from git history. Use a full clone if the commit is missing.

```bash
set -eu
work=$(mktemp -d)
git archive c67551c6982301158c90d001ac3d480907fea43d yahooquery | tar -x -C "$work"
uv venv --python 3.12 "$work/venv"
python="$work/venv/bin/python"
uv pip install --python "$python" pandas==2.3.3 curl-cffi==0.18.0 \
  beautifulsoup4 requests-futures tqdm lxml tzdata
export YAHOOQUERY_LIVE=1 TZ=UTC
for order in 'legacy sync async' 'sync async legacy' 'async legacy sync'; do
  for count in 1 5; do
    for mode in $order; do
      src=$PWD
      if [ "$mode" = legacy ]; then src=$work; fi
      PYTHONPATH="$src" "$python" tools/benchmark_live.py "$mode" "$count"
      sleep 0.5
    done
  done
done
```

Each JSON line reports first and repeat times, shape and a digest of the sorted symbol, date and close values. Check that row counts and `close_digest` agree for each symbol count before comparing medians. The script checks repeat values within a run. Yahoo can revise historical data. Network timings are unsuitable as a CI threshold.

## MCP tools

Keep optional imports inside `yahooquery/mcp`. Use the public `yq.AsyncClient` for data. Define bounded inputs and explicit output fields, document each tool in `docs/docs/guide/mcp.md` and test discovery, errors and structured results in `tests/mcp`. Run `uv run --locked --all-extras pytest -W error tests/mcp`. The stdio transport reserves stdout for protocol messages.

## Publishing documentation

Use `import yahooquery as yq` in examples. Qualify public names such as `yq.Client`, `yq.AsyncClient` and `yq.YahooError` so readers can tell which package provides them.

Edit the Markdown under `docs/docs`. Run `uv run --locked --extra dev python docs/build.py` from a full Git checkout. To check links and the version selector locally, serve `docs/site` with `python3 -m http.server --directory docs/site 8000` and open `http://localhost:8000/latest/`.

Keep method descriptions, return shapes and argument guidance in `docs/reference.yml`. The build reads signatures, defaults, literal choices, screen names and metric IDs from the package. Add a focused example in `docs/hooks.py` when a method needs specific inputs. Run the strict build after changing public methods. Missing method descriptions, missing argument descriptions and invalid example calls fail the build.

Edit `yahooquery/metrics.csv` to update the financial request catalog, offline
discovery, MCP and documentation together. Match Yahoo's public statement
layouts by ID and record the display unit in `unit`. For each layout (N, B, I, V), record the immediate parent using its
Python metric name, `Top level` for a root or `Section / …` for a heading.
Leave absent placements blank. Valuation metrics have no statement placement.
The catalog tests check names, IDs and parent chains offline. Verify any arithmetic examples
against the linked filing separately from the display groups.

The build produces one Pages artifact. Material reads `versions.json` to switch between minor releases. Each version has its own search, sitemap, Markdown and agent index. Keep a full Git history and release tags in CI. For 3.x and later, the build uses the last stable `vMAJOR.MINOR.PATCH` tag on this branch for each older minor release. An isolated Python process loads the tagged package and its documentation hooks. The 2.x archive uses saved output from `v2.4.1` without executing the notebook. Unversioned Ticker links keep their heading fragments.

The site root and `latest/` open the current minor release. The Docs workflow builds on pushes to `main` and after Publish succeeds. Pages deployment waits for the package version’s tag on `main`. Verify that the GitHub tag, wheel and PyPI versions agree and test installation in a fresh environment.

## Maintain custom screens

Edit `yahooquery/screen_fields.csv` and run `make sync-screens` to update the
typed attributes. The docs and MCP discovery read the same catalog. Keep
`provider_sortable` separate from the verified `sortable` flag. Test opposing
thresholds and inspect returned values, ordering and empty results before
enabling a filter. Review the existing scheduled live checks for changed
metadata. The employee count has a different record key from the advertised
column. Use synthetic provider fixtures in pull requests.

Run the focused public checks with
`YAHOOQUERY_LIVE=1 uv run --all-extras pytest tests/test_live.py -k screen`.
