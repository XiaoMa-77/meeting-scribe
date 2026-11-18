"""Summarize / minutes rules and full pipeline with a fake transcriber."""

from __future__ import annotations

import numpy as np
import pytest

from meeting_scribe.summarize import (build_minutes, extract_action_items,
                                      extract_key_sentences, split_sentences,
                                      split_topics, tokenize)

DIALOGUE = [
    {"start": 0.5, "end": 4.0, "speaker": "SPK1",
     "text": "大家好，今天我们讨论论文实验进度。目前视觉模块的精度已经达到百分之九十二。"},
    {"start": 4.2, "end": 8.0, "speaker": "SPK2",
     "text": "很好。我认为下一步需要补充对比实验，我来负责跑基线。"},
    {"start": 55.0, "end": 60.0, "speaker": "SPK1",
     "text": "第二个话题是部署。推理延迟目前偏高，我们需要在本周五之前完成优化。"},
    {"start": 60.5, "end": 65.0, "speaker": "SPK2",
     "text": "我明天会整理一版部署文档，截止周三发给全组。"},
]


class TestRules:
    def test_split_sentences_mixed(self):
        parts = split_sentences("第一句。第二句！Third one. And more")
        assert len(parts) == 4

    def test_tokenize_chinese_and_english(self):
        tokens = tokenize("视觉模块 vision module 精度")
        assert "vision" in tokens and "module" in tokens
        assert any(len(t) == 2 for t in tokens)  # chinese bigram present

    def test_action_items_found_with_deadlines(self):
        items = extract_action_items(DIALOGUE)
        assert len(items) >= 3
        assert all(item.speaker.startswith("SPK") for item in items)
        deadlines = " | ".join(item.deadline for item in items if item.deadline)
        assert "周五" in deadlines  # 本周五之前 from SPK1
        assert "周三" in deadlines or "明天" in deadlines  # SPK2's commitment

    def test_action_items_english(self):
        utterances = [{"start": 0.0, "end": 2.0, "speaker": "SPK1",
                       "text": "We need to rerun the ablation. "
                               "I will send the report by Friday."}]
        items = extract_action_items(utterances)
        assert len(items) >= 1
        assert any("friday" in i.deadline.lower() for i in items)

    def test_topics_split_on_gap_and_drift(self):
        topics = split_topics(DIALOGUE)
        assert len(topics) == 2
        assert topics[0].index == 1 and topics[1].index == 2
        assert "实验" in topics[0].text and "部署" in topics[1].text

    def test_key_sentences_pick_informative(self):
        text = ("精度达到百分之九十二。嗯。那个。对比实验需要补充基线。"
                "随便聊聊天气。")
        keys = extract_key_sentences(text, keep=2)
        assert len(keys) == 2
        assert any("精度" in k or "基线" in k for k in keys)

    def test_build_minutes_structure(self):
        markdown = build_minutes(DIALOGUE, title="组会", meta={"语言": "zh"})
        for needle in ("# 组会", "## 行动项", "## 讨论脉络", "话题 1", "话题 2",
                       "## 完整转写", "SPK1", "SPK2", "截止"):
            assert needle in markdown
        assert "| 负责人 | 事项 | 截止 |" in markdown

    def test_build_minutes_empty(self):
        markdown = build_minutes([], title="空")
        assert "未检测到明确行动项" in markdown


class FakeTranscriber:
    """Returns scripted utterances; second call (task=translate) yields EN."""

    def __init__(self, utterances):
        self.utterances = utterances
        self.calls = []

    def transcribe(self, source, *, language=None, task="transcribe"):
        self.calls.append((language, task))
        return ([dict(u) for u in self.utterances],
                {"language": "zh", "duration": 65.0, "model": "fake",
                 "task": task})


