"""Translation backend selection logic with fakes (no models, no network)."""

from __future__ import annotations

import pytest

from meeting_scribe.translate import (Interpreter, LLMTranslator,
                                      MarianTranslator, TranslationUnavailable,
                                      _is_chinese)


class TestLanguageDetect:
    def test_chinese(self):
        assert _is_chinese("我们今天讨论模型部署")

    def test_english(self):
        assert not _is_chinese("We discuss model deployment today")


class FailingMarian:
    def __init__(self, *a):
        raise TranslationUnavailable("marian unavailable")


class FakeMarian:
    def __init__(self, source, target):
        self.pair = (source, target)

    def translate(self, text):
        return f"[{self.pair[0]}>{self.pair[1]}] {text}"


class TestInterpreterSelection:
    def test_identity_when_same_language(self):
        interpreter = Interpreter()
        assert interpreter.translate_text("hello", "en", "en") == ("hello", "identity")

    def test_empty_noop(self):
        assert Interpreter().translate_text("  ", "zh") == ("", "noop")

    def test_marian_first(self, monkeypatch):
        import meeting_scribe.translate as t
        monkeypatch.setattr(t, "MarianTranslator", FakeMarian)
        interpreter = Interpreter()
        assert interpreter.translate_text("hello world", "zh")[1] == "marian"
        assert interpreter.translate_text("hello world", "zh") == (
            "[en>zh] hello world", "marian")

    def test_llm_fallback_when_marian_missing(self, monkeypatch):
        import meeting_scribe.translate as t

        class FakeLLM:
            def translate(self, text, source, target):
                return f"llm({target}): {text}"

        monkeypatch.setattr(t, "MarianTranslator", FailingMarian)
        monkeypatch.setattr(t, "LLMTranslator", lambda *a, **k: FakeLLM())
        result = Interpreter().translate_text("Launch next week", "zh")
        assert result == ("llm(zh): Launch next week", "llm")

    def test_error_when_no_backend(self, monkeypatch):
        import meeting_scribe.translate as t

        def fail_llm(*a, **k):
            raise TranslationUnavailable("no config")

        monkeypatch.setattr(t, "MarianTranslator", FailingMarian)
        monkeypatch.setattr(t, "LLMTranslator", fail_llm)
        with pytest.raises(TranslationUnavailable):
            Interpreter().translate_text("hello", "zh")


class TestLLMTranslatorConfig:
    def test_missing_config_raises(self, tmp_path):
        with pytest.raises(TranslationUnavailable):
            LLMTranslator(tmp_path / "none.json")

    def test_partial_config_raises(self, tmp_path):
        config = tmp_path / "config.json"
        config.write_text('{"base_url": "https://x", "api_key": "k"}',
                          encoding="utf-8")
        with pytest.raises(TranslationUnavailable):
            LLMTranslator(config)


class TestMarianPairs:
    def test_supported_pairs(self):
        from meeting_scribe.translate import MARIAN_PAIRS
        assert ("en", "zh") in MARIAN_PAIRS and ("zh", "en") in MARIAN_PAIRS

    def test_unsupported_pair_rejected(self):
        with pytest.raises(TranslationUnavailable):
            MarianTranslator("fr", "ja")


class TestLLMTransport:
    """Mock httpx: exercise the actual request shape and failure paths offline."""

    @staticmethod
    def _config(tmp_path):
        config = tmp_path / "config.json"
        config.write_text(
            '{"base_url": "https://llm.example/v1/", "api_key": "k", "model": "m"}',
            encoding="utf-8")
        return config

    def test_translate_posts_expected_payload_and_trims_result(self, tmp_path, monkeypatch):
        import httpx

        calls = []

        class Response:
            def raise_for_status(self):
                pass

            def json(self):
                return {"choices": [{"message": {"content": "  译文  "}}]}

        def fake_post(url, **kwargs):
            calls.append((url, kwargs))
            return Response()

        monkeypatch.setattr(httpx, "post", fake_post)
        result = LLMTranslator(self._config(tmp_path)).translate("hello", "en", "zh")
        assert result == "译文"
        url, kwargs = calls[0]
        assert url == "https://llm.example/v1/chat/completions"
        assert kwargs["timeout"] == 60.0
        assert kwargs["json"]["model"] == "m"
        assert kwargs["json"]["messages"][0]["content"] == (
            "把下面的英文翻译成中文，只输出译文：\nhello")
        assert kwargs["headers"]["Authorization"] == "Bearer k"

    def test_timeout_propagates(self, tmp_path, monkeypatch):
        import httpx

        def timeout(*args, **kwargs):
            raise httpx.TimeoutException("deadline exceeded")

        monkeypatch.setattr(httpx, "post", timeout)
        with pytest.raises(httpx.TimeoutException):
            LLMTranslator(self._config(tmp_path)).translate("hello", "en", "zh")

    def test_prefer_llm_never_tries_marian(self, monkeypatch):
        import meeting_scribe.translate as t

        class FakeLLM:
            def translate(self, text, source, target):
                return f"llm:{text}"

        monkeypatch.setattr(t, "MarianTranslator", FailingMarian)
        monkeypatch.setattr(t, "LLMTranslator", lambda *a, **k: FakeLLM())
        result = Interpreter(prefer="llm").translate_text("hello", "zh")
        assert result == ("llm:hello", "llm")
