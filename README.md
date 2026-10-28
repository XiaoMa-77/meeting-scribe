# meeting-scribe · 录音到纪要，再到中英同传

## iPhone 现场讲座实时字幕（新增）

手机 Safari 持续收音，服务器识别英文并返回中文字幕。最新一句固定在字幕舞台原位更新，不再向下堆叠；中文默认大字显示，支持字号调整、专注模式、历史回看与导出，以及可关闭的粒子和音量光效。网站公开使用，无需登录；当前版本按前台亮屏使用设计。

部署、使用与验收见 [部署说明](deploy/README.md)。网页入口为 `scribe-web`，依赖扩展为 `[web]`，真实推理还需 `[asr,mt]`。原有命令行功能保留。

### 模型引用

当前服务器的英文识别使用 **Whisper base**（OpenAI，MIT License）；英译中使用 **Helsinki-NLP/opus-mt-en-zh（MarianMT）**（Helsinki-NLP，Apache License 2.0）。两者在服务器本地推理。原始来源、转换权重与许可说明见 [模型引用与开源声明](THIRD_PARTY_MODELS.md) 和 [NOTICE](NOTICE)。页面设置中也提供模型来源链接。

[![Tests](https://github.com/XiaoMa-77/meeting-scribe/actions/workflows/ci.yml/badge.svg)](https://github.com/XiaoMa-77/meeting-scribe/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

给研究生与工程师的本地语音流水线：**讲座/组会录音 → 转写 + 说话人分离 + 行动项纪要**，外加 **中英同声传译**（批量与实时麦克风两种模式）。设计取向是"本地优先"——CPU int8 推理、说话人分离不依赖 pyannote/HF token、LLM 只是可选增强，在无网环境核心功能照常工作。

[原项目架构图](https://github.com/XiaoMa-77/meeting-scribe/blob/main/docs/pipeline.png)

## 快速开始

```bash
pip install -e ".[asr,mt]"        # 转写 + 离线翻译；zhconv 可选（中文繁转简）

# 会议纪要：转写 + 说话人分离 + 行动项（默认 2 人，--speakers -1 自动估计）
scribe minutes meeting.wav --speakers 2 -o out/

# 讲堂录音（单人）：--speakers 0 关闭分离
scribe minutes lecture.wav --speakers 0 --language zh --title "组会纪要" -o out/

# 中英同传（文件批量 / 麦克风实时）
scribe interpret keynote_en.wav --direction en2zh -o interp.md
scribe interpret --live --direction zh2en          # 实时；--speak 朗读译文
```

模型下载默认走 `HF_ENDPOINT=https://hf-mirror.com`（可在环境变量覆盖回官方源）。

## 真实运行证据（Windows SAPI 双声音合成会议）

用系统自带的两 个 TTS 声音（Zira / Huihui）构造了一段 65 秒双人英文会议与一段中文组会录音，端到端实测：

| 场景 | 结果 |
|---|---|
| 双人英文会议（Zira+Huihui 交替 4 轮） | 说话人正确分为 2 组且与真实轮次完全对应；行动项 4 条（含 "by Friday"、"by Wednesday" 截止） |
| 中文组会（Huihui，small 模型） | "视觉模型的精度已经达到92%" 等整句转写基本无误；行动项 2 条，截止日期"下周/明天"正确提取 |
| EN→ZH 同传（文件模式） | whisper 转写 → MarianMT 整句翻译，双语对照输出 |
| ZH→EN 同传（文件模式） | whisper `task=translate` 语音直出英文，纯离线，另跑一次中文转写保留原文 |

已如实记录的局限（详见 `CHANGELOG`）：whisper `base` 对该 TTS 中文识别误差明显，`small` 基本正确但仍有同音字错误（"基线"→"机械"）；Marian `opus-mt` 是 2018 年模型，术语直译明显（"transformer"→"变压器"），生产质量建议配置 LLM 端点（`--prefer llm`）。另有一个值得记录的工程坑：**22.05kHz→16kHz 若用线性插值重采样，高频混叠会彻底毁掉 whisper 的中文识别**（英文却基本幸存），本项目用 FFT 低通抗混叠重采样解决。

## 架构与设计决策

- **转写**（`transcribe.py`）：faster-whisper int8；WAV 由自研 `wave` 读取器解码（绕开 faster-whisper 的 PyAV 解码器与新版 `av` 的兼容问题，并统一重采样路径）；中文输出可选繁转简。
- **说话人分离**（`diarize.py`）：纯 numpy——MFCC（自实现 mel 滤波组 + DCT）均值方差声纹 + 余弦距离凝聚聚类 + 时间重叠归属。定位 2-4 人会议/讲座，重叠说话不适用；`--speakers -1` 按距离阈值自动估人数。
- **纪要规则引擎**（`summarize.py`）：话题切分（>45s 停顿，或 >10s 后的关键词漂移——相邻发言天然少共词，故漂移永不单独切分）；抽取式要点（词频 + 位置先验）；行动项双语模式匹配 + 截止日期提取（中文日期匹配不能带英文词边界 lookbehind，"在本周五之前"里"在"是 `\w`）。
- **同传**（`interpret.py` / `translate.py`）：文件模式 VAD 分块后**整句缓冲再翻译**（whisper 按停顿切段，半句直译质量塌方）；ZH→EN 用 whisper `task=translate` 从语音直出英文（离线零依赖），EN→ZH 用 MarianMT 或 LLM；实时模式 sounddevice 流 + VAD 收句 + 可选 pyttsx3 朗读。
- **LLM 可选**：`~/.meeting-scribe/config.json` 配置 OpenAI 兼容端点；不配置时一切功能可用（EN→ZH 依赖 `[mt]` 离线模型）。

## 测试

```bash
pip install -e ".[dev]"
python -m pytest tests -q        # 33 项，全部离线
```

测试不下载任何模型：合成双音色伪语音验证 MFCC 聚类正确分组；Fake ASR/翻译后端验证纪要与同传管线；VAD/重采样/说话人归属均有数值断言。CI 在 Ubuntu 与 Windows 的 Python 3.10/3.12 上跑同一套测试 + CLI 冒烟 + compileall。

## 许可证

[MIT](LICENSE) © 2026 XiaoMa-77
