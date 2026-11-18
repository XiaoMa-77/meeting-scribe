# 📐 听见 · Meeting Scribe · 设计文档

> 版本：v1.0 · 更新：2026-11-18
> 本文描述 `meeting-scribe` 的设计背景、架构、接口、数据流与边界/异常场景。
> 事实性内容均以本仓库 `src/meeting_scribe/`、`tests/`、`deploy/` 下的实际代码与配置为准；
> 无法从仓库内确认的部署事实、线上参数与容量数据在文末「假设与待确认」中显式列出。

---

## 1. 背景与目标

### 1.1 问题

英语讲座、学术报告与日常组会存在两类重复劳动：

1. **现场理解**：听众需要即时中文字幕，但手机浏览器直接收音、实时上传、低延迟识别与翻译涉及音频重采样、断句、可修订预览等链路；
2. **会后整理**：录音需要转写、说话人标签、讨论要点与行动项，人工整理耗时且容易遗漏截止日期。

通用云 API 方案带来外部按量费用与音频外传问题。本项目的选择是**自托管 + 本地推理**：模型下载完成后，识别与翻译在自有服务器完成，不调用外部语音/翻译 API（`README.md`、`THIRD_PARTY_MODELS.md`、`deploy/README.md`）。

### 1.2 目标

- **实时字幕**：浏览器持续收音，英文预览可修订，中文按整句提交；固定舞台原位更新，历史可导出（第 5.1 节）。
- **离线纪要**：录音 → 转写 → 轻量说话人分离 → 抽取式要点 → 行动项与截止日期，输出 Markdown（`minutes.py`、`summarize.py`）。
- **双向同传**：命令行支持音频文件与麦克风实时模式；ZH→EN 走 Whisper `task="translate"`，EN→ZH 走 MarianMT/LLM（`interpret.py`）。
- **可自托管**：CPU int8 推理，提供 Docker Compose 与低内存 Linux 原生部署；默认同时只处理一场讲座（`deploy/README.md`、`web.py` 的 `Settings.max_sessions`）。
- **可验证**：识别/翻译后端可注入假实现，测试不下载模型、不调用外部 API（第 8 节）。

### 1.3 非目标

- 不做账号系统与访问口令：网站公开免登录，任何访问者可开始听讲；会话上限与限流用于保护服务而非鉴权（`deploy/README.md`、`web.py`）。
- 不做精确的重叠说话人分离：`diarize.py` 面向 2–4 人轮流发言，重叠说话不适用（`README.md`）。
- 不把识别内容当 HTML 渲染，不主动写录音文件；字幕仅保存在页面内存，刷新即丢失（`static/app.js`、`deploy/README.md`）。
- 不保证自动断句与翻译质量覆盖噪声、远场、专业术语场景；术语提示只辅助识别，译文仍需按用途核对（`README.md`）。

---

## 2. 总体架构

系统由两条主线组成：**实时字幕链**（浏览器 ↔ FastAPI）与**离线文件链**（CLI → 音频/ASR/纪要/同传模块），二者共用 `audio.py`、`transcribe.py`、`translate.py` 等底层能力。

```
   实时字幕链
   ┌──────────────┐  PCM16 100ms 包 / WSS   ┌──────────────────────────────────────────┐
   │ 浏览器 Safari │ ───────────────────────► │ web.py  FastAPI                          │
   │ static/app.js │                         │  · 源校验 / 会话上限 / IP 限流            │
   │ pcm-worklet.js│ ◄─────────────────────── │  · Segmenter → CaptionEngine             │
   └──────────────┘  preview/transcript/     │  · SentenceBuffer → 推送译文              │
                     translation/stopped     └─────────────┬────────────────────────────┘
                                                            │ numpy 数组 / 文本
   ┌────────────────────────────────────────────────────────▼────────────────────────────┐
   │ streaming.py 音频窗口 → transcribe.py Whisper → sentences.py 整句 → translate.py 译文│
   └─────────────────────────────────────────────────────────────────────────────────────┘

   离线文件链
   ┌──────────┐    ┌──────────────┐    ┌───────────────────┐    ┌──────────────────────┐
   │ cli.py   │──► │ audio.py     │──► │ transcribe.py     │──► │ minutes.py / interpret│
   │ scribe   │    │ WAV/重采样/VAD│    │ faster-whisper    │    │ diarize / summarize   │
   └──────────┘    └──────────────┘    └───────────────────┘    └──────────┬───────────┘
                                                                          │ Markdown 落盘
                                                              ┌───────────▼───────────┐
                                                              │ translate.py / compact│
                                                              │ MarianMT / LLM / CTranslate2│
                                                              └───────────────────────┘
```

