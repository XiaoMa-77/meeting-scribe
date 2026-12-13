<div align="center">

# 听见 · Meeting Scribe

**让英文讲座变成可读的中文字幕，让会议录音变成可用的纪要。**

自托管实时双语字幕 · 本地语音识别与翻译 · 录音转写与行动项提取

[![Tests](https://github.com/XiaoMa-77/meeting-scribe/actions/workflows/ci.yml/badge.svg)](https://github.com/XiaoMa-77/meeting-scribe/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![Release](https://img.shields.io/github/v/release/XiaoMa-77/meeting-scribe)](https://github.com/XiaoMa-77/meeting-scribe/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e.svg)](LICENSE)

[中文](README.md) · [English](README_EN.md) · [字幕预览](#界面预览) · [快速开始](#快速开始) · [设计文档](DESIGN.md) · [服务器部署](deploy/README.md) · [模型与许可](THIRD_PARTY_MODELS.md)

</div>

![桌面字幕预览，使用演示文本](docs/images/live-caption-desktop.png)

**第一次使用**　按[网页字幕安装步骤](#启动网页字幕)运行 `scribe-web`，在本机浏览器打开 http://localhost:8000 。音频会送到运行服务的机器处理，首次使用需下载模型。每 4 秒调度一次英文预览，实际延迟还取决于断句和推理时间。

## 项目简介

Meeting Scribe 面向英语讲座、学术报告和日常组会，提供网页实时字幕与命令行音频处理两种入口。

打开网页即可用手机或电脑麦克风收音：英文先以可修订预览显示，中文按句更新，历史记录可导出。处理已有录音时，可生成转写、说话人标签、会议要点和行动项，也可输出中英双语对照文本。

默认使用服务器本地的 Whisper 和 MarianMT 推理。模型下载完成后，本地处理无需调用外部语音或翻译 API；网页收音通过 HTTPS/WSS 传输至自建服务器。

## 界面预览

<p align="center">
  <img src="docs/images/live-caption-iphone.png" alt="手机端：大字中文字幕与英文对照" width="280">
</p>

*手机端示例。截图采用演示文本，不能用于判断实际识别准确率。*

<details>
<summary>查看设置与历史记录</summary>

<p align="center">
  <img src="docs/images/settings-panel-iphone.png" alt="设置：字号、动态效果与识别术语提示" width="280">
  &nbsp;&nbsp;
  <img src="docs/images/history-panel-iphone.png" alt="历史记录：双语回看与 Markdown 导出" width="280">
</p>

</details>

## 核心功能

| 功能 | 使用方式 |
| --- | --- |
| 现场英语 → 中文字幕 | 浏览器持续收音，英文预览、中文按句提交；支持 iPhone Safari |
| 舒适阅读 | 固定字幕舞台、36px 默认中文、字号调节、专注模式与可关闭的动态效果 |
| 双语记录 | 历史面板回看、Markdown 导出；预览内容不重复写入记录 |
| 录音 → 会议纪要 | 转写、轻量说话人分离、抽取式要点、行动项与截止日期 |
| 中英双向翻译 | 命令行支持音频文件和麦克风输入，可选译文朗读 |
| 本地部署 | CPU int8 推理；支持 Docker Compose 和低内存 Linux 原生部署 |

### 实时反馈与完整句子

音频传输、识别预览和译文定稿分别处理：

1. 浏览器以 100 ms 音频包持续上传，服务器保留当前语音上下文。
2. 连续讲话时约每 4 秒生成一次英文识别预览；同一段预览原位修订。
3. 已有后文支持的完整句子可以先翻译；末句结合标点与约 1.2 秒停顿确认。短暂停顿和音频窗口上限不会直接成为翻译边界。
4. 未完成的内容继续接收后文，主画面保留上一句中文。结束听讲时处理尾句，未完句在记录中注明。

时间戳按实际采样帧长度换算，尾部不足一帧的音频按真实时长计。空输入和完全落在录音开始前的切片返回空结果。

识别音频窗口最多 24 秒；缺少标点且持续过长的文本有长度上限，以控制缓存。实际字幕延迟包含等待后文、上传、排队和模型推理时间，4 秒是预览调度间隔。自动断句仍受录音质量与识别结果影响。

## 快速开始

需要 **Python 3.10+**。首次启动会下载模型，请预留网络与磁盘空间。

```bash
git clone https://github.com/XiaoMa-77/meeting-scribe.git
cd meeting-scribe
python -m venv .venv

# macOS / Linux
source .venv/bin/activate
# Windows PowerShell：.\.venv\Scripts\Activate.ps1
```

### 启动网页字幕

```bash
python -m pip install -e ".[web,asr,mt]" sacremoses zhconv
scribe-web
```

电脑浏览器打开 **http://localhost:8000**，等待“服务已就绪”，点击“开始听讲”并允许麦克风访问。可在设置中填写英文人名和专业术语，辅助识别。

手机访问需要浏览器信任的 **HTTPS**。域名、IP 证书、反向代理、Docker 和原生 systemd 部署见 [部署说明](deploy/README.md)。在线体验服务公开免登录，目前同时处理一场讲座；忙碌时页面会提示。

### 处理录音与生成纪要

```bash
python -m pip install -e ".[asr,mt]"

# 双人会议：转写、说话人标签、要点与行动项
scribe minutes meeting.wav --speakers 2 -o out/

# 单人中文讲座：关闭说话人分离
scribe minutes lecture.wav --speakers 0 --language zh --title "组会纪要" -o out/

# 英文录音 → 中英对照文本
scribe interpret keynote_en.wav --direction en2zh -o interp.md

# 桌面麦克风实时中译英；额外安装 [live]，--speak 可朗读译文
python -m pip install -e ".[live]"
scribe interpret --live --direction zh2en
```

`--speakers -1` 可按距离阈值估计说话人数。模型默认通过 `HF_ENDPOINT=https://hf-mirror.com` 下载，可用同名环境变量切换。命令行可通过 `~/.meeting-scribe/config.json` 配置 OpenAI 兼容翻译端点；配置字段见 [翻译实现](src/meeting_scribe/translate.py)。

## 工作原理

![实时字幕数据流：收音、上下文识别、整句缓冲、翻译与显示](docs/images/live-caption-flow.svg)

| 模块 | 职责 |
| --- | --- |
| [`streaming.py`](src/meeting_scribe/streaming.py) | PCM 校验、语音活动检测、有界音频窗口和可修订快照 |
| [`sentences.py`](src/meeting_scribe/sentences.py) | 整句缓冲、缩写保护、跨窗口接句与尾句处理 |
| [`web.py`](src/meeting_scribe/web.py) | WebSocket 协议、模型调度、实时预览与译文推送 |
| [`transcribe.py`](src/meeting_scribe/transcribe.py) | faster-whisper 转写，CPU int8 / GPU 推理 |
| [`translate.py`](src/meeting_scribe/translate.py) / [`compact.py`](src/meeting_scribe/compact.py) | MarianMT、可选 LLM 翻译、低内存 CTranslate2 后端 |
| [`diarize.py`](src/meeting_scribe/diarize.py) / [`summarize.py`](src/meeting_scribe/summarize.py) | MFCC 聚类说话人标签、规则式纪要与行动项 |

录音处理流程见 [整体架构图](docs/pipeline.png)；背景、接口契约、数据流与边界异常场景见 [DESIGN.md](DESIGN.md)。

## 使用说明

- **前台收音**：手机需保持网页在前台并亮屏。切后台、锁屏或音频中断时会停止并提示重新开始。
- **数据保留**：网页音频在服务器进程内短暂缓存，不主动写入录音文件。字幕保存在当前页面内存，刷新或关闭前请导出。
- **模型能力**：默认在线演示使用 Whisper base 与 MarianMT；噪声、远场收音、人名和专业术语会影响结果。术语提示辅助识别，翻译结果仍需按用途核对。
- **说话人分离**：轻量聚类面向少量说话人的轮流发言，重叠说话不适用。
- **网络流量**：16 kHz / 16-bit 单声道音频约 115 MB/小时，另有协议开销。

## 开发与验证

```bash
python -m pip install -e ".[dev,web]"
python -m pytest tests -q
node --test tests/pcm-worklet.test.cjs
python -m compileall -q src tests
```

`python -m pytest tests -q` 运行全部 Python 测试，`node --test tests/pcm-worklet.test.cjs` 验证浏览器端 PCM 降采样，`python -m compileall -q src tests` 做语法检查；也可单独运行某个模块，例如 `python -m pytest tests/test_translate.py -q`。

默认测试使用可控的识别与翻译后端（假引擎与 mock），无需下载模型、不调用外部 API，覆盖音频分段与说话人分离、整句缓冲、纪要规则、翻译后端选择与回退、WebSocket 协议（含会话上限、翻译失败与非法输入）及浏览器音频重采样。CI 在 Ubuntu / Windows、Python 3.10 / 3.12 上运行，并额外执行 CLI `--help` 冒烟检查（Windows + 3.10 组合除外）。`tests/real_model_check.py`、`tests/stream_check.py` 等为可选真实模型验收脚本，不进入 CI；浏览器交互检查见 [`tests/browser_check.py`](tests/browser_check.py)，真实模型与部署验收见 [部署说明](deploy/README.md#验收)。

## 模型与开源许可

| 组件 | 来源 | 许可 |
| --- | --- | --- |
| Whisper | [OpenAI / whisper](https://github.com/openai/whisper) | MIT |
| 英译中模型 | [Helsinki-NLP / opus-mt-en-zh](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh) | Apache-2.0 |
| Meeting Scribe | 本仓库 | [MIT](LICENSE) |

模型原始来源、转换权重与第三方声明见 [THIRD_PARTY_MODELS.md](THIRD_PARTY_MODELS.md) 和 [NOTICE](NOTICE)。版本变化见 [CHANGELOG.md](CHANGELOG.md)。
