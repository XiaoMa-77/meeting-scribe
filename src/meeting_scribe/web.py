"""Self-hosted live lecture captions. Audio is processed in memory only."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .streaming import AudioChunk, Segmenter
from .sentences import SentenceBuffer

LOG = logging.getLogger(__name__)
STATIC = Path(__file__).with_name("static")


@dataclass(frozen=True)
class Settings:
    model: str = "small"
    device: str = "cpu"
    translator: str = "marian"
    threshold: float = 0.008
    max_sessions: int = 1

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            model=os.getenv("SCRIBE_MODEL", "small"),
            device=os.getenv("SCRIBE_DEVICE", "cpu"),
            translator=os.getenv("SCRIBE_TRANSLATOR", "marian"),
            threshold=float(os.getenv("SCRIBE_VAD_THRESHOLD", "0.008")),
            max_sessions=int(os.getenv("SCRIBE_MAX_SESSIONS", "1")),
        )


class CaptionEngine:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.transcriber = None
        self.interpreter = None

    def prepare(self) -> None:
        from .transcribe import Transcriber
        from .translate import Interpreter

        if self.settings.translator == "ctranslate2":
            from .compact import CompactMarianTranslator

            self.interpreter = CompactMarianTranslator(os.environ["SCRIBE_MT_MODEL_DIR"])
        else:
            import torch

            torch.set_num_threads(int(os.getenv("SCRIBE_CPU_THREADS", "4")))
            self.interpreter = Interpreter(prefer=self.settings.translator)
        self.transcriber = Transcriber(
            self.settings.model, device=self.settings.device,
            compute_type="int8" if self.settings.device == "cpu" else "float16",
        )
        self.transcriber.transcribe(np.zeros(16000, dtype=np.float32), language="en")
        self.interpreter.translate_text("Welcome to the lecture.", "zh", "en")

    def transcribe(self, samples: np.ndarray, terms: str) -> str:
        utterances, _ = self.transcriber.transcribe(
            samples, language="en", initial_prompt=terms or None,
        )
        return " ".join(u["text"] for u in utterances).strip()

    def translate(self, text: str) -> str:
        translation, _ = self.interpreter.translate_text(text, "zh", "en")
        from .transcribe import _to_simplified

        return _to_simplified(translation)


def create_app(settings: Settings | None = None, engine=None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = engine or CaptionEngine(settings)
    load_task = None
    processing_lock = asyncio.Lock()
    sessions = set()
    attempts: dict[str, list[float]] = {}
    readiness = {"status": "loading", "error": None}

    async def load_models():
        try:
            await asyncio.to_thread(engine.prepare)
            readiness["status"] = "ready"
        except Exception:
            LOG.exception("Model initialization failed")
            readiness.update(status="error", error="模型加载失败，请检查服务器日志")

    async def inference(function, *args):
        # Cancelling a coroutine does not stop its Python/native worker thread.
        # Retain the surrounding model lock until that thread has actually exited.
        task = asyncio.create_task(asyncio.to_thread(function, *args))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            with contextlib.suppress(Exception):
                await task
            raise

    @asynccontextmanager
    async def lifespan(app):
        nonlocal load_task
        load_task = asyncio.create_task(load_models())
        yield
        if load_task and not load_task.done():
            load_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await load_task

    app = FastAPI(title="听见 · 讲座实时字幕", lifespan=lifespan)

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-cache"
        response.headers["Permissions-Policy"] = "microphone=(self), camera=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; object-src 'none'; "
            "base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
        )
        return response

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/health")
    def health():
        # Liveness stays 200 during a potentially long first model download.
        return {"status": readiness["status"], "error": readiness["error"]}

    @app.websocket("/ws/captions")
    async def captions(ws: WebSocket):
        origin = ws.headers.get("origin", "")
        if not origin or urlsplit(origin).netloc != ws.headers.get("host"):
            await ws.close(code=1008)
            return
        await ws.accept()
        session_id = secrets.token_hex(8)
        send_lock = asyncio.Lock()

        async def send(message):
            async with send_lock:
                await ws.send_json(message)

        async def reject(message, code=1008):
            await send({"type": "error", "message": message})
            await ws.close(code=code)

        worker = None
        try:
            address = ws.client.host if ws.client else "unknown"
            now = time.monotonic()
            attempts[address] = [t for t in attempts.get(address, []) if now - t < 60]
            if len(attempts[address]) >= 8:
                await reject("尝试过于频繁，请一分钟后重试")
                return
            attempts[address].append(now)
            hello = await asyncio.wait_for(ws.receive_json(), timeout=15)
            if not isinstance(hello, dict):
                await reject("连接参数无效")
                return
            if hello.get("type") != "start" or hello.get("sample_rate") != 16000:
                await reject("音频格式不支持，请刷新页面重试")
                return
            terms = hello.get("terms", "")
            if not isinstance(terms, str) or len(terms) > 1000:
                await reject("术语提示最多 1000 字符")
                return
            if len(sessions) >= settings.max_sessions:
                await reject("服务器正在处理另一场讲座，请稍后再试", 1013)
                return
            sessions.add(session_id)
            if readiness["status"] == "loading":
                await send({"type": "status", "message": "服务器正在准备模型…"})
                if load_task:
                    await asyncio.shield(load_task)
            if readiness["status"] != "ready":
                await reject(readiness["error"], 1013)
                return
            queue: asyncio.Queue[AudioChunk | None] = asyncio.Queue(maxsize=4)
            segmenter = Segmenter(settings.threshold)

            async def process():
                index = 0
                buffer = SentenceBuffer()
                last_preview = ""

                async def preview(text):
                    nonlocal last_preview
                    if text != last_preview:
                        await send({"type": "preview", "text": text})
                        last_preview = text

                async def emit(sentence, started):
                    nonlocal index
                    index += 1
                    await send({"type": "transcript", "id": index,
                                "start": sentence.start, "text": sentence.text,
                                "complete": sentence.complete})
                    try:
                        translated = await inference(engine.translate, sentence.text)
                    except Exception:
                        LOG.exception("Translation failed")
                        await send({"type": "translation", "id": index,
                                    "text": "", "error": "本句翻译失败，英文已保留"})
                        return
                    await send({"type": "translation", "id": index,
                                "text": translated,
                                "latency": round(time.monotonic() - started, 1)})

                while True:
                    chunk = await queue.get()
                    try:
                        if chunk is None:
                            async with processing_lock:
                                tail = buffer.flush()
                                if tail:
                                    await emit(tail, time.monotonic())
                            await preview("")
                            return
                        # Snapshots contain all audio since the same utterance
                        # began. A newer queued snapshot supersedes a preview.
                        if not chunk.final and not queue.empty():
                            continue
                        started = time.monotonic()
                        async with processing_lock:
                            text = await inference(
                                engine.transcribe, chunk.samples, terms,
                            )
                            if not text and not chunk.final:
                                continue
                            sentences = buffer.update(text, chunk.start,
                                                      final=chunk.final, reason=chunk.reason)
                            await preview(buffer.preview)
                            for sentence in sentences:
                                await emit(sentence, started)
                    finally:
                        queue.task_done()

            async def put_chunk(chunk):
                if queue.full():
                    if not chunk.final:
                        return True
                    await reject("服务器处理速度跟不上收音，请降低模型大小后重试", 1013)
                    return False
                queue.put_nowait(chunk)
                return True

            worker = asyncio.create_task(process())
            await send({"type": "ready"})
            while True:
                packet = await ws.receive()
                if packet["type"] == "websocket.disconnect":
                    break
                if packet.get("bytes") is not None:
                    if worker.done():
                        worker.result()
                    for chunk in segmenter.push(packet["bytes"]):
                        if not await put_chunk(chunk):
                            return
                elif packet.get("text") == '{"type":"stop"}':
                    chunk = segmenter.flush()
                    if chunk is not None and not await put_chunk(chunk):
                        return
                    await queue.put(None)
                    await worker
                    await send({"type": "stopped"})
                    await ws.close(code=1000)
                    break
                else:
                    await reject("不支持的消息")
                    return
        except (WebSocketDisconnect, asyncio.TimeoutError):
            pass
        except (ValueError, TypeError):
            with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                await reject("音频或连接参数无效")
        except Exception:
            LOG.exception("Caption stream failed")
            with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                await reject("处理失败，请重新连接；若持续失败请检查服务器日志", 1011)
        finally:
            if worker and not worker.done():
                worker.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await worker
            sessions.discard(session_id)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()


def main():
    import uvicorn

    uvicorn.run("meeting_scribe.web:app", host="0.0.0.0", port=8000,
                ws_max_size=4096, ws_max_queue=8)


if __name__ == "__main__":
    main()
