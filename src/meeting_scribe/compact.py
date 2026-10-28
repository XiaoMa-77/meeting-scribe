"""Small-server Marian inference without a resident PyTorch runtime."""

from __future__ import annotations

import json
import os
from pathlib import Path


class CompactMarianTranslator:
    """Run a converted en-zh Marian model with CTranslate2 and SentencePiece."""

    def __init__(self, model_dir: str | Path):
        import ctranslate2
        import sentencepiece

        model_dir = Path(model_dir)
        self.source = sentencepiece.SentencePieceProcessor(model_file=str(model_dir / "source.spm"))
        self.target = sentencepiece.SentencePieceProcessor(model_file=str(model_dir / "target.spm"))
        self.vocabulary = set(json.loads((model_dir / "vocab.json").read_text(encoding="utf-8")))
        self.model = ctranslate2.Translator(
            str(model_dir), device="cpu", compute_type="int8",
            inter_threads=1, intra_threads=int(os.getenv("SCRIBE_CPU_THREADS", "2")),
        )

    def translate_text(self, text: str, target: str, source: str = "en") -> tuple[str, str]:
        if source != "en" or target != "zh":
            raise ValueError("Compact translator only supports English to Chinese")
        pieces = self.source.encode(text.strip(), out_type=str)
        if not pieces:
            return "", "noop"
        tokens = [piece if piece in self.vocabulary else "<unk>" for piece in pieces[:179]]
        result = self.model.translate_batch(
            [tokens + ["</s>"]], beam_size=4,
            max_decoding_length=200, no_repeat_ngram_size=3,
        )[0].hypotheses[0]
        translated = self.target.decode([token for token in result if token not in {"</s>", "<pad>"}])
        return translated.strip(), "ctranslate2-marian"
