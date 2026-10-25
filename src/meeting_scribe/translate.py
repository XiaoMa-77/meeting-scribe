"""Translation backends for EN<->ZH interpretation.

Priority per direction:
- ZH -> EN: whisper's built-in ``task="translate"`` (offline, no extra deps)
- EN -> ZH: MarianMT (``[mt]`` extra, offline once downloaded) -> LLM endpoint
  -> friendly error. Marian gives fully offline EN->ZH; whisper's translate
  task only ever targets English.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

CONFIG_PATH = Path.home() / ".meeting-scribe" / "config.json"
MARIAN_PAIRS = {("en", "zh"): "Helsinki-NLP/opus-mt-en-zh",
                ("zh", "en"): "Helsinki-NLP/opus-mt-zh-en"}


class TranslationUnavailable(RuntimeError):
    pass


def _is_chinese(text: str) -> bool:
    chinese = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    return chinese > len(text.replace(" ", "")) * 0.25


class MarianTranslator:
    """Offline neural MT via Helsinki opus-mt (transformers + sentencepiece)."""

    def __init__(self, source: str, target: str):
        try:
            from transformers import MarianTokenizer, MarianMTModel
        except ImportError as error:
            raise TranslationUnavailable(
                'MarianMT 未安装：pip install "meeting-scribe[mt]"') from error
        if (source, target) not in MARIAN_PAIRS:
            raise TranslationUnavailable(f"unsupported pair: {source}->{target}")
        os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
        name = MARIAN_PAIRS[(source, target)]
        self.tokenizer = MarianTokenizer.from_pretrained(name)
        self.model = MarianMTModel.from_pretrained(name)

    def translate(self, text: str) -> str:
        batch = self.tokenizer([text], return_tensors="pt", truncation=True,
                               max_length=180)
        output = self.model.generate(**batch, max_new_tokens=200,
                                     num_beams=4, no_repeat_ngram_size=3)
        return self.tokenizer.decode(output[0], skip_special_tokens=True).strip()


class LLMTranslator:
    """OpenAI-compatible endpoint, configured via ~/.meeting-scribe/config.json."""

    def __init__(self, config_path: str | Path = CONFIG_PATH):
        config = json.loads(Path(config_path).read_text(encoding="utf-8")) \
            if Path(config_path).is_file() else {}
        missing = [k for k in ("base_url", "api_key", "model") if not config.get(k)]
        if missing:
            raise TranslationUnavailable(
                f"LLM 配置缺失 {missing}（{config_path}）")
        self.config = config

    def translate(self, text: str, source: str, target: str) -> str:
        import httpx
        names = {"en": "英文", "zh": "中文"}
        prompt = (f"把下面的{names[source]}翻译成{names[target]}，只输出译文：\n{text}")
        response = httpx.post(
            f"{self.config['base_url'].rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {self.config['api_key']}"},
            json={"model": self.config["model"], "temperature": 0.1,
                  "messages": [{"role": "user", "content": prompt}]},
            timeout=60.0)
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"].strip()


class Interpreter:
    """Text translation with automatic backend selection and warm Marian cache."""

    def __init__(self, transcriber=None, *, prefer: str = "auto",
                 config_path: str | Path = CONFIG_PATH):
        self.transcriber = transcriber
        self.prefer = prefer
        self.config_path = config_path
        self._marian: dict[tuple[str, str], MarianTranslator] = {}

    def _marian_for(self, source: str, target: str) -> MarianTranslator:
        key = (source, target)
        if key not in self._marian:
            self._marian[key] = MarianTranslator(*key)
        return self._marian[key]

    def translate_text(self, text: str, target: str, source: str | None = None
                       ) -> tuple[str, str]:
        """Text-level translation. Returns (translated_text, backend_used).

        Note: whisper's ``task="translate"`` works on audio only (and only
        targets English) — audio-level interpretation exploits it in
        ``interpret.py``; here we use Marian -> LLM for every text direction.
        """
        text = text.strip()
        if not text:
            return "", "noop"
        source = source or ("zh" if _is_chinese(text) else "en")
        if source == target:
            return text, "identity"
        if self.prefer == "llm":
            return LLMTranslator(self.config_path).translate(text, source, target), "llm"
        try:
            return self._marian_for(source, target).translate(text), "marian"
        except TranslationUnavailable:
            if self.prefer != "marian":
                try:
                    return (LLMTranslator(self.config_path)
                            .translate(text, source, target)), "llm"
                except TranslationUnavailable as error:
                    raise TranslationUnavailable(
                        f"{source}->{target} 需要安装 [mt] 扩展或配置 LLM：{error}") from error
            raise

    def interpret_utterances(self, utterances: list[dict], target: str,
                             source: str | None = None) -> list[dict]:
        for utterance in utterances:
            translated, backend = self.translate_text(utterance["text"], target,
                                                      source)
            utterance["translation"] = translated
            utterance["backend"] = backend
        return utterances
