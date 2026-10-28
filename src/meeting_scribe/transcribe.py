"""faster-whisper transcription wrapper (optional ``[asr]`` extra)."""

from __future__ import annotations

import os
from pathlib import Path


def _to_simplified(text: str) -> str:
    """Whisper frequently emits Traditional Chinese; convert when possible."""
    try:
        from zhconv import convert
        return convert(text, "zh-cn")
    except ImportError:
        return text


class Transcriber:
    """Whisper ASR; model files come from hf-mirror by default in CN networks.

    File paths are decoded by our own wave reader: faster-whisper's PyAV
    decoder currently conflicts with new ``av`` releases, and this also keeps
    one consistent 16 kHz resample path for every caller.
    """

    def __init__(self, model_size: str = "small", *, device: str = "cpu",
                 compute_type: str = "int8", download_root: str | None = None):
        try:
            from faster_whisper import WhisperModel
        except ImportError as error:  # pragma: no cover
            raise RuntimeError(
                'missing dependency: pip install "meeting-scribe[asr]"') from error
        os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
        self.model = WhisperModel(model_size, device=device,
                                  compute_type=compute_type,
                                  download_root=download_root)
        self.model_size = model_size

    def _audio(self, source):
        import numpy as np
        if isinstance(source, (str, Path)):
            from .audio import read_wav, resample
            rate, samples = read_wav(source)
            if rate != 16000:
                samples = resample(samples, rate, 16000)
            return np.ascontiguousarray(samples, dtype=np.float32)
        return np.ascontiguousarray(source, dtype=np.float32)

    def transcribe(self, source, *, language: str | None = None,
                   task: str = "transcribe",
                   initial_prompt: str | None = None) -> tuple[list[dict], dict]:
        """source: WAV path or 16 kHz mono float32 ndarray."""
        audio = self._audio(source)
        segments, info = self.model.transcribe(audio, language=language,
                                               task=task, vad_filter=True,
                                               beam_size=5,
                                               initial_prompt=initial_prompt)
        utterances = []
        for segment in segments:
            text = segment.text.strip()
            if not text:
                continue
            if (language or info.language or "").startswith("zh"):
                text = _to_simplified(text)
            utterances.append({"start": float(segment.start),
                               "end": float(segment.end), "text": text})
        meta = {"language": info.language,
                "language_probability": round(float(info.language_probability), 3),
                "duration": round(float(info.duration), 2),
                "model": self.model_size, "task": task}
        return utterances, meta


def transcribe_file(path: str | Path, *, model_size: str = "small",
                    language: str | None = None) -> tuple[list[dict], dict]:
    transcriber = Transcriber(model_size)
    return transcriber.transcribe(path, language=language)
