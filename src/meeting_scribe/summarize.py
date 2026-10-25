"""Rule-based meeting minutes: topic split, extractive summary, action items.

Works fully offline on Chinese and English transcripts. No LLM required.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

SENT_SPLIT = re.compile(r"[。！？!?]+|\n+|(?<=[.])\s+(?=[A-Z])")
WORD_RE = re.compile(r"[a-zA-Z]{2,}|[\u4e00-\u9fff]")

ACTION_PATTERNS = [
    re.compile(p, re.IGNORECASE) for p in (
        r"(?P<who>\b(?:i|we|you|he|she|小[明红]|张三|李四)\b)?.{0,12}"
        r"\b(need to|should|will|let's|have to|must)\b.{0,60}",
        r"\b(action item|todo|to-do|follow[- ]up|next step|takeaway)s?\b.{0,60}",
        r"\bby\s+(monday|tuesday|wednesday|thursday|friday|weekend|eod|eo[wd]|"
        r"next week|tomorrow|friday)\b.{0,40}",
        r"(我们需要|需要|应当|应该|要去|得去|我来|由我|负责|跟进|落实|推进|完成)"
        r"[^。！？!?]{0,50}",
        r"(截止|之前|下周|明天|本周内|月底)[^。！？!?]{0,40}",
    )
]
DEADLINE_RE = re.compile(
    r"(截止[^。！？!?,，]{0,12}|(?<![A-Za-z])(下[周一二三四五六日末]|明天|后天|"
    r"本周[^。！？!?,，]{0,6}|月底|[0-9]{1,2}\s*[日号])|by\s+"
    r"(?:monday|tuesday|wednesday|thursday|friday|weekend|eod|eow|next week|tomorrow))",
    re.IGNORECASE)
STOPWORDS_ZH_EN = set(
    "的 了 是 在 我 你 他 她 它 们 我们 你们 他们 这个 那个 什么 就 也 都 很 会 说 请 对 和 与 "
    "the a an and or of to in on for with is are was were be been this that it its "
    "we you they i he she will would can could should do does did not no yes ok okay "
    "um uh like just so then than there here what which who when where how".split())


def split_sentences(text: str) -> list[str]:
    parts = [s.strip() for s in SENT_SPLIT.split(text) if s and s.strip()]
    return parts


def tokenize(text: str) -> list[str]:
    tokens = WORD_RE.findall(text.lower())
    bigrams = []
    zh = [t for t in tokens if re.match(r"[\u4e00-\u9fff]", t)]
    for a, b in zip(zh, zh[1:]):
        bigrams.append(a + b)
    return [t for t in tokens if t not in STOPWORDS_ZH_EN] + bigrams


@dataclass
class Topic:
    index: int
    start: float
    end: float
    utterances: list[dict] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(u["text"] for u in self.utterances)


@dataclass
class ActionItem:
    speaker: str
    sentence: str
    deadline: str = ""
    at: float = 0.0


def split_topics(utterances: list[dict], *, gap_s: float = 45.0,
                 drift: float = 0.10, drift_min_gap_s: float = 10.0
                 ) -> list[Topic]:
    """New topic after a long silence, or strong keyword drift once some time
    has passed — adjacent utterances legitimately share few words, so drift
    alone never splits turn-taking."""
    topics: list[Topic] = []
    prev_tokens: set[str] = set()
    for utterance in utterances:
        tokens = set(tokenize(utterance["text"]))
        new_topic = not topics
        if topics and not new_topic:
            gap = utterance["start"] - topics[-1].end
            union = prev_tokens | tokens
            jaccard = len(prev_tokens & tokens) / len(union) if union else 0.0
            if gap > gap_s or (gap > drift_min_gap_s and len(tokens) >= 6
                               and jaccard < drift):
                new_topic = True
        if new_topic:
            topics.append(Topic(len(topics) + 1, utterance["start"],
                                utterance["end"], [utterance]))
        else:
            topics[-1].utterances.append(utterance)
            topics[-1].end = utterance["end"]
        prev_tokens = tokens
    return topics


def _score_sentence(sentence: str, freq: Counter, position: int, total: int
                    ) -> float:
    tokens = [t for t in tokenize(sentence) if len(t) > 1]
    if not tokens:
        return 0.0
    score = sum(freq[t] for t in tokens) / (len(tokens) ** 0.5)
    position_prior = 1.2 if position == 0 else (1.0 if position == total - 1 else 0.85)
    return score * position_prior


def extract_key_sentences(text: str, keep: int = 2) -> list[str]:
    sentences = split_sentences(text)
    if len(sentences) <= keep:
        return sentences
    freq = Counter(tokenize(text))
    scored = sorted(
        ((_score_sentence(s, freq, i, len(sentences)), i, s)
         for i, s in enumerate(sentences)), reverse=True)
    chosen = sorted(scored[:keep], key=lambda t: t[1])
    return [s for _, _, s in chosen]


def extract_action_items(utterances: list[dict]) -> list[ActionItem]:
    items = []
    for utterance in utterances:
        for sentence in split_sentences(utterance["text"]):
            if not any(p.search(sentence) for p in ACTION_PATTERNS):
                continue
            deadline_match = DEADLINE_RE.search(sentence)
            items.append(ActionItem(
                speaker=utterance.get("speaker", "—"), sentence=sentence,
                deadline=deadline_match.group(0) if deadline_match else "",
                at=utterance["start"]))
    return items


def build_minutes(utterances: list[dict], *, title: str = "会议纪要",
                  meta: dict | None = None, key_per_topic: int = 2,
                  with_transcript: bool = True) -> str:
    """Render the full minutes markdown, offline and deterministic."""
    meta = meta or {}
    duration = utterances[-1]["end"] if utterances else 0.0
    speakers = sorted({u.get("speaker", "SPK1") for u in utterances})
    shares = Counter(u.get("speaker", "SPK1") for u in utterances)
    topics = split_topics(utterances)
    actions = extract_action_items(utterances)

    lines = [f"# {title}", ""]
    lines.append(f"- 时长：{_fmt(duration)}　说话人：{len(speakers)} 位（"
                 + "，".join(f"{s} {shares[s]} 条" for s in speakers) + "）")
    if meta:
        extras = [f"{k}：{v}" for k, v in meta.items()]
        lines.append("- " + "　".join(extras))
    lines.append("")

    lines += [f"## 行动项（{len(actions)}）", ""]
    if actions:
        lines.append("| 负责人 | 事项 | 截止 |")
        lines.append("|---|---|---|")
        for item in actions:
            deadline = item.deadline or "—"
            lines.append(f"| {item.speaker} | {item.sentence} | {deadline} |")
    else:
        lines.append("未检测到明确行动项。")
    lines.append("")

    lines += ["## 讨论脉络", ""]
    for topic in topics:
        keys = extract_key_sentences(topic.text, keep=key_per_topic)
        lines.append(f"### 话题 {topic.index}（{_fmt(topic.start)} – {_fmt(topic.end)}）")
        for key in keys:
            lines.append(f"- {key}")
        lines.append("")

    if with_transcript:
        lines += ["## 完整转写（含说话人）", ""]
        for utterance in utterances:
            stamp = _fmt(utterance["start"])
            lines.append(f"**[{stamp}] {utterance.get('speaker', '—')}**："
                         f"{utterance['text']}")
        lines.append("")
    lines.append("> 由 meeting-scribe 规则引擎生成（话题切分 / 抽取式要点 / 行动项模式匹配）；"
                 "配置 LLM 端点后可用 `--llm` 生成润色摘要。")
    return "\n".join(lines) + "\n"


def _fmt(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    h, m = divmod(m, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
