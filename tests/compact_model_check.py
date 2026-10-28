"""Opt-in check for small-server ASR + translated captions without PyTorch."""

import json
import os
import sys
import time
from pathlib import Path

from meeting_scribe.audio import read_wav, resample
from meeting_scribe.web import CaptionEngine, Settings

root = Path(__file__).resolve().parents[1]
os.environ["SCRIBE_MT_MODEL_DIR"] = str(root / "outputs" / "opus-en-zh-int8-ct46")
os.environ["SCRIBE_CPU_THREADS"] = "2"
rate, audio = read_wav(root / "outputs" / "english-smoke.wav")
audio = resample(audio, rate, 16000)
engine = CaptionEngine(Settings(model="base", translator="ctranslate2"))
engine.prepare()
started = time.monotonic()
source = engine.transcribe(audio, "neural networks, attention")
translated = engine.translate(source)
assert "attention" in source.lower()
assert any("\u4e00" <= c <= "\u9fff" for c in translated)
if os.getenv("SCRIBE_EXPECT_NO_TORCH") == "1":
    assert "torch" not in sys.modules
print(json.dumps({"source": source, "translation": translated,
                  "processing_seconds": round(time.monotonic() - started, 2),
                  "torch_loaded": "torch" in sys.modules}, ensure_ascii=True))
