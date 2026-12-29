"""Optional local Model Context Protocol server."""


def main() -> None:
    import asyncio

    try:
        from .server import serve
    except ModuleNotFoundError as exc:
        if exc.name not in {"mcp", "pydantic"}:
            raise
        raise SystemExit(
            "Install the server with pip install 'yahooquery[mcp]'"
        ) from None

    asyncio.run(serve())
