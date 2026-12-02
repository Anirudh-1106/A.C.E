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


# Tool groups offered per request. A small local model chooses tools far more
# reliably from 6-10 relevant tools than from 30, and the prompt stays short.
# "core" (time, math, memory) is always offered.
_GROUPS: dict[str, re.Pattern[str]] = {
    "files": re.compile(
        r"\b(files?|folders?|director(y|ies)|documents?|downloads?|desktop|pdfs?|docx?|txt|csv|rename|move|copy|"
        r"organi[sz]e|tidy|sort|clean ?up|delete|trash|recycle|create (a )?(folder|file)|save (it )?(to|as)|undo|"
        r"[a-z]:\\|\.\w{2,4}\b)",
        re.IGNORECASE,
    ),
    "apps": re.compile(
        r"\b(open|launch|start|run|close|quit|exit|switch to|focus|bring up|window|windows|app|application|program|"
        r"notepad|calculator|paint|explorer|settings|spotify|chrome|edge|firefox|vs ?code|word|excel|powerpoint|teams|"
        r"discord|whatsapp|telegram|zoom|steam|vlc)\b",
        re.IGNORECASE,
    ),
    "keyboard": re.compile(r"\b(type|write .* into|press|shortcut|hotkey|keyboard|ctrl|alt\+|enter key)\b", re.IGNORECASE),
    "web": re.compile(
        r"\b(search|look ?up|google|web|internet|online|website|site|url|link|https?://|www\.|news|latest|today'?s|weather|"
        r"price|score|who is|what is the current|wikipedia|article|read (this|the) page)\b",
        re.IGNORECASE,
    ),
    "browser": re.compile(r"\b(browser|click|fill|form|sign up|log ?in|navigate|go to|book|add to cart|tab)\b", re.IGNORECASE),
}


def tool_groups(text: str) -> set[str]:
    groups = {"core"}
    for name, pat in _GROUPS.items():
        if pat.search(text):
            groups.add(name)
    if "browser" in groups:
        groups.add("web")
    return groups


def classify(text: str) -> IntentResult:
    if fact := extract_memory_command(text):
        return IntentResult(Intent.MEMORY_COMMAND, fact)
    if _CODE.search(text):
        return IntentResult(Intent.CODE)
    return IntentResult(Intent.GENERAL)
