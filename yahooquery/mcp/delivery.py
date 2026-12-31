"""Session-local delivery of validated and projected rows."""

import asyncio
import json
import secrets
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from urllib.parse import urlsplit

import anyio
from pydantic import AwareDatetime, BaseModel, Field

from .budget import LimitError
from .models import Artifact
from .settings import ServerSettings


@dataclass(frozen=True, slots=True)
class ResultPayload:
    content: bytes
    tool: str
    rows: int
    media_type: str = "application/json"


class ResultLink(BaseModel):
    uri: str
    expires_at: AwareDatetime | None = None


Publisher = Callable[[ResultPayload], Awaitable[ResultLink]]


class DeliveryOptions(BaseModel, extra="forbid", strict=True):
    page_size: int | None = Field(default=None, gt=0)
    delivery: Literal["artifact"] | None = None


class Continuation(BaseModel, extra="forbid", strict=True):
    """Read a previous result without querying Yahoo. Pass only next_cursor."""

    cursor: str = Field(pattern=r"^[A-Za-z0-9_-]{32}$")


def encode(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


@dataclass
class Snapshot:
    rows: list[bytes]
    errors: dict
    meta: dict
    expires: datetime
    pages: dict[str, tuple[int, int, str | None]] = field(default_factory=dict)
    path: Path | None = None
    timer: asyncio.TimerHandle | None = None
    size: int = 0

    def envelope(
        self, count: int, mode: str, cursor: str | None = None, **extra
    ) -> bytes:
        meta = dict(self.meta, delivery=mode, returned_rows=count, **extra)
        if meta.get("coverage_in_file"):
            meta.pop("missing", None)
            meta.pop("unsupported", None)
        if cursor:
            meta.update(
                next_cursor=cursor,
                next_offset=None,
                expires_at=self.expires.isoformat(),
            )
        meta["has_more"] = bool(cursor or meta.get("next_offset") is not None)
        return encode({"errors": self.errors, "meta": meta})[:-1] + b',"data":['

    def render(
        self, start: int, end: int, mode: str, cursor: str | None = None, **extra
    ) -> bytes:
        header = self.envelope(end - start, mode, cursor, **extra)
        return header + b",".join(self.rows[start:end]) + b"]}"

    def paginate(self, count: int, limit: int) -> str:
        """Check every row fits before issuing the first cursor."""
        self.pages.clear()
        cursor = first = secrets.token_urlsafe(24)
        start = 0
        length = len(self.rows)
        overhead = len(self.envelope(0, "page", cursor)) + 2
        last = len(self.envelope(0, "page")) + 2
        while start < length:
            end = start
            size = 0
            for index in range(start, min(start + count, length)):
                size += len(self.rows[index]) + (index > start)
                header = last if index + 1 == length else overhead
                if size + header + len(str(index + 1 - start)) - 1 > limit:
                    break
                end = index + 1
            if end == start:
                self.pages.clear()
                raise LimitError(
                    "Reply too large. Reduce fields, metrics or symbols, or use a file."
                )
            following = secrets.token_urlsafe(24) if end < length else None
            self.pages[cursor] = start, end, following
            if following is None:
                break
            cursor = following
            start = end
        return first

    def read(self, cursor: str) -> bytes:
        start, end, following = self.pages[cursor]
        return self.render(start, end, "page", following)


class Delivery:
    """Owned by one MCP lifespan. Never share pages between connections."""

    def __init__(self, settings: ServerSettings, publisher: Publisher | None):
        self.settings = settings
        self.publisher = publisher
        self.directory: TemporaryDirectory | None = None
        self.snapshots: OrderedDict[int, Snapshot] = OrderedDict()
        self.cursors: dict[str, Snapshot] = {}
        self.used = 0

    def discard(self, key: int) -> None:
        snapshot = self.snapshots.pop(key)
        self.used -= snapshot.size
        for token in snapshot.pages:
            self.cursors.pop(token, None)
        if snapshot.timer:
            snapshot.timer.cancel()
        if snapshot.path:
            snapshot.path.unlink(missing_ok=True)

    def close(self) -> None:
        for key in list(self.snapshots):
            self.discard(key)
        if self.directory:
            self.directory.cleanup()

    def retain(self, snapshot: Snapshot) -> None:
        while self.used + snapshot.size > self.settings.max_snapshot_bytes:
            self.discard(next(iter(self.snapshots)))
        key = id(snapshot)
        self.used += snapshot.size
        self.snapshots[key] = snapshot
        self.cursors.update(dict.fromkeys(snapshot.pages, snapshot))
        delay = (snapshot.expires - datetime.now(UTC)).total_seconds()
        snapshot.timer = asyncio.get_running_loop().call_later(delay, self.discard, key)

    def read(self, token: str) -> bytes:
        snapshot = self.cursors.get(token)
        if snapshot is None or snapshot.expires <= datetime.now(UTC):
            raise LimitError("Unknown or expired cursor. Run the original query again.")
        self.snapshots.move_to_end(id(snapshot))
        return snapshot.read(token)

    async def publish(self, snapshot: Snapshot, payload: ResultPayload) -> Artifact:
        path = None
        if self.publisher is not None:
            link = await self.publisher(payload)
            parsed = urlsplit(link.uri)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username is not None
                or (link.expires_at and link.expires_at <= datetime.now(UTC))
            ):
                raise ValueError("Expected a current HTTPS link")
        else:
            if not self.settings.local_results:
                raise LimitError("File delivery is disabled.")
            if self.directory is None:
                self.directory = TemporaryDirectory(
                    prefix="yahooquery-", dir=self.settings.result_dir
                )
            file = Path(self.directory.name) / (secrets.token_hex(16) + ".json")
            snapshot.path = file
            await anyio.to_thread.run_sync(file.write_bytes, payload.content)
            link = ResultLink(uri=file.as_uri(), expires_at=snapshot.expires)
            path = str(file)
        return Artifact(
            uri=link.uri,
            path=path,
            expires_at=link.expires_at,
            media_type=payload.media_type,
            bytes=len(payload.content),
            rows=payload.rows,
        )

    async def deliver(
        self, data: dict, options: DeliveryOptions, *, pageable: bool
    ) -> bytes:
        limits = self.settings
        rows = data["data"]
        meta = data["meta"]
        n = len(rows)
        if meta.get("page_rows") is None and meta.get("total_rows") is None:
            meta["total_rows"] = n
        snapshot = Snapshot(
            [],
            data["errors"],
            meta,
            datetime.now(UTC) + timedelta(seconds=limits.snapshot_ttl_seconds),
        )
        for row in rows:
            encoded = encode(row)
            snapshot.size += len(encoded)
            if snapshot.size > limits.max_result_bytes:
                raise LimitError("Result exceeds the storage limit. Narrow the query.")
            snapshot.rows.append(encoded)
        full = snapshot.render(0, n, "inline")
        snapshot.size = len(full)
        if snapshot.size > limits.max_result_bytes:
            raise LimitError("Result exceeds the storage limit. Narrow the query.")
        count = options.page_size or limits.max_inline_rows or n
        fits = n <= count and snapshot.size <= limits.max_inline_bytes
        if fits and not options.delivery:
            return full
        if not pageable or limits.overflow == "error":
            raise LimitError(
                "Reply too large. Reduce symbols, fields, limit or period."
            )
        publish = options.delivery or (
            not options.page_size and limits.overflow == "artifact"
        )
        cursor = None
        if not fits and n:
            try:
                cursor = snapshot.paginate(count, limits.max_inline_bytes)
            except LimitError:
                if not publish:
                    raise
        if publish:
            return await self.publish_or_page(snapshot, full, cursor, options)
        return self.first_page(snapshot, cursor)

    def first_page(self, snapshot: Snapshot, cursor: str | None) -> bytes:
        if not cursor:
            raise LimitError(
                "Result metadata exceeds the reply limit. Narrow the query."
            )
        self.retain(snapshot)
        return snapshot.read(cursor)

    async def publish_or_page(
        self,
        snapshot: Snapshot,
        full: bytes,
        cursor: str | None,
        options: DeliveryOptions,
    ) -> bytes:
        try:
            payload = ResultPayload(
                full, snapshot.meta["origin_tool"], len(snapshot.rows)
            )
            artifact = await self.publish(snapshot, payload)
            preview = self.preview(snapshot, artifact, cursor)
        except BaseException as exc:
            if snapshot.path:
                snapshot.path.unlink(missing_ok=True)
                snapshot.path = None
            if not isinstance(exc, Exception):
                raise
            if options.delivery or not cursor:
                raise LimitError(
                    "Publication failed. Narrow the query or request a page."
                ) from None
            snapshot.meta["warning"] = "Publication failed. Returning pages."
            cursor = snapshot.paginate(
                self.settings.max_inline_rows or len(snapshot.rows),
                self.settings.max_inline_bytes,
            )
            return self.first_page(snapshot, cursor)
        if snapshot.path or cursor:
            self.retain(snapshot)
        return preview

    def preview(
        self, snapshot: Snapshot, artifact: Artifact, cursor: str | None
    ) -> bytes:
        limits = self.settings
        count = min(
            len(snapshot.rows),
            limits.preview_rows,
            limits.max_inline_rows or limits.preview_rows,
        )
        for n in range(count, -1, -1):
            reply = snapshot.render(
                0,
                n,
                "artifact",
                cursor,
                preview_only=True,
                artifact=artifact.model_dump(mode="json", exclude_none=True),
            )
            if len(reply) <= limits.max_inline_bytes:
                return reply
        # A large statement can have more missing series than returned values.
        if any(snapshot.meta.get("missing", {}).values()) or snapshot.meta.get(
            "unsupported"
        ):
            reply = snapshot.render(
                0,
                0,
                "artifact",
                cursor,
                preview_only=True,
                coverage_in_file=True,
                warning="Check missing and unsupported series in the file.",
                artifact=artifact.model_dump(mode="json", exclude_none=True),
            )
            if len(reply) <= limits.max_inline_bytes:
                return reply
        raise LimitError("File details exceed the reply limit.")
