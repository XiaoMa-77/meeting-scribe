"""meeting-scribe CLI.

    scribe minutes meeting.wav --speakers 2 -o out/
    scribe transcribe lecture.wav --lecture --model base
    scribe interpret keynote_en.wav --direction en2zh
    scribe interpret --live --direction en2zh [--speak]
"""

from __future__ import annotations

import argparse
import json
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scribe",
                                     description="会议/讲座语音纪要与中英同传")
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--model", default="small",
                        help="whisper model: tiny/base/small/... (default small)")
    common.add_argument("--device", default="cpu")
    common.add_argument("--language", default=None, help="force source language")

    p_minutes = sub.add_parser("minutes", parents=[common],
                               help="转写+说话人分离+纪要（默认双说话人）")
    p_minutes.add_argument("audio")
    p_minutes.add_argument("--speakers", type=int, default=2,
                           help="说话人数；0=不分人（讲座）；-1=自动估计")
    p_minutes.add_argument("--title", default="会议纪要")
    p_minutes.add_argument("-o", "--out", default="out")

    p_trans = sub.add_parser("transcribe", parents=[common], help="仅转写")
    p_trans.add_argument("audio")
    p_trans.add_argument("--lecture", action="store_true", help="单人模式")
    p_trans.add_argument("-o", "--out", default="out")

    p_interp = sub.add_parser("interpret", parents=[common], help="中英同声传译")
    p_interp.add_argument("audio", nargs="?", help="省略则进入麦克风实时模式")
    p_interp.add_argument("--direction", default="en2zh",
                          choices=["en2zh", "zh2en"])
    p_interp.add_argument("--live", action="store_true")
    p_interp.add_argument("--speak", action="store_true", help="朗读译文")
    p_interp.add_argument("--prefer", default="auto",
                          choices=["auto", "marian", "llm"])
    p_interp.add_argument("-o", "--out", default=None)
    return parser


def _make_transcriber(args):
    from .transcribe import Transcriber
    return Transcriber(args.model, device=args.device)


def _ensure_unicode_console() -> None:
    """Windows cp1252-style consoles cannot print the Chinese help text;
    upgrade those streams to UTF-8, but keep CJK-native consoles (GBK/Big5)."""
    cjk_native = ("gbk", "gb2312", "gb18030", "cp936", "big5", "cp950")
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", "") or "").lower()
        if (hasattr(stream, "reconfigure") and encoding
                and not encoding.startswith("utf")
                and encoding not in cjk_native):
            try:
                stream.reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


def main(argv: list[str] | None = None) -> int:
    _ensure_unicode_console()
    args = build_parser().parse_args(argv)
    try:
        return _dispatch(args)
    except RuntimeError as error:  # dependency hints exit cleanly
        print(f"错误：{error}", file=sys.stderr)
        return 2


def _dispatch(args) -> int:
    if args.command == "minutes":
        from .minutes import generate_minutes
        speakers = None if args.speakers < 0 else args.speakers
        result = generate_minutes(args.audio, _make_transcriber(args),
                                  n_speakers=speakers,
                                  language=args.language, title=args.title)
        paths = result.save(args.out)
        print(f"说话人：{result.diarization.get('speakers', '—')}　"
              f"行动项：{len(result.action_items)}")
        for path in paths:
            print(f"saved: {path}")
        return 0

    if args.command == "transcribe":
        from .minutes import (build_transcript_markdown, generate_minutes,
                              lecture_mode)
        result = (lecture_mode(args.audio, _make_transcriber(args),
                               language=args.language)
                  if args.lecture else
                  generate_minutes(args.audio, _make_transcriber(args),
                                   n_speakers=-1, language=args.language))
        result.transcript_md = build_transcript_markdown(result.utterances,
                                                         result.meta)
        paths = result.save(args.out)
        for path in paths:
            print(f"saved: {path}")
        return 0

    if args.command == "interpret":
        from .interpret import DIRECTIONS, interpret_file, live, render_interpretation
        from .translate import Interpreter
        interpreter = Interpreter(prefer=args.prefer)
        transcriber = _make_transcriber(args)
        if args.live or (not args.audio and not args.live):
            live(args.direction, transcriber, interpreter, speak=args.speak)
            return 0
        utterances = interpret_file(args.audio, args.direction, transcriber,
                                    interpreter)
        markdown = render_interpretation(utterances, args.direction)
        if args.out:
            from pathlib import Path
            path = Path(args.out)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(markdown, encoding="utf-8")
            print(f"saved: {path}")
        else:
            print(markdown)
        print(json.dumps({"utterances": len(utterances),
                          "backends": sorted({u.get("backend", "?")
                                              for u in utterances})},
                         ensure_ascii=False))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
