"""Tool registry: registration, schemas for the model, validated execution.

New capabilities are added by registering tools. The orchestrator never changes."""

from __future__ import annotations

import json
from typing import Any

import anyio
from pydantic import ValidationError

from app.core.logging import get_logger
from app.tools.base import Tool, ToolResult
from app.tools.context import ToolContext

log = get_logger("tools")

MAX_RESULT_CHARS = 6000


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' already registered")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def specs(self, enabled: set[str] | None = None, groups: set[str] | None = None) -> list[dict[str, Any]]:
        return [
            t.spec()
            for t in self._tools.values()
            if (enabled is None or t.name in enabled) and (groups is None or t.group in groups)
        ]

    def parse_args(self, tool: Tool, raw: dict[str, Any] | str | None):
        """Validate model-supplied arguments. Raises ValueError with a model-readable message."""
        if isinstance(raw, str):
            try:
                raw = json.loads(raw or "{}")
            except json.JSONDecodeError as e:
                raise ValueError(f"arguments are not valid JSON: {e.msg}") from e
        try:
            return tool.args_model.model_validate(raw or {})
        except ValidationError as e:
            errs = "; ".join(f"{'.'.join(map(str, x['loc'])) or 'args'}: {x['msg']}" for x in e.errors()[:5])
            raise ValueError(f"invalid arguments - {errs}") from e

    async def execute(self, tool: Tool, args, ctx: ToolContext, timeout_s: float) -> ToolResult:
        try:
            with anyio.fail_after(timeout_s):
                result = await tool.handler(args, ctx)
        except TimeoutError:
            return ToolResult.fail(f"{tool.name} timed out after {timeout_s:.0f}s")
        except Exception as e:  # noqa: BLE001 - a tool bug must never crash the agent loop
            log.exception("tool %s crashed", tool.name)
            return ToolResult.fail(f"{tool.name} failed: {type(e).__name__}: {str(e)[:200]}")
        if len(result.content) > MAX_RESULT_CHARS:
            result.content = result.content[:MAX_RESULT_CHARS] + "\n…[truncated]"
        return result
