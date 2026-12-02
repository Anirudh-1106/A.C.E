"""Tool contracts.

A tool is a typed, risk-classified capability the brain may *request*. Execution
always goes through ToolRegistry.execute(), which validates arguments, applies a
timeout and converts every failure into a ToolResult. The permission manager
decides beforehand whether the call may run at all.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

if TYPE_CHECKING:
    from app.tools.context import ToolContext

# Risk categories, see SECURITY.md
READ_ONLY = 1
REVERSIBLE = 2
SENSITIVE = 3
DESTRUCTIVE = 4

RISK_LABELS = {READ_ONLY: "read-only", REVERSIBLE: "reversible", SENSITIVE: "sensitive", DESTRUCTIVE: "destructive"}


@dataclass
class ToolResult:
    ok: bool
    content: str  # what the model sees
    data: dict[str, Any] = field(default_factory=dict)  # structured, for the UI
    # True when content came from outside the user's control (web pages, files,
    # other people's emails, past transcripts). This taints the run.
    untrusted: bool = False

    @classmethod
    def fail(cls, message: str) -> ToolResult:
        return cls(ok=False, content=message)


Handler = Callable[[BaseModel, "ToolContext"], Awaitable[ToolResult]]


@dataclass
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Handler
    risk: int = READ_ONLY
    # Always ask the user, whatever the category (e.g. writing personal memory).
    always_confirm: bool = False
    # Short human description of a pending call, shown on the approval card.
    summarize: Callable[[BaseModel], str] | None = None
    # Tool group, offered to the model only when the request is about it (see brain/intent.py).
    group: str = "core"
    # Argument-dependent risk: may RAISE the category for a specific call
    # (e.g. moving many files). Never lowers it.
    escalate: Callable[[BaseModel], int] | None = None

    def effective_risk(self, args: BaseModel | None) -> int:
        if args is None or self.escalate is None:
            return self.risk
        try:
            return max(self.risk, int(self.escalate(args)))
        except Exception:  # noqa: BLE001 - a broken escalator must fail safe
            return max(self.risk, SENSITIVE)

    def spec(self) -> dict[str, Any]:
        """OpenAI/Ollama function-calling schema."""
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        for prop in schema.get("properties", {}).values():
            prop.pop("title", None)
        schema.setdefault("properties", {})
        schema.setdefault("type", "object")
        return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": schema}}

    def describe_call(self, args: BaseModel) -> str:
        if self.summarize:
            try:
                return self.summarize(args)
            except Exception:  # noqa: BLE001
                pass
        return f"{self.name}({args.model_dump_json()})"
