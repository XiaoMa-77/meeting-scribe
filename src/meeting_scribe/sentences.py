"""Turn revisable ASR snapshots into ordered, sentence-sized translations."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

_END = re.compile(r'''[.!?。！？]+["'”’)]*(?=\s|$)''')
_ABBREVIATION = re.compile(
    r"(?:\b(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|St|vs|etc|e\.g|i\.e)|\b[A-Za-z]|(?:\b[A-Za-z]\.)+[A-Za-z])\.$",
    re.IGNORECASE,
)
_DANGLING = re.compile(
    r"\b(?:a|an|the|and|or|but|because|although|if|when|while|which|that|"
    r"to|of|for|with|from|by|into|is|are|was|were|will|would|can|could|"
    r"should|has|have|had|how|why|whether|than|such as)\s*[.!?]*$",
    re.IGNORECASE,
)


def _split(text: str) -> tuple[list[str], str]:
    sentences = []
    offset = 0
    for match in _END.finditer(text):
        candidate = text[offset:match.end()].strip()
        if _ABBREVIATION.search(candidate):
            continue
        sentences.append(candidate)
        offset = match.end()
    return sentences, text[offset:].strip()


def _join(previous: str, following: str) -> str:
    if previous.endswith(".") and following[:1].islower():
        previous = previous.rstrip(". ")
    return " ".join(part for part in (previous, following) if part)


@dataclass(frozen=True)
class Sentence:
    text: str
    start: float
    complete: bool = True


class SentenceBuffer:
    """Replace partial hypotheses; commit stable sentences only once.

    A preview's last sentence is tentative: Whisper can insert a period just
    because the input ends. A real pause confirms it, while a forced audio
    limit carries it into the next window. Bounds prevent missing punctuation
    from retaining an entire lecture. Stop preserves the remaining tail.
    """

    def __init__(self) -> None:
        self.pending = ""
        self.start = 0.0
        self.committed = 0
        self.hypothesis: list[str] = []
        self.preview = ""

    def update(self, text: str, start: float, *, final: bool = False,
               reason: str = "preview") -> list[Sentence]:
        text = " ".join(text.split())
        if not text:
            if final:
                self.pending = self.preview
                self.committed = 0
                self.hypothesis = []
            return []
        if not self.pending and not self.committed:
            self.start = start
        words = text.split()
        if self.committed:
            # Map the committed word boundary through ASR edits, including
            # revised punctuation and inserted/deleted words in the prefix.
            normalize = lambda word: re.sub(r"\W", "", word).lower()
            matcher = SequenceMatcher(None, list(map(normalize, self.hypothesis)),
                                      list(map(normalize, words)), autojunk=False)
            boundary = 0
            for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
                if old_start >= self.committed:
                    break
                if old_end <= self.committed:
                    boundary = new_end
                else:
                    boundary = (new_start + self.committed - old_start
                                if tag == "equal" else new_end)
                    break
            self.committed = boundary
        sentences, tail = _split(" ".join(words[self.committed:]))
        # Hold the last sentence in a growing/forced window even if ASR added
        # punctuation. A following sentence provides corroborating context.
        count = len(sentences)
        if not tail and (not final or reason == "limit"):
            count = max(0, count - 1)
        results = []
        for sentence in sentences[:count]:
            combined = _join(self.pending, sentence)
            if _DANGLING.search(combined):
                self.pending = combined.rstrip(".!? ")
            else:
                results.append(Sentence(combined, self.start))
                self.pending = ""
                self.start = start
        self.committed += sum(len(sentence.split()) for sentence in sentences[:count])
        self.hypothesis = words
        remaining = " ".join(sentences[count:] + ([tail] if tail else []))
        self.preview = _join(self.pending, remaining)
        if final:
            self.pending = self.preview
            self.preview = self.pending
            self.committed = 0
            self.hypothesis = []
        if final and (len(self.preview) >= 1200 or len(self.preview.split()) >= 220):
            results.append(Sentence(self.preview, self.start, complete=False))
            self.pending = self.preview = ""
            self.committed = 0
        return results

    def flush(self) -> Sentence | None:
        tail = Sentence(self.preview, self.start, complete=False) if self.preview else None
        self.pending = self.preview = ""
        self.committed = 0
        self.hypothesis = []
        return tail