class TestPipeline:
    def test_generate_minutes_with_fake_asr(self, tmp_path):
        from meeting_scribe.minutes import generate_minutes
        # pass raw audio (zeros): real ASR is faked, VAD sees silence,
        # speakers default to SPK1 — rules pipeline still runs end to end
        result = generate_minutes(np.zeros(6 * 16000, np.float32),
                                  FakeTranscriber(DIALOGUE),
                                  n_speakers=2, language="zh", title="组会")
        assert len(result.utterances) == 4
        assert len(result.action_items) >= 3
        assert "## 行动项" in result.minutes_md
        paths = result.save(tmp_path / "out", base_name="meet")
        assert all(p.is_file() for p in paths)

    def test_interpret_file_en2zh_with_fake_backends(self, monkeypatch):
        from meeting_scribe import interpret as interpret_module
        english = [{"start": 0.4, "end": 2.8, "text": "We will launch the model next week."},
                   {"start": 3.2, "end": 5.5, "text": "Please review the safety report."}]

        class FakeInterpreter:
            prefer = "auto"

            def interpret_utterances(self, utterances, target, source):
                for u in utterances:
                    u["translation"] = "【译】" + u["text"]
                    u["backend"] = "fake"
                return utterances

        speech = np.concatenate([
            np.zeros(16000, np.float32),
            0.5 * np.sin(2 * np.pi * 220 * np.arange(int(2.4 * 16000)) / 16000),
            np.zeros(int(0.4 * 16000), np.float32),
            0.5 * np.sin(2 * np.pi * 220 * np.arange(int(2.3 * 16000)) / 16000),
        ]).astype(np.float32)
        # interpret_file imports read_wav inside the function, so patch the
        # source module attribute that the local import resolves from
        monkeypatch.setattr("meeting_scribe.audio.read_wav",
                            lambda path: (16000, speech))

        class Chunky(FakeTranscriber):
            def transcribe(self, source, *, language=None, task="transcribe"):
                return ([dict(u) for u in english],
                        {"language": "en", "duration": 6.0, "model": "fake",
                         "task": task})

        results = interpret_module.interpret_file("x.wav", "en2zh", Chunky(english),
                                                  FakeInterpreter())
        assert results, "VAD produced no chunks"
        assert all("translation" in r for r in results)

    def test_render_interpretation(self):
        from meeting_scribe.interpret import render_interpretation
        rows = [{"start": 65.0, "text": "我们下周发布模型。",
                 "source_text": "我们下周发布模型。",
                 "translation": "We will release the model next week.",
                 "backend": "marian"}]
        markdown = render_interpretation(rows, "zh2en")
        assert "# 同声传译记录（中文 → EN）" in markdown
        assert "[01:05]" in markdown
        assert "We will release" in markdown

    def test_lecture_mode_skips_diarization_and_defaults_speaker(self):
        from meeting_scribe.minutes import lecture_mode
        # Real ASR output has no speaker key; silence gives zero VAD regions
        # and n_speakers=0 also disables clustering.
        unlabeled = [{"start": u["start"], "end": u["end"], "text": u["text"]}
                     for u in DIALOGUE]
        result = lecture_mode(np.zeros(16000, np.float32),
                              FakeTranscriber(unlabeled), language="zh")
        assert result.diarization == {}
        assert all(u["speaker"] == "SPK1" for u in result.utterances)
        assert "## 讨论脉络" in result.minutes_md

    def test_generate_minutes_with_empty_transcript(self, tmp_path):
        from meeting_scribe.minutes import generate_minutes

        class EmptyTranscriber(FakeTranscriber):
            def transcribe(self, source, *, language=None, task="transcribe"):
                self.calls.append((language, task))
                return [], {"language": "en", "duration": 0.0, "model": "fake",
                            "task": task}

        result = generate_minutes(np.zeros(16000, np.float32), EmptyTranscriber([]),
                                  n_speakers=2)
        assert result.utterances == []
        assert result.diarization == {}
        assert "未检测到明确行动项" in result.minutes_md
        assert result.transcript_md.startswith("# 转写记录")
        assert all(p.is_file() for p in result.save(tmp_path / "empty"))

    def test_interpret_file_translation_failure_marks_unavailable(self, monkeypatch):
        from meeting_scribe import interpret as interpret_module

        english = [{"start": 0.1, "end": 1.0, "text": "We will launch the model."}]
        monkeypatch.setattr("meeting_scribe.audio.read_wav",
                            lambda path: (16000, np.zeros(16000, np.float32)))
        monkeypatch.setattr(interpret_module, "energy_vad",
                            lambda samples, rate, **kwargs: [(0.0, 1.0)])

        class BrokenInterpreter:
            prefer = "auto"

            def translate_text(self, text, target, source=None):
                raise RuntimeError("translation backend down")

        results = interpret_module.interpret_file(
            "x.wav", "en2zh", FakeTranscriber(english), BrokenInterpreter())
        assert len(results) == 1
        assert results[0]["translation"] == ""
        assert results[0]["backend"] == "unavailable"
        assert results[0]["text"] == "We will launch the model."
