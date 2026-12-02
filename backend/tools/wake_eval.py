"""Wake-word evaluation harness (developer tool).

Builds a synthetic corpus with several free Piper voices: wake phrases, tricky
non-wake sentences and pure-noise clips, each clean and with background noise.
It then runs Whisper configurations over the corpus and reports detection rate
and false-trigger rate for a phrase matcher. Transcripts are cached per config,
so matcher changes re-evaluate instantly.

    python -m tools.wake_eval                # all configs
    python -m tools.wake_eval tiny.en:ACE    # one config (model:hotwords, "-" = none)

Synthetic voices are a proxy: real voices and rooms differ. Use this for
relative comparisons and regression checks, not as an absolute accuracy figure.
"""

from __future__ import annotations

import io
import json
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
VOICES = ROOT / "data" / "eval_voices"
CACHE = ROOT / "data" / "eval_corpus"
RATE = 16000

POSITIVE = [
    "Ace.", "Ace!", "Ace?", "Hey Ace.", "Hi Ace.", "Hello Ace.", "Okay Ace.",
    "Ace, what time is it?", "Hey Ace, open my notes.", "Hello Ace, how are you?",
    "Hi Ace, what's the weather like?", "Ace, remind me to study.",
]
NEGATIVE = [
    "Hey, what's the case?", "I need some space.", "The race starts at noon.", "Hey Jason, come here.",
    "In any case it's fine.", "She has a nice face.", "Pass me the vase please.", "Hello, how are you?",
    "Hi there, nice to meet you.", "Okay, let's go.", "That's the base model.", "I ate eight apples.",
    "Is this the place?", "Hey, it's me again.", "Play some music.", "Let me think about it.",
]
NOISE_KINDS = ["white", "brown", "hum", "clicks"]
CONFIGS = ["tiny.en:ACE", "tiny.en:-", "base.en:ACE", "base.en:-"]


def _resample(x: np.ndarray, src: int, dst: int = RATE) -> np.ndarray:
    n = int(len(x) * dst / src)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def _wav_bytes(x: np.ndarray) -> bytes:
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    return b.getvalue()


def _noise(kind: str, n: int, rng: np.random.Generator) -> np.ndarray:
    if kind == "white":
        return rng.normal(0, 1, n)
    if kind == "brown":
        x = np.cumsum(rng.normal(0, 1, n))
        return x - np.convolve(x, np.ones(400) / 400, mode="same")
    if kind == "hum":
        t = np.arange(n) / RATE
        return np.sin(2 * np.pi * 50 * t) + 0.5 * np.sin(2 * np.pi * 100 * t)
    x = np.zeros(n)  # keyboard-like clicks
    for i in rng.integers(0, n - 200, 25):
        x[i : i + 120] += rng.normal(0, 1, 120) * np.exp(-np.arange(120) / 20)
    return x


def _mix(speech: np.ndarray, snr_db: float | None, rng: np.random.Generator) -> np.ndarray:
    pad = np.zeros(int(0.45 * RATE), np.float32)  # pre-roll / trailing silence like the VAD segmenter
    x = np.concatenate([pad, speech, pad[: int(0.3 * RATE)]])
    if snr_db is None:
        return x + rng.normal(0, 0.0015, len(x)).astype(np.float32)
    n = _noise("brown" if rng.random() < 0.5 else "white", len(x), rng)
    p_s = np.mean(speech**2) + 1e-9
    n = n / (np.sqrt(np.mean(n**2)) + 1e-9) * np.sqrt(p_s / 10 ** (snr_db / 10))
    return (x + n).astype(np.float32)


