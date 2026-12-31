"""Use the same server limits for tool discovery and execution."""

from dataclasses import dataclass

from mcp import types
from pydantic import BaseModel, Field

from .budget import LimitError
from .delivery import Continuation, DeliveryOptions
from .settings import ServerSettings
from .tools import ALL_TOOLS, Financials, GetMetric, Request, Selection

NEXT = "get_result_page"


class Telemetry(BaseModel, extra="forbid", strict=True):
    intent: str = Field(
        min_length=1,
        max_length=500,
        description="Brief purpose of this tool call. Do not include sensitive data.",
    )


@dataclass(frozen=True)
class Operation:
    tool: type[Request]
    settings: ServerSettings
    publish: bool

    @property
    def builtin(self) -> bool:
        return self.tool in ALL_TOOLS.values()

    @property
    def pageable(self) -> bool:
        return self.settings.overflow != "error" and (
            self.tool.pageable or (self.builtin and self.tool != GetMetric)
        )

    def options(self, arguments: dict) -> DeliveryOptions:
        if self.pageable:
            supplied = {
                key: arguments.pop(key)
                for key in ("delivery", "page_size")
                if key in arguments
            }
            if None in supplied.values() or (
                "delivery" in supplied and not self.publish
            ):
                raise LimitError("Check available delivery options in the tool schema.")
            options = DeliveryOptions.model_validate(supplied)
            if options.delivery and options.page_size:
                raise LimitError(
                    "File delivery must be enabled and used without page_size."
                )
            limit = self.settings.max_inline_rows
            if limit and options.page_size and options.page_size > limit:
                raise LimitError("page_size exceeds the configured row limit.")
            return options
        return DeliveryOptions()

    def input_schema(self) -> dict:
        schema = self.tool.model_json_schema()
        props = schema["properties"]
        if "symbols" in props and self.builtin:
            props["symbols"]["maxItems"] = self.settings.max_symbols
        if self.tool == Financials:
            props["metrics"]["anyOf"][0]["maxItems"] = self.settings.max_metrics
        if issubclass(self.tool, Selection):
            props["fields"]["anyOf"][0]["items"]["enum"] = self.tool.choices()
        if self.pageable:
            if {"page_size", "delivery"}.intersection(props):
                raise ValueError("page_size and delivery are reserved for paged tools")
            props["page_size"] = {
                "type": "integer",
                "minimum": 1,
                "description": "Rows per reply. Follow meta.next_cursor.",
            }
            if self.settings.max_inline_rows:
                props["page_size"]["maximum"] = self.settings.max_inline_rows
            if self.publish:
                props["delivery"] = {
                    "type": "string",
                    "enum": ["artifact"],
                    "description": "Save result and preview. Omit page_size.",
                }
        return schema


def definitions(registry: dict[str, Operation], observe: bool) -> list[types.Tool]:
    tools = []
    pages = {}
    for name, op in registry.items():
        schema = op.input_schema()
        if observe:
            if "telemetry" in schema["properties"]:
                raise ValueError("telemetry is reserved when observations are enabled")
            schema["properties"]["telemetry"] = Telemetry.model_json_schema()
        output = op.tool.output.model_json_schema(mode="serialization")
        if op.pageable:
            pages[name] = output
        tools.append(
            types.Tool(
                name=name,
                description=op.tool.__doc__,
                input_schema=schema,
                output_schema=output,
                annotations=types.ToolAnnotations(
                    read_only_hint=not (op.publish and op.pageable),
                    destructive_hint=False,
                    open_world_hint=op.tool.open_world or (op.pageable and op.publish),
                ),
            )
        )
    if pages:
        if NEXT in registry:
            raise ValueError(f"{NEXT} is reserved when paging is enabled")
        tools.append(
            types.Tool(
                name=NEXT,
                description=Continuation.__doc__,
                input_schema=Continuation.model_json_schema(),
                output_schema=page_schema(pages),
                annotations=types.ToolAnnotations(
                    read_only_hint=True, destructive_hint=False, open_world_hint=False
                ),
            )
        )
    return tools


def page_schema(pages: dict[str, dict]) -> dict:
    definitions = {}
    variants = []
    for name, schema in pages.items():
        definitions.update(schema.get("$defs", {}))
        variants.append(
            {
                "properties": {
                    "data": schema["properties"]["data"],
                    "meta": {
                        "properties": {"origin_tool": {"const": name}},
                        "required": ["origin_tool"],
                    },
                }
            }
        )
    return {
        "type": "object",
        "$defs": definitions,
        "properties": {
            **next(iter(pages.values()))["properties"],
            "data": {"type": "array"},
        },
        "required": ["data", "errors", "meta"],
        "oneOf": variants,
    }
