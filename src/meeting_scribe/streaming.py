"""Bounded, sample-clock segmentation of browser 16 kHz PCM audio."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

RATE = 16000
FRAME = 1600
MAX_PACKET_BYTES = FRAME * 2


@dataclass(frozen=True)
class AudioChunk:
    start: float
    samples: np.ndarray


class Segmenter:
    """Keep short leading context and flush at silence or six seconds.

    Time counts received samples, including silence. Input is fixed 100 ms
    little-endian signed PCM16 packets; the final packet may be shorter.
    """

    def __init__(self, threshold: float = 0.008):
        self.threshold = threshold
        self.clock = 0
        self.lead: list[np.ndarray] = []
        self.active: list[np.ndarray] = []
        self.start = 0
        self.quiet = 0
        self.voiced = 0
        self.length = 0

    def push(self, raw: bytes) -> list[AudioChunk]:
        if not raw or len(raw) % 2 or len(raw) > MAX_PACKET_BYTES:
            raise ValueError("音频包大小无效")
        audio = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        speech = float(np.sqrt(np.mean(audio * audio))) >= self.threshold
        previous_clock = self.clock
        self.clock += len(audio)
        if not self.active:
            if not speech:
                self.lead.append(audio)
                self.lead = self.lead[-3:]
                return []
            self.start = previous_clock - sum(map(len, self.lead))
            self.active = self.lead + [audio]
            self.lead = []
            self.length = sum(map(len, self.active))
            self.voiced = len(audio)
            self.quiet = 0
        else:
            self.active.append(audio)
            self.length += len(audio)
            self.quiet = 0 if speech else self.quiet + len(audio)
            self.voiced += len(audio) if speech else 0
        if self.quiet >= int(RATE * 0.7) or self.length >= RATE * 6:
            chunk = self.flush()
            return [chunk] if chunk else []
        return []

    def flush(self) -> AudioChunk | None:
        chunk = None
        if self.active and self.voiced >= RATE * 0.2:
            chunk = AudioChunk(self.start / RATE, np.concatenate(self.active))
        self.active = []
        self.lead = []
        self.quiet = self.voiced = self.length = 0
        return chunk
