"""Host-owned limits. Only the command-line entry point reads the environment."""

import os
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    model_validator,
)

Positive = Annotated[int, Field(strict=True, gt=0)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ToolNames = Annotated[tuple[Name, ...], Field(min_length=1)]


class ServerSettings(BaseModel):
    """Per-server tool selection, query, reply and storage limits."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    toolsets: ToolNames | None = None
    tools: ToolNames | None = None
    max_symbols: Positive = 20
    max_metrics: Positive = 32
    max_upstream_requests: Positive = 20
    max_history_bars: Positive = 50_000
    max_inline_rows: Positive | None = None
    max_inline_bytes: Positive = 65_536
    max_result_bytes: Positive = 8 * 1024**2
    max_snapshot_bytes: Positive = 16 * 1024**2
    snapshot_ttl_seconds: Positive = 300
    preview_rows: Positive = 5
    local_results: StrictBool = False
    result_dir: Path | None = None
    overflow: Literal["page", "artifact", "error"] = "page"

    @model_validator(mode="after")
    def check_settings(self) -> Self:
        if (
            not self.max_inline_bytes
            <= self.max_result_bytes
            <= self.max_snapshot_bytes
        ):
            raise ValueError("Require inline <= result <= snapshot byte limits")
        if self.result_dir is not None:
            if not self.result_dir.is_absolute():
                raise ValueError("result_dir must be an absolute path")
            if "local_results" in self.model_fields_set and not self.local_results:
                raise ValueError("result_dir conflicts with local_results=False")
            object.__setattr__(self, "local_results", True)
        if self.local_results and "overflow" not in self.model_fields_set:
            object.__setattr__(self, "overflow", "artifact")
        if self.local_results and self.overflow == "error":
            raise ValueError("Strict mode disables local storage")
        return self

    @classmethod
    def from_env(cls) -> Self:
        prefix = "YAHOOQUERY_MCP_"
        options: dict = {}
        for key, value in os.environ.items():
            if not key.startswith(prefix):
                continue
            name = key[len(prefix) :].lower()
            if name not in cls.model_fields:
                raise ValueError(f"Unknown server setting: {key}")
            if name == "local_results":
                if value.lower() not in {"true", "false", "1", "0"}:
                    raise ValueError(f"Expected true or false for {key}")
                options[name] = value.lower() in {"true", "1"}
            elif name in {"toolsets", "tools"}:
                options[name] = value.split(",")
            elif name in {"result_dir", "overflow"}:
                options[name] = value
            elif value.isdecimal():
                options[name] = int(value)
            else:
                raise ValueError(f"Expected a positive integer for {key}")
        return cls(**options)
