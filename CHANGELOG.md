# Changelog

## 0.1.0 (2026-10-26)

首个版本：录音 → 纪要 → 中英同传的本地流水线。

- 转写：faster-whisper（int8 CPU），HF_ENDPOINT 默认 hf-mirror；自研 WAV 解码与
  FFT 抗混叠重采样（线性插值重采样会把 22kHz 高频折叠进语音频带，实测会
  毁掉 whisper 的中文识别）；中文输出自动繁转简（zhconv 可选）。
- 说话人分离：纯 numpy 实现——MFCC 统计声纹 + 余弦距离凝聚聚类 +
  时间重叠归属；无 pyannote/HF token/模型下载；支持指定人数或按阈值自动估计。
- 纪要规则引擎：话题切分（长停顿 + 保守关键词漂移）、抽取式要点
  （词频打分 + 位置先验）、行动项模式匹配（中英双语 + 截止日期提取，
  中文日期不误加英文词边界 lookbehind）。
- 中英同传：文件批量模式（VAD 分块 + 整句缓冲再翻译，避免半句直译）与
  麦克风实时模式（VAD 触发 + 可选 TTS 朗读译文）；ZH→EN 走 whisper
  task=translate 纯离线，EN→ZH 走 MarianMT（opus-mt）或可选 LLM 端点。
- CLI：scribe minutes / transcribe / interpret；测试 33 项全离线
  （合成双说话人音频验证分离、Fake ASR/翻译后端验证管线）。
