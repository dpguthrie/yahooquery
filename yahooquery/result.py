"""Python results with lazy, independent DataFrame adapters."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import TYPE_CHECKING, Generic, Literal, Protocol, TypeVar

from .transport import ResponseError, YahooError, records

if TYPE_CHECKING:
    import pandas
    import polars
    import pyarrow

T = TypeVar("T")
Layout = Literal["long", "wide"]


class WideLayout(Protocol):
    schema: dict[str, type]

    def rows(self, rows: list[dict]) -> list[dict]: ...


def keyed_result(
    keys: list[str],
    results: Mapping[str, T | YahooError],
    key: str,
    schema: dict[str, type] | None = None,
) -> Result[dict[str, T]]:
    """Account for each requested key once, in caller order."""
    data: dict[str, T] = {}
    errors: dict[str, YahooError] = {}
    for name in keys:
        if name not in results:
            errors[name] = ResponseError(f"Yahoo omitted {name}")
            continue
        value = results[name]
        if isinstance(value, YahooError):
            errors[name] = value
        else:
            data[name] = value
    return Result(data, errors, key, schema or {}, _keys=tuple(keys))


def _column_type(values, expected):
    types = {type(v) for v in values if v is not None}
    if not types:
        return expected or object
    if int in types and any(
        type(v) is int and not -(2**63) <= v < 2**63 for v in values
    ):
        return object
    if expected is object:
        return object
    if types == {int, float} or (expected is float and types == {int}):
        # Float64 cannot represent every large integer. Preserve mixed values exactly.
        if any(isinstance(v, int) and abs(v) > 2**53 for v in values):
            return object
        return float
    return next(iter(types)) if len(types) == 1 else object


@dataclass(frozen=True, slots=True)
class Coverage:
    """Observed outcomes by normalized input key, in caller order."""

    requested: tuple[str, ...]
    with_data: tuple[str, ...]
    empty: tuple[str, ...]
    failed: tuple[str, ...]


@dataclass
class Result(Generic[T]):
    """Data and failures for a completed operation. Conversion never does I/O."""

    data: T
    errors: dict[str, YahooError] = field(default_factory=dict)
    _key: str | None = field(default=None, repr=False)
    _schema: dict[str, type] = field(default_factory=dict, repr=False)
    _wide: WideLayout | None = field(default=None, repr=False)
    _sections: dict[str, dict[str, type]] = field(default_factory=dict, repr=False)
    _keys: tuple[str, ...] = field(default=(), repr=False, compare=False)

    @property
    def coverage(self) -> Coverage | None:
        """Summarize keyed outcomes without I/O. Unkeyed results return None."""
        if self._key is None or not isinstance(self.data, Mapping):
            return None
        found, empty = [], []
        for key, value in self.data.items():
            if value is None or (not value and isinstance(value, list | dict)):
                empty.append(key)
            else:
                found.append(key)
        return Coverage(
            self._keys or (*self.data, *self.errors),
            tuple(found),
            tuple(empty),
            tuple(self.errors),
        )

    def to_records(
        self,
        section: str | None = None,
        *,
        layout: Layout = "long",
        allow_partial: bool = False,
    ) -> list[dict]:
        """Project a dotted path such as assetProfile.companyOfficers into rows."""
        self._check_conversion(section, layout, allow_partial)
        rows = [
            {self._key: key, **record} if self._key else record.copy()
            for key, record in self._project(section)
        ]
        return self._wide.rows(rows) if layout == "wide" and self._wide else rows

    def _check_conversion(self, section, layout, allow_partial) -> None:
        if self.errors and not allow_partial:
            raise YahooError(
                f"Missing results for {', '.join(self.errors)}. "
                "Inspect result.errors or pass allow_partial=True."
            ) from next(iter(self.errors.values()))
        if layout not in ("long", "wide"):
            raise ValueError("layout must be 'long' or 'wide'")
        if layout == "wide" and (self._wide is None or section is not None):
            raise ValueError(
                "Wide layout requires a financial result without a section"
            )

    def _project(self, section: str | None) -> Iterator[tuple[str | None, dict]]:
        items: Iterable[tuple[str | None, object]]
        if self._key is not None:
            if not isinstance(self.data, Mapping):
                raise ValueError("Keyed results require a mapping")
            items = self.data.items()
        else:
            items = [(None, self.data)]
        for key, item in items:
            value = item
            if section:
                for name in section.split("."):
                    if not isinstance(value, dict):
                        raise ValueError(f"Invalid section: {section}")
                    value = value.get(name)
                    if value is None:
                        break
            for record in records(value):
                if self._key and self._key in record:
                    child = record.copy()
                    original = child.pop(self._key)
                    if original != key:
                        child["sourceSymbol"] = original
                    yield key, child
                else:
                    yield key, record

    def _columns(self, section, layout, allow_partial, selected):
        # Keep references to the bars instead of copying a dict for each one.
        keys = []
        if layout == "wide":
            rows = self.to_records(section, layout=layout, allow_partial=allow_partial)
        else:
            self._check_conversion(section, layout, allow_partial)
            rows = []
            for key, row in self._project(section):
                keys.append(key)
                rows.append(row)
        schema: dict[str, type] = {self._key: str} if self._key else {}
        if section:
            schema.update(self._sections.get(section, {}))
        else:
            schema.update(
                self._wide.schema if layout == "wide" and self._wide else self._schema
            )
        if selected is not None:
            if (
                not isinstance(selected, list | tuple)
                or not selected
                or any(not isinstance(k, str) or not k for k in selected)
                or len(set(selected)) != len(selected)
            ):
                raise ValueError(
                    "columns must be a nonempty list or tuple of unique names"
                )
            columns = dict.fromkeys(selected)
            for name in columns:
                if name not in schema and not any(name in row for row in rows):
                    raise ValueError(f"Unknown column: {name}")
        else:
            columns = dict.fromkeys(schema)
            for row in rows:
                columns.update(row)
        for name in columns:
            values = (
                keys
                if name == self._key and layout == "long"
                else [row.get(name) for row in rows]
            )
            yield name, values, _column_type(values, schema.get(name))

    def to_pandas(
        self,
        section: str | None = None,
        *,
        columns: list[str] | tuple[str, ...] | None = None,
        layout: Layout = "long",
        allow_partial: bool = False,
    ) -> pandas.DataFrame:
        """Build a pandas table. Requires yahooquery[pandas]."""
        try:
            import pandas as pd
        except ImportError as exc:
            raise ImportError("Install yahooquery[pandas] to use to_pandas()") from exc

        types = {
            int: "Int64",
            float: "Float64",
            str: "string",
            bool: "boolean",
            datetime: "datetime64[ns, UTC]",
        }
        return pd.DataFrame(
            {
                name: pd.Series(values, dtype=types.get(kind, object))
                for name, values, kind in self._columns(
                    section, layout, allow_partial, columns
                )
            },
            copy=False,
        )

    def to_polars(
        self,
        section: str | None = None,
        *,
        columns: list[str] | tuple[str, ...] | None = None,
        layout: Layout = "long",
        allow_partial: bool = False,
    ) -> polars.DataFrame:
        """Build a Polars table directly. Requires yahooquery[polars]."""
        try:
            import polars as pl
        except ImportError as exc:
            raise ImportError("Install yahooquery[polars] to use to_polars()") from exc

        types: dict[type, type[pl.DataType] | pl.DataType] = {
            int: pl.Int64,
            float: pl.Float64,
            str: pl.String,
            bool: pl.Boolean,
            date: pl.Date,
            datetime: pl.Datetime(time_zone="UTC"),
        }
        return pl.DataFrame(
            [
                pl.Series(name, values, dtype=types.get(kind, pl.Object))
                for name, values, kind in self._columns(
                    section, layout, allow_partial, columns
                )
            ]
        )

    def to_arrow(
        self,
        section: str | None = None,
        *,
        columns: list[str] | tuple[str, ...] | None = None,
        layout: Layout = "long",
        allow_partial: bool = False,
    ) -> pyarrow.Table:
        """Build an Arrow table of scalar columns. Requires yahooquery[arrow]."""
        try:
            import pyarrow as pa
        except ImportError as exc:
            raise ImportError("Install yahooquery[arrow] to use to_arrow()") from exc

        types = {
            int: pa.int64(),
            float: pa.float64(),
            str: pa.string(),
            bool: pa.bool_(),
            date: pa.date32(),
            datetime: pa.timestamp("us", tz="UTC"),
        }
        arrays = {}
        for name, values, kind in self._columns(
            section, layout, allow_partial, columns
        ):
            if kind not in types and any(v is not None for v in values):
                raise ValueError(
                    f"Cannot safely represent {name!r} in Arrow. "
                    "Select scalar columns or use to_records()."
                )
            arrays[name] = pa.array(values, type=types.get(kind, pa.null()))
        return pa.table(arrays)