### 2.1 模块职责

| 模块 | 文件 | 职责（依据代码） |
|---|---|---|
| 音频基础 | `src/meeting_scribe/audio.py` | 16-bit PCM WAV 读写、FFT 抗混叠重采样、帧能量、自适应能量 VAD 与按秒切片；仅依赖 numpy |
| 流式分段 | `src/meeting_scribe/streaming.py` | `Segmenter` 校验 100 ms PCM16 包，按采样时钟维护 ≤24 s 有界窗口；4 s 预览、1.2 s 停顿收句，产出可修订/终态 `AudioChunk` |
| 整句缓冲 | `src/meeting_scribe/sentences.py` | `SentenceBuffer` 用 `SequenceMatcher` 映射已提交词边界，处理 ASR 修订、缩写/小数点保护、跨窗口接句、无标点上限与尾句 |
| Web 服务 | `src/meeting_scribe/web.py` | FastAPI 入口：`/`、`/health`、`/ws/captions`、`/static`；安全响应头、Origin 校验、会话上限、IP 限流、背压与推理锁 |
| 语音识别 | `src/meeting_scribe/transcribe.py` | `Transcriber` 封装 faster-whisper；CPU int8 / GPU float16；自解码 16 kHz 重采样；中文繁转简（zhconv 可选） |
| 文本翻译 | `src/meeting_scribe/translate.py` | `Interpreter` 按语言自动选后端：MarianMT → LLM 回退；`LLMTranslator` 读取 `~/.meeting-scribe/config.json` 的 OpenAI 兼容端点 |
| 低内存翻译 | `src/meeting_scribe/compact.py` | `CompactMarianTranslator` 用 CTranslate2 int8 + SentencePiece 跑已转换的 en→zh Marian，不常驻 PyTorch |
| 说话人分离 | `src/meeting_scribe/diarize.py` | MFCC 均值/方差声纹、余弦距离凝聚聚类、时间重叠归属与发言时长统计；无模型下载 |
| 纪要规则 | `src/meeting_scribe/summarize.py` | 话题切分（长停顿 + 保守关键词漂移）、抽取式要点、行动项模式匹配与中英截止日期提取 |
| 纪要编排 | `src/meeting_scribe/minutes.py` | 串联 WAV→ASR→VAD→聚类→规则引擎，产出 `MinutesResult`（纪要/转写/行动项/统计）并落盘 |
| 同传 | `src/meeting_scribe/interpret.py` | 文件批量模式（VAD 分块 + 整句重分句后翻译）与麦克风实时模式（VAD 触发 + 可选 TTS） |
| CLI | `src/meeting_scribe/cli.py` | `scribe minutes / transcribe / interpret` 子命令，`--speakers -1` 自动估计人数，Windows 控制台 UTF-8 兼容 |
| 静态前端 | `src/meeting_scribe/static/*` | `index.html` 页面骨架，`app.js` 状态机与 WebSocket 协议，`pcm-worklet.js` 低通滤波降采样，`style.css`/`effects.js` 样式与动效 |
| 部署 | `deploy/`、`Dockerfile`、`compose.yaml` | Docker Compose、Caddy/Nginx 反代与 HTTPS、systemd 单元、原生低内存安装脚本 |
| CI | `.github/workflows/ci.yml` | Ubuntu/Windows × Python 3.10/3.12（排除 Windows+3.10）运行离线测试、CLI 冒烟、compileall 与 Node 测试 |

---

## 3. 数据模型与协议

### 3.1 内部数据结构

