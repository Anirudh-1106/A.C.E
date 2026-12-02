"""Fast, deterministic intent recognition.

Runs before any model call and costs nothing. Intents that can be handled
reliably without an LLM (explicit memory commands) are handled here. The rest
is used to route to the best model. Choosing *which* tool to use is left to the
model's function calling, always behind the permission manager.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Intent(str, Enum):
    MEMORY_COMMAND = "memory_command"
    CODE = "code"
    GENERAL = "general"


@dataclass(frozen=True)
class IntentResult:
    intent: Intent
    memory_fact: str | None = None


_REMEMBER = re.compile(
    r"^\s*(?:(?:hey\s+)?ace[\s,:]+)?(?:please\s+)?(?:remember|note|memori[sz]e)\s+(?:that\s+)?(?P<fact>.{3,})$",
    re.IGNORECASE | re.DOTALL,
)
_CODE = re.compile(
    r"```|\b(code|coding|function|class|bug|debug|stack ?trace|exception|compile|refactor|regex|sql|python|javascript|"
    r"typescript|java|c\+\+|rust|golang|html|css|react|api endpoint|unit test|git)\b",
    re.IGNORECASE,
)


def extract_memory_command(text: str) -> str | None:
    m = _REMEMBER.match(text)
    if not m:
        return None
    fact = m.group("fact").strip().rstrip(".!").strip()
    # "remember what I said?" is a question; "remember nothing / this" is not a fact.
    if len(fact) < 3 or fact.endswith("?") or len(fact.split()) < 2:
        return None
    return fact[:1000]


def classify(text: str) -> IntentResult:
    if fact := extract_memory_command(text):
        return IntentResult(Intent.MEMORY_COMMAND, fact)
    if _CODE.search(text):
        return IntentResult(Intent.CODE)
    return IntentResult(Intent.GENERAL)
