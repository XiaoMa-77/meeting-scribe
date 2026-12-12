"""WAV IO, resampling and energy VAD — numpy only, no audio frameworks."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

TARGET_SR = 16000


def read_wav(path: str | Path) -> tuple[int, np.ndarray]:
    """Read 16-bit PCM WAV to mono float32 in [-1, 1]."""
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        raw = handle.readframes(handle.getnframes())
    if width != 2:
        raise ValueError(f"only 16-bit PCM WAV supported (got {width * 8}-bit)")
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return rate, samples.astype(np.float32)


def write_wav(path: str | Path, rate: int, samples: np.ndarray) -> None:
    """Write mono float samples as 16-bit PCM WAV."""
    data = np.clip(samples, -1.0, 1.0)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes((data * 32767.0).astype("<i2").tobytes())


def resample(samples: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Rate conversion with FFT anti-alias low-pass before decimation.

    Plain linear interpolation folds frequencies above dst_rate/2 back into
    the speech band — on 22 kHz TTS to 16 kHz this audibly wrecks whisper's
    Chinese transcription.
    """
    if src_rate <= 0 or dst_rate <= 0:
        raise ValueError("sample rates must be positive")
    if not len(samples):
        return np.empty(0, dtype=np.float32)
    if src_rate == dst_rate:
        return samples
    data = samples.astype(np.float64)
    if src_rate > dst_rate:
        spectrum = np.fft.rfft(data)
        freqs = np.fft.rfftfreq(len(data), 1.0 / src_rate)
        spectrum[freqs > (dst_rate / 2) * 0.94] = 0.0
        data = np.fft.irfft(spectrum, n=len(data))
    count = int(round(len(data) * dst_rate / src_rate))
    resampled = np.interp(np.arange(count) * (src_rate / dst_rate),
                          np.arange(len(data)), data)
    return resampled.astype(np.float32)


def _frame_size(rate: int, frame_ms: float) -> int:
    return max(1, int(rate * frame_ms / 1000.0))


def frame_energy(samples: np.ndarray, rate: int, frame_ms: float = 30.0
                 ) -> np.ndarray:
    """RMS energy per frame."""
    size = _frame_size(rate, frame_ms)
    usable = len(samples) - len(samples) % size
    if usable <= 0:
        return np.zeros(0, dtype=np.float32)
    frames = samples[:usable].reshape(-1, size)
    return np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1)).astype(np.float32)


def energy_vad(samples: np.ndarray, rate: int, *, noise_percentile: float = 20.0,
               speech_ratio: float = 3.0, min_speech_s: float = 0.3,
               merge_gap_s: float = 0.35, pad_s: float = 0.1
               ) -> list[tuple[float, float]]:
    """Speech regions (seconds) via adaptive energy threshold.

    The threshold tracks the noise floor (low percentile of frame energy) and
    demands speech frames be several times louder, which is robust for the
    close-range recordings meetings and lectures actually produce.
    """
    frame_ms = 30.0
    energies = frame_energy(samples, rate, frame_ms)
    if len(energies) == 0:
        return []
    # An incomplete final frame is excluded from the RMS calculation.
    frame_s = _frame_size(rate, frame_ms) / rate
    floor = float(np.percentile(energies, noise_percentile))
    spread = float(np.percentile(energies, 95)) - floor
    threshold = floor + max(spread * 0.10, floor * (speech_ratio - 1.0), 1e-4)
    speech = energies > threshold
    regions = []
    start = None
    for index, flag in enumerate(speech):
        if flag and start is None:
            start = index
        elif not flag and start is not None:
            regions.append((start, index))
            start = None
    if start is not None:
        regions.append((start, len(speech)))
    spans = [(max(0.0, s * frame_s - pad_s), min(len(samples) / rate,
              e * frame_s + pad_s)) for s, e in regions]
    merged: list[list[float]] = []
    for span in spans:
        if merged and span[0] - merged[-1][1] <= merge_gap_s:
            merged[-1][1] = span[1]
        else:
            merged.append([span[0], span[1]])
    return [(a, b) for a, b in merged if b - a >= min_speech_s]


def slice_seconds(samples: np.ndarray, rate: int, start: float, end: float
                  ) -> np.ndarray:
    a, b = int(start * rate), int(end * rate)
    return samples[max(0, a):max(0, b)]