| 结构 | 定义处 | 字段 / 说明 |
|---|---|---|
| `AudioChunk` | `streaming.py` | `start`（秒）、`samples`（float32）、`final`、`reason`（`preview`/`silence`/`limit`/`stop`） |
| `Sentence` | `sentences.py` | `text`、`start`、`complete`；尾句与无标点上限句标记为 `complete=False` |
| utterance（`dict`） | `transcribe.py` / `minutes.py` / `interpret.py` | `start`、`end`、`text`；经分离后增加 `speaker`（`SPK1`…）；同传增加 `source_text`、`translation`、`backend` |
| `MinutesResult` | `minutes.py` | `utterances`、`meta`、`diarization`、`minutes_md`、`transcript_md`、`action_items`；`save()` 写 `{base}_minutes.md` 与 `{base}_transcript.md` |
| `Settings` | `web.py` | `model`、`device`、`translator`、`threshold`、`max_sessions`，由 `from_env()` 读取环境变量 |
| `readiness` | `web.py` | 进程内字典：`status`（`loading`/`ready`/`error`）与 `error` 文案，`/health` 直接返回 |

### 3.2 配置与环境变量

| 变量 | 读取处 | 默认值 / 用途 |
|---|---|---|
| `SCRIBE_MODEL` | `web.Settings.from_env` | `small`；Whisper 模型尺寸 |
| `SCRIBE_DEVICE` | `web.Settings.from_env` | `cpu`；CPU 用 int8，否则 float16 |
| `SCRIBE_TRANSLATOR` | `web.Settings.from_env` | `marian`；`ctranslate2` 时改走 `compact.py` |
| `SCRIBE_VAD_THRESHOLD` | `web.Settings.from_env` | `0.008`；`Segmenter` 能量阈值 |
| `SCRIBE_MAX_SESSIONS` | `web.Settings.from_env` | `1`；并发讲座上限 |
| `SCRIBE_MT_MODEL_DIR` | `CaptionEngine.prepare` | `ctranslate2` 模式的模型目录，缺失时 `KeyError` |
| `SCRIBE_CPU_THREADS` | `CaptionEngine.prepare` / `compact.py` | `4` / `2`；PyTorch 与 CTranslate2 线程数 |
| `HF_ENDPOINT` | `transcribe.py` / `translate.py` | `setdefault` 为 `https://hf-mirror.com` |
| `~/.meeting-scribe/config.json` | `LLMTranslator` | `base_url`、`api_key`、`model` 三项必填 |

### 3.3 WebSocket 消息契约（`/ws/captions`）

| 方向 | 消息 | 说明 |
|---|---|---|
| 客户端→服务端 | `{"type":"start","sample_rate":16000,"terms":"..."}` | 首帧；`terms` 为 ≤1000 字符的识别术语提示 |
| 客户端→服务端 | binary | 小端 PCM16 单声道 16 kHz 数据帧，单帧 ≤3200 字节（100 ms） |
| 客户端→服务端 | `{"type":"stop"}` | 结束收音，服务端冲刷尾句后关闭 |
| 服务端→客户端 | `{"type":"status"}` / `{"type":"ready"}` | 模型准备中 / 可开始上传 |
| 服务端→客户端 | `{"type":"preview","text":"..."}` | 可修订的英文预览，不写入历史 |
| 服务端→客户端 | `{"type":"transcript","id","start","text","complete"}` | 英文整句，`id` 单调递增 |
| 服务端→客户端 | `{"type":"translation","id","text","latency"}` | 中文译文；失败时为 `{"text":"","error":"本句翻译失败，英文已保留"}` |
| 服务端→客户端 | `{"type":"stopped"}` / `{"type":"error","message"}` | 正常结束 / 拒绝或异常 |
| 关闭码 | `1008` / `1013` / `1011` / `1000` | 非法来源或参数 / 忙碌或过载 / 处理失败 / 正常停止 |

---

## 4. 接口设计

### 4.1 CLI

| 命令 | 参数（来自 `build_parser`） | 行为 |
|---|---|---|
| `scribe minutes AUDIO` | `--model`、`--device`、`--language`、`--speakers`（默认 2，0=不分人，-1=自动）、`--title`、`-o/--out` | `generate_minutes` → 保存纪要/转写 Markdown，打印说话人数与行动项数 |
| `scribe transcribe AUDIO` | 公共参数 + `--lecture`、`-o` | `--lecture` 走 `lecture_mode`（不分人）；否则 `n_speakers=-1` 自动估计 |
| `scribe interpret [AUDIO]` | `--direction en2zh\|zh2en`、`--live`、`--speak`、`--prefer auto\|marian\|llm`、`-o` | 有音频则批量同传并输出 Markdown；省略音频或 `--live` 则进入麦克风实时模式 |
| `scribe-web` | 无 | `uvicorn.run("meeting_scribe.web:app", host=0.0.0.0, port=8000, ws_max_size=4096, ws_max_queue=8)` |

