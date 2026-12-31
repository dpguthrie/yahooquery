"""Shared input validation, projection and pagination for MCP operations."""

from __future__ import annotations

from functools import cache
from typing import Annotated, ClassVar, get_args

from pydantic import BaseModel, Field, StringConstraints

import yahooquery as yq
from yahooquery.data import symbol_names
from yahooquery.discovery import PAGE_SIZE

from .budget import LimitError, check_requests
from .models import Metadata, Output
from .settings import ServerSettings

Symbol = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, max_length=32, pattern=r"^[A-Za-z0-9^][A-Za-z0-9.^=_-]*$"
    ),
]
Metric = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9]{0,99}$")]
Price = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Region = Annotated[str, StringConstraints(pattern=r"^[a-z]{2}$")]
Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
MAX_OFFSET = 1000
Bound = Annotated[str, StringConstraints(max_length=48)] | int
Symbols = Annotated[list[Symbol], Field(min_length=1)]


class ArgumentError(ValueError):
    """A public correction for a validated tool argument."""


class Request(BaseModel, extra="forbid", strict=True):
    open_world: ClassVar[bool] = True
    output: ClassVar[type[Output]]
    invalid_input: ClassVar[str] = "Check ticker symbols against lookup_instruments."

    pageable: ClassVar[bool] = False

    def plan(self, settings: ServerSettings) -> None:
        """Reject invalid or excessive queries before network I/O."""

    def columns(self) -> list[str] | None:
        return None

    async def fetch(self, client: yq.AsyncClient) -> yq.Result:
        raise NotImplementedError

    def project(self, result: yq.Result, meta: Metadata) -> list[dict]:
        coverage = result.coverage
        if coverage is not None:
            meta.requested = list(coverage.requested)
            meta.with_data = list(coverage.with_data)
            meta.failed = list(coverage.failed)
            meta.empty = list(coverage.empty)
        return result.to_records(allow_partial=True)


class Selection(Request):
    identity: ClassVar[tuple[str, ...]]
    fields: list[Label] | None = Field(default=None, min_length=1)

    @classmethod
    @cache
    def properties(cls) -> dict:
        row = get_args(cls.output.model_fields["data"].annotation)[0]
        return row.model_json_schema(mode="serialization")["properties"]

    @classmethod
    def choices(cls) -> list[str]:
        return list(cls.properties())

    def columns(self) -> list[str] | None:
        if self.fields is None:
            return None
        if not set(self.fields) <= set(self.choices()):
            raise LimitError("Unknown field. Check fields in the tool schema.")
        return list(dict.fromkeys((*self.identity, *self.fields)))


class Page(Request):
    limit: int = Field(default=10, ge=1, le=PAGE_SIZE)
    offset: int = Field(default=0, ge=0, le=MAX_OFFSET)

    def project(self, result: yq.Result, meta: Metadata) -> list[dict]:
        rows = super().project(result, meta)
        meta.page_rows = len(rows)
        end = self.offset + self.limit
        if len(rows) == self.limit and end <= MAX_OFFSET:
            meta.next_offset = end
        return rows

    def local_page(self, rows: list[dict], meta: Metadata) -> list[dict]:
        meta.total_rows = len(rows)
        end = self.offset + self.limit
        if end < len(rows):
            meta.next_offset = end
        return rows[self.offset : end]


class SymbolQuery(Selection):
    symbols: Symbols
    identity: ClassVar[tuple[str, ...]] = ("symbol",)

    def plan(self, settings):
        check_requests(len(symbol_names(self.symbols)), settings)


class LocalPage(Page):
    open_world = False

    def project(self, result, meta):
        meta.source = "yahooquery"
        return self.local_page(result.data, meta)
