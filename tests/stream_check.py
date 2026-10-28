"""Opt-in paced real-model check against a running local or deployed server."""

import argparse
import asyncio
import json
import time
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
import websockets

from meeting_scribe.audio import read_wav, resample


async def check(args):
    rate, audio = read_wav(args.audio)
    audio = np.tile(resample(audio, rate, 16000), args.repeats)
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    address = urlsplit(args.url)
    origin = ("https" if address.scheme == "wss" else "http") + "://" + address.netloc
    messages = []
    started = time.monotonic()
    async with websockets.connect(args.url, origin=origin) as socket:
        await socket.send(json.dumps({"type": "start", "sample_rate": 16000,
                                      "terms": "neural networks, attention"}))
        while True:
            message = json.loads(await socket.recv())
            assert message["type"] != "error", message
            if message["type"] == "ready":
                break

        async def receive():
            async for raw in socket:
                message = json.loads(raw)
                messages.append({**message, "received_at": round(time.monotonic() - started, 2)})
                assert message["type"] != "error", message
                if message["type"] == "stopped":
                    return
            raise AssertionError("Stream closed without draining the last sentence")

        receiver = asyncio.create_task(receive())
        for offset in range(0, len(pcm), 3200):
            await socket.send(pcm[offset:offset + 3200])
            deadline = started + min(offset + 3200, len(pcm)) / 32000
            await asyncio.sleep(max(0, deadline - time.monotonic()))
        await socket.send('{"type":"stop"}')
        await asyncio.wait_for(receiver, timeout=60)
    originals = [m for m in messages if m["type"] == "transcript"]
    translations = [m for m in messages if m["type"] == "translation"]
    assert originals and len(originals) == len(translations)
    assert [m["id"] for m in originals] == [m["id"] for m in translations]
    assert all(m["text"] and not m.get("error") for m in translations)
    assert any("\u4e00" <= c <= "\u9fff" for m in translations for c in m["text"])
    report = {"input": "paced synthetic speech; not a real lecture or physical iPhone",
              "audio_seconds": round(len(audio) / 16000, 2),
              "elapsed_seconds": round(time.monotonic() - started, 2),
              "originals": len(originals), "translations": len(translations),
              "previews": sum(m["type"] == "preview" and bool(m["text"]) for m in messages),
              "messages": messages}
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="ws://127.0.0.1:18762/ws/captions")
    parser.add_argument("--audio", default="outputs/english-smoke.wav")
    parser.add_argument("--repeats", type=int, default=4)
    parser.add_argument("--output", default="outputs/sentence-stream-check.json")
    asyncio.run(check(parser.parse_args()))