`main()` 捕获 `RuntimeError` 打印「错误：…」并返回退出码 2，用于依赖缺失等友好提示（`cli.py`）。

### 4.2 Web API（`web.py`）

| 方法 | 路径 | 返回 | 说明 |
|---|---|---|---|
| `GET` | `/` | `static/index.html` | 页面入口 |
| `GET` | `/health` | `{"status","error"}` | 存活探针：模型下载期间仍返回 200，`status` 为 `loading`/`ready`/`error` |
| `WS` | `/ws/captions` | 见 3.3 节 | 字幕流；Origin 必须与 Host 一致，否则关闭 1008 |
| `GET` | `/static/*` | 静态文件 | `StaticFiles` 挂载；响应带统一安全头 |

中间件为所有 HTTP 响应写入 `X-Content-Type-Options`、`Referrer-Policy`、`Cache-Control`、`Permissions-Policy: microphone=(self), camera=()` 与 CSP（`default-src 'self'`，`connect-src 'self'`，`frame-ancestors 'none'` 等）。

并发与背压：每个来源 IP 60 秒内最多 8 次连接尝试；`max_sessions` 满时返回 1013；音频队列 `maxsize=4`，满时丢弃非终态预览块，终态块无法入队则返回 1013 并提示降低模型大小；推理通过 `inference()` 用 `asyncio.shield` 包裹 `to_thread`，取消时等待原生线程退出后再释放锁（`web.py:103-112`）。

### 4.3 静态前端

| 文件 | 职责 |
|---|---|
| `static/index.html` | 字幕舞台、输入框、历史/设置对话框、模型许可说明 |
| `static/app.js` | 状态机 `idle → starting → recording → draining → cleaning → idle`；`/health` 轮询（15 s）；WebSocket 收发；历史最多 200 句；Markdown 导出；字号/动效/专注模式偏好持久化 |
| `static/pcm-worklet.js` | `AudioWorkletProcessor`：63 抽头 FIR 低通后降采样到 16 kHz，输出小端 PCM16 100 ms 包与音量等级 |
| `static/style.css`、`effects.js` | 响应式布局、36px 默认中文字幕、粒子与光晕动效（可关闭、尊重系统减少动态偏好） |

前端在 `start()` 中校验 `window.isSecureContext` 与 `navigator.mediaDevices.getUserMedia`，分别处理 `NotAllowedError`/`NotFoundError`/`NotReadableError`；上传前检查 `socket.readyState` 与 `bufferedAmount > 16000*2*3`，防止字幕持续落后（`app.js:175-262`）。

---

## 5. 数据流

### 5.1 实时字幕链

```
浏览器 app.js
  → getUserMedia + AudioWorklet 低通降采样
  → WSS /ws/captions：{"type":"start", sample_rate:16000, terms}
  → web.py 校验 origin / start / terms / 会话数 → ready
  → 二进制 PCM 包 → Segmenter.push()
      ├─ 静音：保留最近 3 个前导包（lead），不发消息
      ├─ 讲话 ≥4 s 且发声 ≥0.2 s：产出 preview AudioChunk（final=False）
      ├─ 静音 ≥1.2 s 或窗口 ≥24 s：flush 产出终态 AudioChunk
      └─ {"type":"stop"}：flush 尾块 + 入队 None
  → process()：非终态且队列非空时跳过旧预览（新快照覆盖）
  → CaptionEngine.transcribe(samples, terms) → 英文文本
  → SentenceBuffer.update(text, start, final, reason)
      ├─ 稳定句 → transcript 消息（id/start/complete）
      └─ preview 文本 → preview 消息（可修订，不入历史）
  → CaptionEngine.translate(sentence.text) → translation 消息（含 latency）
  → 前端：transcript 建行 → translation 原位填充；stopped 结束场次
```

