"""Typed registry for Captain tools.

Tools are named callables with a small parameter schema. The registry checks
names and argument types, then returns the tool's ``ToolResult``. It does not
perform network I/O.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from voice_ai.tools.grounding import ToolResult


@dataclass(frozen=True, slots=True)
class ToolParameter:
    """One argument of a Captain tool."""

    name: str
    json_type: str
    description: str
    required: bool = False
    path: bool = False

    def __post_init__(self) -> None:
        if self.json_type not in {"string", "integer", "boolean"}:
            raise ValueError(f"unsupported json type: {self.json_type}")
        if self.path and self.json_type != "string":
            raise ValueError("path parameters are strings")


@dataclass(frozen=True, slots=True)
class Tool:
    """A deterministic Captain tool."""

    name: str
    description: str
    parameters: tuple[ToolParameter, ...]
    handler: Callable[..., ToolResult]

    def __post_init__(self) -> None:
        names = [item.name for item in self.parameters]
        if len(names) != len(set(names)):
            raise ValueError(f"duplicate parameters on {self.name}")
        if not self.name.isidentifier():
            raise ValueError(f"tool name must be an identifier: {self.name}")

    def schema(self) -> dict[str, Any]:
        """JSON-schema style catalog entry for this tool."""

        properties: dict[str, Any] = {}
        required: list[str] = []
        for param in self.parameters:
            properties[param.name] = {
                "type": param.json_type,
                "description": param.description,
            }
            if param.required:
                required.append(param.name)
        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        }

    def __call__(self, **kwargs: Any) -> ToolResult:
        arguments = _validate(self, kwargs)
        result = self.handler(**arguments)
        if not isinstance(result, ToolResult):
            raise TypeError(f"{self.name} did not return a ToolResult")
        if result.name != self.name:
            raise ValueError(f"{self.name} returned a result named {result.name}")
        return result


class ToolRegistry:
    """Ordered map of Captain tools."""

    def __init__(self, tools: Iterable[Tool] = ()) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if not isinstance(tool, Tool):
            raise TypeError("tool must be a Tool")
        if tool.name in self._tools:
            raise ValueError(f"duplicate tool: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        try:
            return self._tools[name]
        except KeyError:
            raise KeyError(name) from None

    def names(self) -> tuple[str, ...]:
        return tuple(self._tools)

    def catalog(self) -> tuple[dict[str, Any], ...]:
        return tuple(tool.schema() for tool in self._tools.values())

    def invoke(
        self,
        name: str,
        /,
        arguments: Mapping[str, Any] | None = None,
        **kwargs: Any,
    ) -> ToolResult:
        """Call ``name`` with a mapping or with keywords."""

        if arguments is not None and kwargs:
            raise TypeError("pass a mapping or keywords, not both")
        if arguments is None:
            payload = dict(kwargs)
        else:
            if not isinstance(arguments, Mapping):
                raise TypeError("arguments must be a mapping")
            payload = dict(arguments)
        return self.get(name)(**payload)

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name in self._tools

    def __iter__(self):
        return iter(self._tools)

    def __len__(self) -> int:
        return len(self._tools)


def _validate(tool: Tool, kwargs: Mapping[str, Any]) -> dict[str, Any]:
    known = {param.name: param for param in tool.parameters}
    unknown = sorted(set(kwargs) - set(known))
    if unknown:
        joined = ", ".join(unknown)
        raise TypeError(f"unknown arguments for {tool.name}: {joined}")
    arguments: dict[str, Any] = {}
    for name, param in known.items():
        if name not in kwargs:
            if param.required:
                raise TypeError(f"{tool.name} requires {name}")
            continue
        value = kwargs[name]
        _check_type(tool.name, param, value)
        arguments[name] = value
    return arguments


def _check_type(tool_name: str, param: ToolParameter, value: Any) -> None:
    if value is None:
        if param.required:
            raise TypeError(f"{tool_name} requires {param.name}")
        return
    if param.path:
        if not isinstance(value, (str, Path)):
            raise TypeError(f"{param.name} must be a path")
        return
    if param.json_type == "string":
        if not isinstance(value, str):
            raise TypeError(f"{param.name} must be a string")
        return
    if param.json_type == "boolean":
        if not isinstance(value, bool):
            raise TypeError(f"{param.name} must be a boolean")
        return
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{param.name} must be an integer")
