"""Run installed-wheel tests in a fresh environment outside the checkout."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = """
import importlib.metadata as metadata
import importlib.util
from pathlib import Path
import sys

import yahooquery

assert 'site-packages' in Path(yahooquery.__file__).parts
assert metadata.version('yahooquery') == yahooquery.__version__
assert Path(yahooquery.__file__).with_name('py.typed').is_file()
extras = set(sys.argv[1].split(','))
if 'calendars' in extras:
    extras.add('pandas')
modules = {'calendars': 'pandas_market_calendars', 'arrow': 'pyarrow'}
for engine in ('pandas', 'polars', 'calendars', 'mcp', 'arrow'):
    module = modules.get(engine, engine)
    assert module not in sys.modules
    assert (importlib.util.find_spec(module) is not None) == (engine in extras), module
assert 'websockets' not in sys.modules and 'google.protobuf' not in sys.modules
if "stream" in extras:
    assert yahooquery.stream_quotes("AAPL") is not None
else:
    try:
        yahooquery.stream_quotes("AAPL")
    except ImportError as exc:
        assert "yahooquery[stream]" in str(exc)
    else:
        raise AssertionError("Unexpected streaming dependencies")
import shutil
import subprocess
command = shutil.which("yahooquery-mcp")
assert command
if "mcp" not in extras:
    result = subprocess.run([command], capture_output=True, text=True, timeout=10)
    assert result.returncode and 'yahooquery[mcp]' in result.stderr
    assert not result.stdout
import pytest
raise SystemExit(pytest.main(['-q', '-W', 'error', 'tests']))
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--extras", default="")
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args()
    extras = f"[{args.extras}]" if args.extras else ""
    package = f"yahooquery{extras} @ {args.wheel.resolve().as_uri()}"
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder)
        shutil.copytree(
            ROOT / "tests", temp / "tests", ignore=shutil.ignore_patterns("__pycache__")
        )
        docs = Path("docs/docs")
        shutil.copytree(ROOT / docs, temp / docs)
        subprocess.run(
            [
                "uv",
                "run",
                "--isolated",
                "--no-project",
                "--python",
                args.python,
                "--with",
                package,
                "--with",
                "pytest>=8.3",
                "python",
                "-I",
                "-c",
                CHECK,
                args.extras,
            ],
            cwd=temp,
            env={**os.environ, "YAHOOQUERY_LIVE": "0"},
            check=True,
        )


if __name__ == "__main__":
    main()