关键常量均在代码中：`RATE=16000`、预览阈值 `RATE*4`、停顿 `RATE*1.2`、窗口上限 `RATE*24`、最少发声 `RATE*0.2`（`streaming.py`）；无标点文本达到 1200 字符或 220 词时输出 `complete=False` 的尾句（`sentences.py:116-120`）。

### 5.2 离线纪要链

```
cli.py scribe minutes AUDIO [--speakers N]
  → minutes.generate_minutes()
      → audio.read_wav → （非 16 kHz）resample（FFT 抗混叠）
      → transcribe.transcribe(samples) → utterances[{start,end,text}] + meta
      → 若 n_speakers != 0 且 VAD 语音区数 ≥ max(2, n_speakers or 2)：
            energy_vad → embed_segments（MFCC 均值/方差）
            → agglomerative_cluster（指定人数或距离阈值 0.35）
            → assign_speakers（最大时间重叠）→ speaker_stats
        否则全部 utterance 默认 SPK1
      → summarize.extract_action_items → 行动项 + 截止日期
      → summarize.build_minutes → 话题切分 + 抽取式要点 + 完整转写
      → MinutesResult.save → *_minutes.md / *_transcript.md
```

`transcribe` 子命令走 `lecture_mode` 或自动人数；`interpret` 子命令走下一条链路。

### 5.3 同传链（`interpret.py`）

```
interpret_file(source, direction, transcriber, interpreter)
  → read_wav / resample → energy_vad → 按 1.6 s 间隔合并呼吸组
  ├─ ZH→EN 且 prefer != "marian"：
  │     transcribe(piece, task="translate") 直接得英文（离线）
  │     + transcribe(piece, language="zh") 按时间中点对齐原文
  │     → backend = "whisper-translate"
  └─ EN→ZH 或 prefer == "marian"：
        transcribe(piece, language=source) → 合并为整句（正则按句末标点切分）
        → interpreter.translate_text(sentence, target, source)
        → 异常时 translation="" 且 backend="unavailable"
live(...)：sounddevice.InputStream → 队列 → energy_vad 触发 → _flush() → 转写/翻译/可选 TTS
```

---

## 6. 边界与异常场景

