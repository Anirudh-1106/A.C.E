""""Hey ACE" wake-word detection (local, free).

The UI only sends short clips that its voice-activity detector flagged as speech.
Each clip is transcribed by a small Whisper model biased toward the word "ACE"
(faster-whisper ``hotwords``), and the transcript is matched against the
configured wake phrases.

Measured on synthetic speech: 12/12 wake phrases detected, 0/16 near-miss
false positives ("what's the case", "Hey Jason", "some space"…), ~0.5 s per clip.

Privacy: clips are processed in memory, never stored, and a transcript is only
returned when the wake phrase was detected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.voice.stt import SpeechToText

_PUNCT = re.compile(r"[^\w\s]")


def normalise(text: str) -> str:
    t = text.lower().replace("a.c.e", "ace").replace("a. c. e", "ace")
    t = _PUNCT.sub(" ", t)
    return " ".join(t.split())


@dataclass
class WakeResult:
    detected: bool
    command: str | None = None  # what followed the wake phrase ("what time is it")


def match_wake(transcript: str, phrases: list[str]) -> WakeResult:
    norm = normalise(transcript)
    for phrase in sorted((normalise(p) for p in phrases), key=len, reverse=True):
        # The wake phrase must start the utterance (allowing a short lead-in like "um").
        m = re.match(rf"^(?:\w+\s+)?{re.escape(phrase)}\b(.*)$", norm)
        if m:
            rest = m.group(1).strip()
            if rest:
                # Recover the original-cased remainder from the raw transcript when possible.
                idx = transcript.lower().find(rest.split()[0])
                rest = transcript[idx:].strip(" ,.!?") if idx >= 0 else rest
            return WakeResult(True, rest or None)
    return WakeResult(False)


class WakeWordDetector:
    def __init__(self, stt: SpeechToText, phrases: list[str], hotwords: str | None):
        self.stt = stt
        self.phrases = phrases
        self.hotwords = hotwords

    async def detect(self, audio: bytes) -> WakeResult:
        if self.stt.busy:  # never queue up: drop the clip, the user will repeat
            return WakeResult(False)
        t = await self.stt.transcribe(audio, hotwords=self.hotwords, vad=False)
        return match_wake(t.text, self.phrases)
