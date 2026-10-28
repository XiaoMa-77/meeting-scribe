"""Run on server after deployment with a synthetic English WAV fixture."""

import asyncio
import json
import time
from pathlib import Path

import numpy as np
import websockets

from meeting_scribe.audio import read_wav, resample


async def main():
    rate, audio = read_wav("/opt/meeting-scribe/english-smoke.wav")
    audio = resample(audio, rate, 16000)
    # Forty seconds of synthetic speech verifies processing under paced input.
    audio = np.tile(audio, 4)
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    messages = []
    started = time.monotonic()
    async with websockets.connect("ws://127.0.0.1:18080/ws/captions", origin="http://127.0.0.1:18080") as socket:
        await socket.send(json.dumps({"type": "start",
                                      "sample_rate": 16000, "terms": "neural networks, attention"}))
        while True:
            hello = json.loads(await socket.recv())
            assert hello["type"] != "error", hello
            if hello["type"] == "ready":
                break

        async def receive():
            while True:
                message = json.loads(await socket.recv())
                messages.append(message)
                assert message["type"] != "error", message
                if message["type"] == "stopped":
                    break

        receiver = asyncio.create_task(receive())
        for index in range(0, len(pcm), 3200):
            await socket.send(pcm[index:index + 3200])
            deadline = started + min(index + 3200, len(pcm)) / 32000
            await asyncio.sleep(max(0, deadline - time.monotonic()))
        await socket.send('{"type":"stop"}')
        await asyncio.wait_for(receiver, timeout=45)
    originals = [m for m in messages if m["type"] == "transcript"]
    translations = [m for m in messages if m["type"] == "translation"]
    assert originals and len(originals) == len(translations)
    assert any("neural" in m["text"].lower() for m in originals)
    assert all(m["text"] and not m.get("error") for m in translations)
    report = {"input": "paced synthetic English repeated four times, not real lecture audio",
              "audio_seconds": round(len(audio) / 16000, 2),
              "elapsed_seconds": round(time.monotonic() - started, 2),
              "originals": len(originals), "translations": len(translations),
              "max_chunk_processing_seconds": max(m["latency"] for m in translations),
              "sample_original": originals[0]["text"],
              "sample_translation": translations[0]["text"]}
    Path("/opt/meeting-scribe/stream-check.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False))


asyncio.run(main())