| # | 场景 | 处理策略（依据代码） |
|---|---|---|
| 1 | 非 16-bit PCM WAV / 损坏音频 | `audio.read_wav` 抛 `ValueError`；CLI 的 `RuntimeError` 捕获只覆盖依赖缺失，其他异常向上冒泡 |
| 2 | 高采样率输入（如 22 kHz TTS） | `resample` 先做 FFT 低通再插值，避免高频折叠破坏识别；低通截止为 `dst_rate/2 * 0.94`（`audio.py:39-57`） |
| 3 | 浏览器无麦克风权限 / 无设备 / 被占用 | `app.js` 映射 `NotAllowedError`/`NotFoundError`/`NotReadableError` 为中文提示并停止 |
| 4 | 非安全上下文（http/IP 未授信） | `app.js` 提示使用 HTTPS + Safari，不发起收音 |
| 5 | WebSocket Origin 与 Host 不一致 | 接受前关闭 1008，不运行推理（`web.py:151-154`） |
| 6 | start 消息非法（非 dict / sample_rate≠16000 / terms 非字符串或 >1000） | `error` + 1008；术语提示单独限长 |
| 7 | 音频包无效（空包 / 奇数字节 / >3200 字节） | `Segmenter.push` 抛 `ValueError`，连接层回 `error` 并关闭 |
| 8 | 流式断连 / 切后台 / 锁屏 / 音频轨道中断 | `socket.onclose`、`visibilitychange`、`context.onstatechange`、`track.ended` 均调用 `interrupt()`：关连接、释放音频、未译句标记错误、保留已有记录并提示重开 |
| 9 | 模型加载失败 | `load_models()` 捕获异常置 `readiness=error`；`/health` 返回错误文案；新会话收到 1013 拒绝 |
| 10 | 翻译异常 / 超时 | Web：`emit()` 捕获后发 `translation` 错误并保留英文；文件同传：该句 `backend="unavailable"`；实时同传：打印 `[translate error]` 并跳过该窗口；`LLMTranslator.translate` 自身设 `timeout=60.0` 且 `raise_for_status()`，异常向调用方传播 |
| 11 | 并发超过 `max_sessions`（默认 1） | 1013 +「服务器正在处理另一场讲座」；断连后 `finally` 必然释放会话 |
| 12 | 同 IP 60 秒内连接 ≥8 次 | 以默认关闭码 1008 拒绝，文案「尝试过于频繁，请一分钟后重试」 |
| 13 | 客户端上传过快 / 服务处理跟不上 | 浏览器 `bufferedAmount` 超阈值即中断提示；服务端队列满时丢弃非终态预览，终态入队失败则 1013 提示降低模型大小 |
| 14 | 推理被取消而原生线程仍在运行 | `inference()` 用 `shield` + `await task`，保留锁直至线程退出，避免第二个会话并发加载模型 |
| 15 | 长音频 / 持续讲话无停顿 | 24 s 窗口按 `limit` 冲刷；`SentenceBuffer` 不把 ASR 因截断补的句号当完整边界，尾句与下一窗口接续 |
| 16 | 无标点长文本 / 停止时尾句 | 达 1200 字符或 220 词时输出 `complete=False`；停止时 `flush()` 保留尾句，前端与导出标记「未完句」 |
| 17 | 说话人分离不可用 | VAD 语音区不足 2 段或 `--speakers 0` 时跳过聚类，utterance 默认 `SPK1`；`-1` 由距离阈值自动估计；重叠说话不适用 |
| 18 | 中文繁体输出 / Windows 控制台编码 | Whisper 中文经 `_to_simplified`（zhconv 可选）；CLI 对非 UTF-8 且非 CJK 原生编码的流调用 `reconfigure(encoding="utf-8")` |
| 19 | 前端注入风险 | 所有识别/译文用 `textContent` 写入；CSP 限制脚本来源；术语提示在前后端均限长 1000 字符 |
| 20 | 隐私模式禁用存储 | `sessionStorage`/`localStorage` 读写全部 `try/catch`，偏好不持久化但不影响功能 |
| 21 | 缺 `[asr]` / `[mt]` / `[live]` 依赖 | 分别抛带 `pip install "meeting-scribe[...]"` 提示的 `RuntimeError`/`TranslationUnavailable`/`sys.exit`；CLI 统一返回码 2 |
| 22 | Marian 不可用 / 未配置 LLM | `Interpreter` 先试 Marian，`TranslationUnavailable` 后回退 LLM；两者皆无则抛出含安装与配置建议的错误 |
| 23 | `ctranslate2` 模式未设模型目录 | `CaptionEngine.prepare` 直接读 `os.environ["SCRIBE_MT_MODEL_DIR"]`，缺失触发 `KeyError` 并被 `load_models` 记为模型加载失败 |

---

## 7. 安全与隐私

- **传输与权限**：语音需 HTTPS/WSS；`Permissions-Policy` 仅允许 self 使用麦克风，禁用摄像头；CSP 限制脚本/样式/连接来源（`web.py` 中间件）。
- **来源与滥用防护**：Origin 与 Host 必须一致；每 IP 60 秒 8 次限流；全局会话上限；队列背压明确拒绝而非静默丢音频。
- **数据留存**：音频只在服务进程内短暂缓存，不写文件；字幕只在浏览器页面内存，刷新/关闭丢失，需主动导出 Markdown（`deploy/README.md`）。
- **本地推理**：默认 Whisper + MarianMT/CTranslate2 在自有服务器执行，不调用按量 API；`LLMTranslator` 是**可选**外部端点，配置后译文会发往该端点，需自行评估数据流向（`translate.py`、`THIRD_PARTY_MODELS.md`）。
- **公开访问**：网站免登录，任何可访问者都能占用唯一会话；这是刻意设计，依赖限流与会话上限保护（见第 9 节待确认项）。

---

## 8. 测试策略

