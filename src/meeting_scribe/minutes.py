"""Full minutes pipeline: audio -> ASR -> diarization -> structured minutes."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .audio import TARGET_SR, energy_vad, read_wav, resample
from .diarize import (agglomerative_cluster, assign_speakers, embed_segments,
                      speaker_stats)
from .summarize import build_minutes, extract_action_items, split_topics


@dataclass
class MinutesResult:
    utterances: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    diarization: dict = field(default_factory=dict)
    minutes_md: str = ""
    transcript_md: str = ""
    action_items: list = field(default_factory=list)

    def save(self, out_dir: str | Path, base_name: str = "meeting") -> list[Path]:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        paths = [out / f"{base_name}_minutes.md", out / f"{base_name}_transcript.md"]
        paths[0].write_text(self.minutes_md, encoding="utf-8")
        paths[1].write_text(self.transcript_md, encoding="utf-8")
        return paths


def build_transcript_markdown(utterances: list[dict], meta: dict) -> str:
    lines = ["# 转写记录", ""]
    extras = "　".join(f"{k}：{v}" for k, v in meta.items() if v is not None)
    if extras:
        lines += [f"- {extras}", ""]
    for u in utterances:
        m, s = divmod(int(u["start"]), 60)
        lines.append(f"**[{m:02d}:{s:02d}] {u.get('speaker', '—')}** {u['text']}")
    return "\n".join(lines) + "\n"


def generate_minutes(source, transcriber, *, n_speakers: int | None = 2,
                     language: str | None = None, title: str = "会议纪要",
                     min_speech_s: float = 0.3) -> MinutesResult:
    """Run ASR + optional diarization and produce minutes.

    ``n_speakers=None`` lets the clusterer pick the speaker count by distance
    threshold; ``n_speakers=0`` disables diarization entirely (single voice,
    e.g. lecture recordings).
    """
    rate, samples = (read_wav(source) if isinstance(source, (str, Path))
                     else (TARGET_SR, source))
    if rate != TARGET_SR:
        samples = resample(samples, rate, TARGET_SR)
        rate = TARGET_SR

    utterances, meta = transcriber.transcribe(samples, language=language)
    result = MinutesResult(utterances=utterances, meta=meta)

    if utterances and n_speakers != 0:
        regions = energy_vad(samples, rate, min_speech_s=min_speech_s)
        if len(regions) >= max(2, n_speakers or 2):
            embeddings = embed_segments(samples, rate, regions)
            labels = agglomerative_cluster(embeddings,
                                           n_speakers=n_speakers or None)
            assign_speakers(utterances, regions, labels)
            result.diarization = {
                "regions": len(regions),
                "speakers": int(max(labels) + 1) if len(labels) else 0,
                "talk_time": speaker_stats(utterances),
            }
    for u in utterances:
        u.setdefault("speaker", "SPK1")

    result.action_items = extract_action_items(utterances)
    result.minutes_md = build_minutes(
        utterances, title=title,
        meta={"语言": meta.get("language"), "模型": meta.get("model"),
              **{f"{k} 发言": f"{v:.1f}s" for k, v in result.diarization.get(
                  "talk_time", {}).items()}})
    result.transcript_md = build_transcript_markdown(utterances, meta)
    return result


def lecture_mode(source, transcriber, *, language: str | None = None,
                 title: str = "讲座笔记") -> MinutesResult:
    """Single-speaker variant: no diarization, topic-oriented notes."""
    return generate_minutes(source, transcriber, n_speakers=0,
                            language=language, title=title)


# keep split_topics importable from here for callers/tests convenience
__all__ = ["MinutesResult", "generate_minutes", "lecture_mode",
           "build_transcript_markdown", "split_topics"]