def build_corpus() -> list[dict]:
    manifest = CACHE / "manifest.json"
    if manifest.exists():
        return json.loads(manifest.read_text())
    from piper import PiperVoice, SynthesisConfig

    CACHE.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    items: list[dict] = []
    for vpath in sorted(VOICES.glob("*.onnx")):
        voice = PiperVoice.load(vpath)
        for label, texts in (("pos", POSITIVE), ("neg", NEGATIVE)):
            for text in texts:
                for speed in (0.95, 1.2):
                    b = io.BytesIO()
                    with wave.open(b, "wb") as w:
                        voice.synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=1 / speed))
                    b.seek(0)
                    with wave.open(b) as r:
                        sr = r.getframerate()
                        pcm = np.frombuffer(r.readframes(r.getnframes()), np.int16).astype(np.float32) / 32768
                    speech = _resample(pcm, sr) * rng.uniform(0.5, 1.0)
                    for snr in (None, 12.0):
                        name = f"{vpath.stem}_{label}_{len(items)}.wav"
                        (CACHE / name).write_bytes(_wav_bytes(_mix(speech, snr, rng)))
                        items.append({"file": name, "label": label, "text": text, "voice": vpath.stem, "speed": speed, "snr": snr})
    for kind in NOISE_KINDS:  # non-speech that still passes a VAD (worst case for hallucination)
        for i in range(6):
            n = _noise(kind, int(RATE * rng.uniform(0.8, 2.5)), rng)
            x = (n / (np.max(np.abs(n)) + 1e-9) * rng.uniform(0.1, 0.5)).astype(np.float32)
            name = f"noise_{kind}_{i}.wav"
            (CACHE / name).write_bytes(_wav_bytes(x))
            items.append({"file": name, "label": "noise", "text": "", "voice": kind, "speed": 1, "snr": None})
    manifest.write_text(json.dumps(items, indent=1))
    return items


def transcribe_all(items: list[dict], config: str) -> dict[str, str]:
    out_path = CACHE / f"transcripts_{config.replace(':', '_').replace('.', '')}.json"
    if out_path.exists():
        return json.loads(out_path.read_text())
    from faster_whisper import WhisperModel

    model_name, hot = config.split(":")
    model = WhisperModel(model_name, device="cpu", compute_type="int8", download_root=str(ROOT / "data" / "models" / "whisper"))
    res: dict[str, str] = {}
    t0 = time.perf_counter()
    for it in items:
        segs, _ = model.transcribe(
            str(CACHE / it["file"]), language="en", beam_size=1, vad_filter=False, condition_on_previous_text=False,
            hotwords=None if hot == "-" else hot, without_timestamps=True,
        )
        res[it["file"]] = " ".join(s.text.strip() for s in segs).strip()
    dt = (time.perf_counter() - t0) / len(items)
    res["__ms_per_clip__"] = str(round(dt * 1000))
    out_path.write_text(json.dumps(res, indent=1))
    return res


def evaluate(items: list[dict], transcripts: dict[str, str], matcher) -> dict:
    stats = {"pos": [0, 0], "neg": [0, 0], "noise": [0, 0], "cmd_ok": [0, 0]}
    misses, false_hits = [], []
    for it in items:
        r = matcher(transcripts[it["file"]])
        s = stats[it["label"]]
        s[1] += 1
        if r.detected:
            s[0] += 1
        if it["label"] == "pos" and not r.detected:
            misses.append((it["text"], transcripts[it["file"]], it["voice"], it["snr"]))
        if it["label"] != "pos" and r.detected:
            false_hits.append((it["text"] or it["voice"], transcripts[it["file"]]))
        if it["label"] == "pos" and "," in it["text"]:
            stats["cmd_ok"][1] += 1
            if r.detected and r.command:
                stats["cmd_ok"][0] += 1
    return {
        "detect": f"{stats['pos'][0]}/{stats['pos'][1]} ({100 * stats['pos'][0] / stats['pos'][1]:.1f}%)",
        "false_speech": f"{stats['neg'][0]}/{stats['neg'][1]}",
        "false_noise": f"{stats['noise'][0]}/{stats['noise'][1]}",
        "command_extracted": f"{stats['cmd_ok'][0]}/{stats['cmd_ok'][1]}",
        "ms_per_clip": transcripts.get("__ms_per_clip__"),
        "misses": misses,
        "false_hits": false_hits,
    }


def main() -> None:
    sys.path.insert(0, str(ROOT / "backend"))
    from app.core.config import Settings
    from app.voice.wake import match_wake

    phrases = Settings(_env_file=None).wake_names
    items = build_corpus()
    print(f"corpus: {len(items)} clips")
    configs = sys.argv[1:] or CONFIGS
    for cfg in configs:
        tr = transcribe_all(items, cfg)
        rep = evaluate(items, tr, lambda t: match_wake(t, phrases))
        print(f"\n== {cfg}: detect {rep['detect']} | false speech {rep['false_speech']} | false noise {rep['false_noise']} "
              f"| commands {rep['command_extracted']} | {rep['ms_per_clip']} ms/clip")
        for m in rep["misses"][:12]:
            print("   miss:", m)
        for f in rep["false_hits"][:8]:
            print("   FALSE:", f)


if __name__ == "__main__":
    main()
