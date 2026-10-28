"""Opt-in local smoke check with actual cached ASR/MT models and synthetic speech."""

import json
import time
from pathlib import Path

from meeting_scribe.audio import read_wav, resample
from meeting_scribe.web import CaptionEngine, Settings

root = Path(__file__).resolve().parents[1]
rate, audio = read_wav(root / "outputs" / "english-smoke.wav")
audio = resample(audio, rate, 16000)
engine = CaptionEngine(Settings(model="small"))
loaded = time.monotonic()
engine.prepare()
load_seconds = time.monotonic() - loaded
started = time.monotonic()
source = engine.transcribe(audio, "neural networks, attention mechanism, Transformer")
asr_seconds = time.monotonic() - started
started = time.monotonic()
translation = engine.translate(source)
assert "attention" in source.lower(), source
assert "neural" in source.lower() or "networks" in source.lower(), source
assert any("\u4e00" <= c <= "\u9fff" for c in translation), translation
report = {"input": "Windows SAPI synthetic English, not a real lecture",
          "audio_seconds": round(len(audio) / 16000, 2),
          "model": "small / CPU int8", "load_seconds": round(load_seconds, 2),
          "asr_seconds": round(asr_seconds, 2),
          "translation_seconds": round(time.monotonic() - started, 2),
          "source": source, "translation": translation}
(root / "outputs" / "real-model-check.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(report, ensure_ascii=False))