| 层次 | 文件 | 覆盖 |
|---|---|---|
| 音频与分离 | `tests/test_audio_diarize.py` | WAV 往返、非 PCM16 拒绝、FFT 重采样长度、VAD 语音块/纯静音、合成双说话人 MFCC 聚类与重叠归属 |
| 流式分段 | `tests/test_web.py`、`tests/test_sentence_captions.py` | 无效音频包、前导静音、短点击忽略、24 s 窗口、4 s 预览、1.2 s 收句、可修订预览 |
| 整句缓冲 | `tests/test_sentence_captions.py` | 快照修订、缩写/小数点保护、跨窗口接句、`limit` 不切句、尾句 `complete=False`、无标点上限、空识别不覆盖旧预览 |
| 纪要规则 | `tests/test_summarize_minutes.py` | 中英分句、分词、行动项与中英截止日期、话题切分、要点抽取、Markdown 结构、空输入 |
| 翻译后端 | `tests/test_translate.py` | 语言检测、identity/noop、Marian 优先、LLM 回退、双后端皆失败、配置缺失/不全、不支持的语言对 |
| 低内存翻译 | `tests/test_compact.py` | mock `ctranslate2`/`sentencepiece`：拼接 `</s>`、未知词映射 `<unk>`、去特殊 token、仅 en→zh |
| Web 协议 | `tests/test_web.py` | 假引擎端到端、Origin 拒绝、模型/翻译失败、会话上限与重连、非法 start/音频、断连不泄漏推理锁、预览修订与尾句处理 |
| 浏览器音频 | `tests/pcm-worklet.test.cjs` | Node `vm` 加载 worklet：16k/44.1k/48k 降采样、小端 PCM、高频抗混叠、stop 冲刷 |
| 一键验证 | CI `.github/workflows/ci.yml` | `pytest tests -q`、CLI `--help`、`compileall`、`node --test` |

测试均为离线：模型通过假识别/翻译引擎或 `monkeypatch` 替换，网络端点不实际调用。运行命令：

```bash
python -m pip install -e ".[dev,web]"
python -m pytest tests -q
node --test tests/pcm-worklet.test.cjs
python -m compileall -q src tests
```

`tests/real_model_check.py`、`tests/compact_model_check.py`、`tests/stream_check.py`、`tests/browser_check.py`、`tests/deployed_browser_check.py` 是**可选**人工验收脚本，需真实模型/浏览器/已部署服务，不进入 CI（文件命名不以 `test_` 开头）。

---

## 9. 假设与待确认

以下内容无法仅凭仓库内代码确认，标注为假设，部署或对外说明前请人工复核：

1. **线上模型尺寸**：`Settings` 默认 `small`；`README.md` 称在线演示使用 Whisper base，`deploy/README.md` 建议低配用 `base`/`base.en`。线上实际取值取决于部署环境变量，**待确认**。
2. **线上翻译后端**：代码默认 `translator="marian"`，但低内存部署文档描述 `ctranslate2` 路径。线上 `SCRIBE_TRANSLATOR` 实际取值未在仓库中固定，**待确认**。
3. **并发会话数**：默认值 `max_sessions=1` 与 README「同时处理一场讲座」一致，但线上是否显式覆盖该环境变量无法从仓库确认，**假设**沿用默认，实际以部署环境为准。
4. **端到端延迟**：4 s 预览间隔、1.2 s 停顿、24 s 窗口是代码常量；实际字幕延迟还包含上传、排队与推理时间，依赖硬件与网络，`deploy/README.md` 也要求现场实测，**待确认**。
5. **可选运行依赖**：`zhconv`、`sacremoses` 出现在 README 安装示例与繁转简/分词实现中，但未列入 `pyproject.toml` 正式依赖，生产是否安装**待确认**（不安装时 `_to_simplified` 静默返回原文）。
6. **LLM 端点**：配置字段来自 `LLMTranslator` 读取的 `base_url`/`api_key`/`model`；实际端点兼容性、网络出口策略与数据合规需按部署方政策确认。默认路径不调用外部 API。
7. **`SCRIBE_ACCESS_TOKEN`**：`tests/test_web.py` 有 `monkeypatch.delenv("SCRIBE_ACCESS_TOKEN")` 的历史写法，但当前 `web.py` 并未读取该变量；按当前代码网站无鉴权。**假设**该变量为早期鉴权方案的遗留，实际行为以代码为准。
8. **说话人分离真实准确率**：仓库仅有合成信号测试；真实 2–4 人会议室、远场与重叠说话下的效果需在现场验收，`diarize.py` 注释已声明重叠说话不适用。
9. **测试数量**：`CHANGELOG.md` 记录「测试 33 项」，为历史计数；当前用例已增长，实际数量以 CI/本地 `pytest` 运行结果为准。
