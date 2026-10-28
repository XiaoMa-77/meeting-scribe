import json
import sys
from types import SimpleNamespace

import pytest

from meeting_scribe.compact import CompactMarianTranslator


def test_compact_translator_adds_eos_maps_unknown_and_decodes_without_torch(tmp_path, monkeypatch):
    calls = {}

    class Tokenizer:
        def __init__(self, model_file):
            self.model_file = model_file

        def encode(self, text, out_type):
            return ["known", "missing"] if text else []

        def decode(self, tokens):
            calls["decoded"] = tokens
            return "你好"

    class Translator:
        def __init__(self, directory, **options):
            calls["options"] = options

        def translate_batch(self, sources, **options):
            calls["sources"] = sources
            return [SimpleNamespace(hypotheses=[["<pad>", "你好", "</s>"]])]

    monkeypatch.setitem(sys.modules, "ctranslate2", SimpleNamespace(Translator=Translator))
    monkeypatch.setitem(sys.modules, "sentencepiece", SimpleNamespace(SentencePieceProcessor=Tokenizer))
    (tmp_path / "vocab.json").write_text(json.dumps({"known": 1}), encoding="utf-8")
    translator = CompactMarianTranslator(tmp_path)
    assert translator.translate_text("hello", "zh") == ("你好", "ctranslate2-marian")
    assert calls["sources"] == [["known", "<unk>", "</s>"]]
    assert calls["decoded"] == ["你好"]
    assert calls["options"]["compute_type"] == "int8"
    assert translator.translate_text("", "zh") == ("", "noop")
    with pytest.raises(ValueError):
        translator.translate_text("hello", "en", "zh")
