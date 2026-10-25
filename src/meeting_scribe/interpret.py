"""Simultaneous interpretation: batch (file) mode and live microphone mode.

Audio-level pipeline choices:
- zh -> en : whisper ``task="translate"`` gives English directly, fully offline
- en -> zh : whisper transcribe (EN) then Marian/LLM translates to Chinese
"""

from __future__ import annotations

import queue
import re
import sys
import time

from .audio import TARGET_SR, energy_vad, slice_seconds
from .translate import Interpreter

DIRECTIONS = {"en2zh": ("en", "zh"), "zh2en": ("zh", "en")}


def interpret_file(source, direction: str, transcriber, interpreter: Interpreter,
                   *, chunk_gap_s: float = 1.6) -> list[dict]:
    """Batch interpretation of a recording; returns utterances with translations."""
    from .audio import read_wav, resample
    from pathlib import Path
    source_lang, target_lang = DIRECTIONS[direction]
    rate, samples = read_wav(source) if isinstance(source, (str, Path)) else source
    if rate != TARGET_SR:
        samples = resample(samples, rate, TARGET_SR)
        rate = TARGET_SR
    regions = energy_vad(samples, rate)
    chunks = []
    for start, end in regions:
        if chunks and start - chunks[-1][1] <= chunk_gap_s:
            chunks[-1] = (chunks[-1][0], end)  # same breath group
        else:
            chunks.append((start, end))
    results = []
    for start, end in chunks:
        piece = slice_seconds(samples, rate, start, end)
        if source_lang == "zh" and interpreter.prefer != "marian":
            # whisper task="translate" emits English directly from audio, offline
            translated, _ = transcriber.transcribe(piece, task="translate")
            sources, _ = transcriber.transcribe(piece, language="zh")
            for t in translated:
                src_text = ""
                if sources:
                    mid = (t["start"] + t["end"]) / 2
                    best = min(sources,
                               key=lambda s: abs((s["start"] + s["end"]) / 2 - mid))
                    src_text = best["text"]
                results.append({"start": t["start"] + start,
                                "end": t["end"] + start,
                                "text": src_text or t["text"],
                                "source_text": src_text,
                                "translation": t["text"],
                                "backend": "whisper-translate"})
        else:
            utterances, _ = transcriber.transcribe(piece, language=source_lang)
            if not utterances:
                continue
            # whisper segments break mid-sentence at pauses; translating a
            # fragment yields literal junk, so re-buffer to full sentences
            merged = " ".join(u["text"] for u in utterances)
            sentences = [s.strip() for s in
                         re.split(r"(?<=[.!?。！？])\s+", merged) if s.strip()]
            seg_start = utterances[0]["start"] + start
            seg_end = utterances[-1]["end"] + start
            for sentence in sentences:
                try:
                    translated, backend = interpreter.translate_text(
                        sentence, target_lang, source_lang)
                except Exception:
                    translated, backend = "", "unavailable"
                results.append({"start": seg_start, "end": seg_end,
                                "text": sentence, "source_text": sentence,
                                "translation": translated, "backend": backend})
    return results


def render_interpretation(utterances: list[dict], direction: str) -> str:
    source_lang, target_lang = DIRECTIONS[direction]
    names = {"en": "EN", "zh": "中文"}
    lines = [f"# 同声传译记录（{names[source_lang]} → {names[target_lang]}）", ""]
    for u in utterances:
        stamp = f"{int(u['start']) // 60:02d}:{int(u['start']) % 60:02d}"
        src = u.get("source_text") or u["text"]
        lines.append(f"**[{stamp}] {names[source_lang]}** {src}")
        lines.append(f"**[{stamp}] {names[target_lang]}** {u['translation']}")
        lines.append("")
    return "\n".join(lines) + "\n"


def live(direction: str, transcriber, interpreter: Interpreter, *,
         chunk_seconds: float = 5.0, silence_s: float = 1.2,
         speak: bool = False, printer=print) -> None:
    """Microphone streaming: VAD-triggered chunks -> ASR -> translation.

    Uses a simple utterance accumulator: speech shorter than ``chunk_seconds``
    waits up to ``silence_s`` for a continuation before being finalized. Ctrl+C
    exits. Requires the ``[live]`` extra (sounddevice); ``speak`` adds pyttsx3.
    """
    try:
        import sounddevice as sd
    except ImportError:
        sys.exit('missing dependency: pip install "meeting-scribe[live]"')
    source_lang, target_lang = DIRECTIONS[direction]
    audio_queue: queue.Queue = queue.Queue()
    speaker = None
    if speak:
        import pyttsx3
        speaker = pyttsx3.init()
        for voice in speaker.getProperty("voices"):
            if target_lang == "zh" and ("Huihui" in voice.name or "Yaoyao" in voice.name
                                        or "zh" in voice.id.lower()):
                speaker.setProperty("voice", voice.id)
                break

    def callback(indata, frames, time_info, status):
        audio_queue.put(indata[:, 0].copy())

    printer(f"[live] {direction} 监听中… Ctrl+C 结束")
    with sd.InputStream(samplerate=TARGET_SR, channels=1, dtype="float32",
                        blocksize=int(TARGET_SR * 0.03), callback=callback):
        buffer: list = []
        last_had_speech = False
        try:
            while True:
                buffer.append(audio_queue.get())
                window = _concat(buffer)
                total_s = len(window) / TARGET_SR
                regions = energy_vad(window, TARGET_SR, min_speech_s=0.08,
                                     merge_gap_s=0.0)
                speaking = bool(regions and
                                regions[-1][1] >= total_s - 0.12)
                had_speech = last_had_speech or bool(regions)
                # finalize when: hit max chunk while speaking, OR speech has
                # been silent for a while, OR buffer grew long without speech
                if regions and total_s >= chunk_seconds and speaking:
                    _flush(window, source_lang, target_lang, transcriber,
                           interpreter, speaker, printer)
                    buffer, last_had_speech = [], False
                    continue
                if had_speech and not speaking and total_s >= 0.6 and (
                        not regions or total_s - regions[-1][1] >= silence_s):
                    _flush(window, source_lang, target_lang, transcriber,
                           interpreter, speaker, printer)
                    buffer, last_had_speech = [], False
                    continue
                if not regions and total_s > 10.0:
                    buffer, last_had_speech = [], False
                last_had_speech = had_speech
        except KeyboardInterrupt:
            printer("[live] 结束")


def _concat(buffer):
    import numpy as np
    return np.concatenate(buffer) if buffer else np.zeros(0, dtype=np.float32)


def _flush(window, source_lang, target_lang, transcriber, interpreter,
           speaker, printer) -> None:
    utterances, _ = transcriber.transcribe(window, language=source_lang)
    if not utterances:
        return
    for u in utterances:
        u["source_text"] = u["text"]
    try:
        interpreter.interpret_utterances(utterances, target_lang, source_lang)
    except Exception as error:
        printer(f"[translate error] {error}")
        return
    for u in utterances:
        printer(f"  {source_lang.upper()}: {u['source_text']}")
        printer(f"  {target_lang.upper()}: {u['translation']}")
        if speaker is not None:
            speaker.say(u["translation"])
            speaker.runAndWait()
