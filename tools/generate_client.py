"""Generate synchronous code from the native async implementations."""

import subprocess
import sys
from pathlib import Path

from unasync import Rule, unasync_files

REPLACEMENTS = {
    "async_wait_for_read": "wait_for_read",
    "aclosing": "closing",
    "AsyncGenerator": "Generator",
    "anext": "next",
    "AsyncClient": "Client",
    "AsyncSession": "Session",
    "AsyncTransport": "Transport",
    "AsyncConnection": "Connection",
    "AsyncEventHooks": "EventHooks",
    "AsyncFetch": "Fetch",
    "AsyncScheduler": "Scheduler",
    "async_endpoints": "endpoints",
    "async_transport": "_sync_transport",
}


def main():
    outputs = []
    for src, dst in (
        ("async_client", "client"),
        ("async_endpoints", "endpoints"),
        ("async_transport", "_sync_transport"),
    ):
        source = Path(f"yahooquery/{src}.py")
        target = Path(f"yahooquery/{dst}.py")
        rule = Rule(str(source), str(target), REPLACEMENTS)
        unasync_files([str(source)], [rule])
        header = (
            f"# Generated from {source.name} by make sync-client. Edit the source.\n"
        )
        target.write_text(header + target.read_text())
        outputs.append(str(target))
    subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--fix", *outputs], check=True
    )
    subprocess.run([sys.executable, "-m", "ruff", "format", *outputs], check=True)


if __name__ == "__main__":
    main()
