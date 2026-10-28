# 模型引用与开源声明

本项目的现场讲座字幕部署使用以下第三方模型。感谢原作者提供开放模型和推理工具。

| 环节 | 引用模型 | 提供方 | 模型许可 | 原始来源 |
| --- | --- | --- | --- | --- |
| 英文语音识别 | **Whisper base** | OpenAI | MIT License | [Whisper 项目](https://github.com/openai/whisper)、[Whisper base 模型卡](https://huggingface.co/openai/whisper-base)、[许可证](https://github.com/openai/whisper/blob/main/LICENSE) |
| 英文到中文翻译 | **Helsinki-NLP/opus-mt-en-zh（MarianMT）** | Helsinki-NLP | Apache License 2.0 | [模型卡与权重](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh)、[Apache 2.0 正文](https://www.apache.org/licenses/LICENSE-2.0) |

## 本项目如何使用

- 服务器将讲座音频交给 Whisper base，得到英文文字；识别由 faster-whisper/CTranslate2 执行，使用 CPU INT8 推理。
- 部署使用的 Whisper 转换权重来自 [Systran/faster-whisper-base](https://huggingface.co/Systran/faster-whisper-base)，底层识别模型为 OpenAI Whisper base。
- 英文文字由 Helsinki-NLP/opus-mt-en-zh（MarianMT）翻译成中文。为适配小内存服务器，模型预先转换成 CTranslate2 INT8 格式，分词使用 SentencePiece。
- 模型权重和本机缓存不提交到本仓库。模型文件可按部署文档下载或在开发机转换后上传。
- 当前网页推理在自有服务器执行，不调用按 Token 或分钟收费的外部模型 API。

## 许可说明

Whisper 的代码和模型权重由 OpenAI 以 MIT License 发布；其许可包含 `Copyright (c) 2022 OpenAI`。Helsinki-NLP 的模型卡将 opus-mt-en-zh 标注为 `apache-2.0`。

本项目自身的 MIT 许可见 [LICENSE](LICENSE)。第三方模型及依赖保留各自许可；重新分发时应保留对应的版权、许可与归属声明。
