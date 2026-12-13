<div align="center">

# Meeting Scribe

**Turn live English lectures into readable Chinese captions, and audio recordings into structured meeting minutes.**

Self-hosted real-time bilingual captions · Local ASR & MT (Whisper + MarianMT) · Diarization & action items

[![Tests](https://github.com/XiaoMa-77/meeting-scribe/actions/workflows/ci.yml/badge.svg)](https://github.com/XiaoMa-77/meeting-scribe/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/XiaoMa-77/meeting-scribe)](https://github.com/XiaoMa-77/meeting-scribe/releases)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e.svg)](LICENSE)

[中文](README.md) · [English](README_EN.md) · [Quick Start](#quick-start) · [Design](DESIGN.md) · [Deployment](deploy/README.md) · [Model Licenses](THIRD_PARTY_MODELS.md)

</div>

![Desktop live caption preview with demo text](docs/images/live-caption-desktop.png)

Meeting Scribe provides both a **browser-based real-time bilingual captioning web app** (supporting desktop and iPhone Safari) and a **CLI audio-to-minutes pipeline**. By default it runs local `faster-whisper` and `MarianMT` models on CPU int8 or GPU — no external speech or translation APIs required once models are downloaded.

## Mobile & Panel Previews

<p align="center">
  <img src="docs/images/live-caption-iphone.png" alt="Mobile live bilingual captions" width="260">
  &nbsp;&nbsp;
  <img src="docs/images/settings-panel-iphone.png" alt="Settings panel" width="260">
  &nbsp;&nbsp;
  <img src="docs/images/history-panel-iphone.png" alt="History & Markdown export" width="260">
</p>

## Key Capabilities

| Feature | Description |
| --- | --- |
| Live EN -> ZH Captions (`scribe-web`) | Browser streams 100 ms PCM chunks over WebSocket; live English preview updates ~every 4 s while finalized Chinese sentences commit cleanly without duplicate history entries |
| Sentence-Boundary Buffering | Separates streaming audio windows (max 24 s) from translation boundaries, handling ~1.2 s pauses, abbreviations, cross-window continuation, and final tail sentences |
| Meeting Minutes CLI (`scribe minutes`) | Offline transcription, lightweight NumPy MFCC speaker diarization, extractive highlights, action items, and deadlines |
| Bidirectional Interpretation (`scribe interpret`) | EN <-> ZH translation from audio files or live desktop microphone (`--live`, optional TTS `--speak`) |
| Flexible Deployment | Local CPU int8, Docker Compose (`compose.yaml`), or low-memory native Linux systemd (`deploy/README.md`) |

## Quick Start

Requires **Python 3.10+**.

```bash
git clone https://github.com/XiaoMa-77/meeting-scribe.git
cd meeting-scribe
python -m venv .venv
# Activate .venv, then install:
python -m pip install -e ".[web,asr,mt]" sacremoses zhconv
scribe-web
```

Open **http://localhost:8000** in your browser (note: mobile microphone access requires HTTPS; see [deploy/README.md](deploy/README.md)).

### CLI Examples

```bash
python -m pip install -e ".[asr,mt]"

# 2-speaker meeting minutes with diarization and action items
scribe minutes meeting.wav --speakers 2 -o out/

# Single-speaker Chinese lecture
scribe minutes lecture.wav --speakers 0 --language zh --title "Group Meeting" -o out/

# English audio -> bilingual EN/ZH transcript
scribe interpret keynote_en.wav --direction en2zh -o interp.md

# Live microphone ZH -> EN interpretation
python -m pip install -e ".[live]"
scribe interpret --live --direction zh2en
```

Optional OpenAI-compatible translation endpoints can be configured in `~/.meeting-scribe/config.json` (see [src/meeting_scribe/translate.py](src/meeting_scribe/translate.py)).

## Architecture

![Real-time caption dataflow](docs/images/live-caption-flow.svg)

See [docs/pipeline.png](docs/pipeline.png) for the offline audio pipeline and [DESIGN.md](DESIGN.md) for contracts and edge cases.

## Development & Offline Verification

```bash
python -m pip install -e ".[dev,web]"
python -m pytest tests -q
node --test tests/pcm-worklet.test.cjs
python -m compileall -q src tests
```

All CI tests run completely offline using deterministic mock ASR/MT backends without downloading weights or calling external APIs.

## Licenses

- **Meeting Scribe**: [MIT License](LICENSE) © 2026 XiaoMa-77
- **Whisper**: [OpenAI / whisper](https://github.com/openai/whisper) (MIT)
- **Helsinki-NLP EN-ZH**: [opus-mt-en-zh](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh) (Apache-2.0)
- Full provenance and notices: [THIRD_PARTY_MODELS.md](THIRD_PARTY_MODELS.md) · [NOTICE](NOTICE) · [CHANGELOG.md](CHANGELOG.md)
