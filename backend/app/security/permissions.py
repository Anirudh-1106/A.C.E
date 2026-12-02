"""Permission manager: decides whether a requested tool call may run.

Policy (SECURITY.md):
  * automation paused            -> DENY everything
  * tool disabled by the user    -> DENY
  * category 1 (read-only)       -> ALLOW
  * category 2 (reversible)      -> ALLOW, unless the tool always confirms or the run
                                    is tainted by untrusted content -> CONFIRM
  * category 3 (sensitive)       -> CONFIRM
  * category 4 (destructive)     -> DENY unless explicitly enabled in settings, then CONFIRM

The decision depends only on trusted state (tool metadata, user settings, taint
flag), never on text produced by the model or retrieved content.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.events import EventBus
from app.memory.models import AppState, ToolPermission
from app.tools.base import DESTRUCTIVE, READ_ONLY, REVERSIBLE, SENSITIVE, Tool


class Decision(str, Enum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    DENY = "deny"


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    reason: str


PAUSED_KEY = "automation_paused"


class PermissionManager:
    def __init__(self, sessionmaker: async_sessionmaker, events: EventBus, *, allow_destructive: bool = False):
        self.sessionmaker = sessionmaker
        self.events = events
        self.allow_destructive = allow_destructive
        self._disabled: set[str] = set()
        self.paused = False

    async def load(self) -> None:
        async with self.sessionmaker() as s:
            rows = (await s.execute(select(ToolPermission))).scalars()
            self._disabled = {r.tool for r in rows if not r.enabled}
            st = await s.get(AppState, PAUSED_KEY)
            self.paused = st is not None and st.value == "1"

    def is_enabled(self, tool_name: str) -> bool:
        return tool_name not in self._disabled

    async def set_enabled(self, tool_name: str, enabled: bool) -> None:
        async with self.sessionmaker() as s:
            row = await s.get(ToolPermission, tool_name)
            if row is None:
                s.add(ToolPermission(tool=tool_name, enabled=enabled))
            else:
                row.enabled = enabled
            await s.commit()
        (self._disabled.discard if enabled else self._disabled.add)(tool_name)
        self.events.publish("permissions.changed", tool=tool_name, enabled=enabled)

    async def set_paused(self, paused: bool) -> None:
        async with self.sessionmaker() as s:
            row = await s.get(AppState, PAUSED_KEY)
            if row is None:
                s.add(AppState(key=PAUSED_KEY, value="1" if paused else "0"))
            else:
                row.value = "1" if paused else "0"
            await s.commit()
        self.paused = paused
        self.events.publish("automation.paused", paused=paused)

    def evaluate(self, tool: Tool, *, tainted: bool, args=None) -> Verdict:
        risk = tool.effective_risk(args)
        if self.paused:
            return Verdict(Decision.DENY, "automation is paused by the user")
        if not self.is_enabled(tool.name):
            return Verdict(Decision.DENY, f"the user has disabled the '{tool.name}' tool")
        if risk == READ_ONLY:
            return Verdict(Decision.ALLOW, "read-only")
        if risk == REVERSIBLE:
            if tool.always_confirm:
                return Verdict(Decision.CONFIRM, "requires approval")
            if tainted:
                return Verdict(Decision.CONFIRM, "untrusted content is in context")
            return Verdict(Decision.ALLOW, "reversible")
        if risk == SENSITIVE:
            return Verdict(Decision.CONFIRM, "sensitive action" if risk == tool.risk else "large or sensitive change")
        if risk == DESTRUCTIVE:
            if not self.allow_destructive:
                return Verdict(Decision.DENY, "destructive actions are disabled")
            return Verdict(Decision.CONFIRM, "destructive action")
        return Verdict(Decision.DENY, "unknown risk category")
