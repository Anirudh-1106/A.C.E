"""Wake-word detection ("Ace", "Hey Ace", "Hi Ace", "Hello Ace", …), local and free.

The UI only sends short clips that its voice-activity detector flagged as speech.
A small Whisper model biased toward the name (faster-whisper ``hotwords``)
transcribes each clip, and the transcript is accepted when the utterance
*addresses* ACE: the name is the first word, optionally after a greeting and/or
a filler. Requiring the start of the utterance is what keeps "they ace the test"
or "the ace of spades" from triggering.

When a request follows the name in the same breath ("Ace, what time is it?"),
the clip is re-transcribed with the main, more accurate STT model so the
command is not limited by the small spotting model.

Privacy: clips are processed in memory and never stored. Logs contain only
timing and the yes/no result, plus transcripts when ACE_WAKE_DEBUG=1.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from app.core.logging import get_logger
from app.voice.stt import SpeechToText

log = get_logger("voice.wake")

GREETINGS = {"hey", "hi", "hello", "okay", "ok", "yo", "hiya", "heya", "oi",
             # common mis-transcriptions of the greetings (measured with tools/wake_eval.py)
             "high", "hai", "hay", "hallo", "hullo", "helo", "hii", "heyy"}
# How Whisper mishears "Ace" right after a greeting. Accepted ONLY after a greeting:
# "Hi A's" / "Hey Ease" are near-certainly ACE, while "as"/"race" stay excluded
# ("Hey, as I said…", "Hi, race you there") to keep false triggers at zero.
NAME_AFTER_GREETING = {"aces", "ase", "aes", "ays", "eis", "ice", "ease"}
_GLUED = re.compile(r"^(?:hey|hi|hai|high|hello|okay)(?:ace|ais|ase|aes|ays)$")
FILLERS = {"um", "uh", "er", "erm", "oh", "so", "well", "ah", "hmm"}
_PUNCT = re.compile(r"[^\w\s]")


def normalise(text: str) -> str:
    t = text.lower()
    t = re.sub(r"\ba\.\s*c\.\s*e\.?", " ace ", t)  # "A.C.E." -> ace
    t = _PUNCT.sub(" ", t)
    return " ".join(t.split())


@dataclass
class WakeResult:
    detected: bool
    command: str | None = None  # what followed the name ("what time is it")


def match_wake(transcript: str, names: list[str]) -> WakeResult:
    toks = normalise(transcript).split()
    name_set = {normalise(n) for n in names}
    # Note: "A's" becomes ["a", "s"] after normalise() (handled after a greeting below).
    i = 0
    while i < len(toks) and i < 2 and toks[i] in FILLERS:
        i += 1
    greeted = False
    if i < len(toks) and toks[i] in GREETINGS:
        i, greeted = i + 1, True
        if i < len(toks) and toks[i] == "there":  # "hey there ace"
            i += 1
    elif toks[i : i + 2] == ["a", "low"]:  # "Hello" heard as "a low"
        i, greeted = i + 2, True
    elif i < len(toks) and _GLUED.match(toks[i]):  # "hiais"
        i, greeted, toks = i + 1, True, toks[: i] + ["ace"] + toks[i + 1 :]
        i -= 1
    if i >= len(toks):
        return WakeResult(False)
    j = None
    if toks[i] in name_set or toks[i] == "aces":
        j = i + 1
    elif toks[i : i + 3] == ["a", "c", "e"]:  # spelled out
        j = i + 3
    elif greeted and toks[i : i + 2] == ["a", "s"]:  # "Hi A's"
        j = i + 2
    elif greeted and toks[i] in NAME_AFTER_GREETING:
        j = i + 1
    if j is None:
        return WakeResult(False)
    rest = toks[j:]
    if not rest:
        return WakeResult(True, None)
    # Recover the original wording after the name (case and punctuation preserved when possible).
    tail = " ".join(rest)
    k = transcript.lower().rfind(rest[0], 0, len(transcript) - len(tail) + len(rest[0]) + 8)
    candidate = transcript[k:].strip(" ,.!?") if k >= 0 else ""
    command = candidate if candidate and normalise(candidate) == tail else tail
    return WakeResult(True, command or None)


class WakeWordDetector:
    def __init__(
        self,
        stt: SpeechToText,
        names: list[str],
        hotwords: str | None,
        command_stt: SpeechToText | None = None,
        debug: bool = False,
    ):
        self.stt = stt
        self.names = names
        self.hotwords = hotwords
        self.command_stt = command_stt
        self.debug = debug

    async def detect(self, audio: bytes) -> WakeResult:
        if self.stt.busy:  # never queue up; the client counts this as a dropped clip
            return WakeResult(False)
        t0 = time.perf_counter()
        t = await self.stt.transcribe(audio, hotwords=self.hotwords, vad=False)
        result = match_wake(t.text, self.names)
        if result.detected and result.command and self.command_stt is not None:
            # Accurate pass for the actual request.
            full = await self.command_stt.transcribe(audio, hotwords=self.hotwords, vad=True)
            better = match_wake(full.text, self.names)
            if better.detected and better.command:
                result = better
        ctx = {"detected": result.detected, "has_command": bool(result.command), "clip_s": t.duration_s,
               "ms": int((time.perf_counter() - t0) * 1000)}
        if self.debug:
            ctx["transcript"] = t.text
        log.info("wake clip", extra={"ctx": ctx})
        return result
