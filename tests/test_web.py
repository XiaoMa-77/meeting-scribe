"""Protocol tests use explicit fake inference, never download a model."""

import time
import threading

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from meeting_scribe.streaming import Segmenter
from meeting_scribe.web import Settings, create_app


class FakeEngine:
    def __init__(self, fail_translation=False, fail_prepare=False):
        self.fail_translation = fail_translation
        self.fail_prepare = fail_prepare
        self.received = []

    def prepare(self):
        if self.fail_prepare:
            raise RuntimeError("test model initialization failure")

    def transcribe(self, samples, terms):
        self.received.append((samples.copy(), terms))
        return "Attention helps the model understand context."

    def translate(self, text):
        if self.fail_translation:
            raise RuntimeError("test translation failure")
        return "注意力机制帮助模型理解上下文。"


def packet(value=6000):
    return np.full(1600, value, dtype="<i2").tobytes()


def connect(client, terms="Transformer"):
    connection = client.websocket_connect("/ws/captions", headers={"origin": "http://testserver"})
    return connection, {"type": "start", "sample_rate": 16000, "terms": terms}


def receive_ready(ws):
    message = ws.receive_json()
    if message["type"] == "status":
        message = ws.receive_json()
    assert message == {"type": "ready"}


def test_public_site_accepts_anonymous_caption_stream(monkeypatch):
    monkeypatch.delenv("SCRIBE_ACCESS_TOKEN", raising=False)
    with TestClient(create_app(Settings.from_env(), FakeEngine())) as client:
        connection, _ = connect(client)
        with connection as ws:
            ws.send_json({"type": "start", "sample_rate": 16000, "terms": "attention"})
            receive_ready(ws)
            for _ in range(3):
                ws.send_bytes(packet())
            ws.send_json({"type": "stop"})
            assert ws.receive_json()["type"] == "transcript"
            assert ws.receive_json()["type"] == "translation"
            assert ws.receive_json()["type"] == "stopped"


def test_segmenter_silence_then_speech_preserves_clock_and_flushes_tail():
    segmenter = Segmenter()
    for _ in range(15):
        assert segmenter.push(packet(0)) == []
    for _ in range(4):
        assert segmenter.push(packet()) == []
    chunk = segmenter.flush()
    assert chunk.start == pytest.approx(1.2)
    assert len(chunk.samples) == 7 * 1600
    assert segmenter.flush() is None


def test_segmenter_does_not_grow_during_long_silence_or_continuous_speech():
    segmenter = Segmenter()
    for _ in range(1000):
        segmenter.push(packet(0))
    assert len(segmenter.lead) == 3
    chunks = []
    for _ in range(1000):
        chunks.extend(segmenter.push(packet()))
    assert len([chunk for chunk in chunks if chunk.final]) == 4
    assert all(len(chunk.samples) <= 16000 * 24 for chunk in chunks)
    assert segmenter.length < 16000 * 24


@pytest.mark.parametrize("raw", [b"", b"a", b"a" * 3202])
def test_segmenter_rejects_invalid_frame(raw):
    with pytest.raises(ValueError):
        Segmenter().push(raw)


def test_segmenter_ignores_brief_click_and_flushes_after_silence():
    segmenter = Segmenter()
    segmenter.push(packet())
    assert segmenter.flush() is None
    for _ in range(4):
        segmenter.push(packet())
    chunks = []
    for _ in range(12):
        chunks.extend(segmenter.push(packet(0)))
    assert len(chunks) == 1


def test_caption_stream_original_before_translation_and_stop_drains_tail():
    engine = FakeEngine()
    with TestClient(create_app(Settings(), engine)) as client:
        connection, hello = connect(client)
        with connection as ws:
            ws.send_json(hello)
            receive_ready(ws)
            for _ in range(4):
                ws.send_bytes(packet())
            ws.send_json({"type": "stop"})
            original, translated, stopped = [ws.receive_json() for _ in range(3)]
            assert original["type"] == "transcript"
            assert original["text"].startswith("Attention")
            assert translated["type"] == "translation"
            assert translated["id"] == original["id"]
            assert translated["text"] == "注意力机制帮助模型理解上下文。"
            assert stopped == {"type": "stopped"}
        assert engine.received[0][1] == "Transformer"
        assert len(engine.received[0][0]) == 6400
        assert client.get("/health").json()["status"] == "ready"
        assert client.get("/").status_code == 200
        assert "frame-ancestors 'none'" in client.get("/").headers["content-security-policy"]
        assert client.get("/static/pcm-worklet.js").status_code == 200


def test_bad_origin_does_not_run_inference():
    engine = FakeEngine()
    with TestClient(create_app(Settings(), engine)) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/captions", headers={"origin": "https://evil.example"}):
                pass
    assert engine.received == []


def test_translation_failure_preserves_original_and_finishes_session():
    with TestClient(create_app(Settings(), FakeEngine(fail_translation=True))) as client:
        connection, hello = connect(client)
        with connection as ws:
            ws.send_json(hello)
            receive_ready(ws)
            for _ in range(3):
                ws.send_bytes(packet())
            ws.send_json({"type": "stop"})
            assert ws.receive_json()["type"] == "transcript"
            assert "英文已保留" in ws.receive_json()["error"]
            assert ws.receive_json()["type"] == "stopped"


def test_session_limit_and_reconnect_after_disconnect():
    with TestClient(create_app(Settings(), FakeEngine())) as client:
        connection, hello = connect(client)
        with connection as first:
            first.send_json(hello)
            receive_ready(first)
            second_connection, _ = connect(client)
            with second_connection as second:
                second.send_json(hello)
                assert "另一场讲座" in second.receive_json()["message"]
        connection, hello = connect(client)
        with connection as reconnected:
            reconnected.send_json(hello)
            receive_ready(reconnected)
            reconnected.send_json({"type": "stop"})
            assert reconnected.receive_json()["type"] == "stopped"


def test_model_failure_is_visible():
    engine = FakeEngine(fail_prepare=True)
    with TestClient(create_app(Settings(), engine)) as client:
        for _ in range(100):
            health = client.get("/health").json()
            if health["status"] != "loading":
                break
            time.sleep(0.01)
        assert health["status"] == "error"
        assert health["error"]


@pytest.mark.parametrize("bad_hello", [[], {"type": "start", "sample_rate": 48000},
                                     {"type": "start", "sample_rate": 16000, "terms": [1]}])
def test_malformed_start_rejected(bad_hello):
    with TestClient(create_app(Settings(), FakeEngine())) as client:
        connection, _ = connect(client)
        with connection as ws:
            ws.send_json(bad_hello)
            assert ws.receive_json()["type"] == "error"


def test_malformed_audio_closes_with_message():
    with TestClient(create_app(Settings(), FakeEngine())) as client:
        connection, hello = connect(client)
        with connection as ws:
            ws.send_json(hello)
            receive_ready(ws)
            ws.send_bytes(b"odd")
            assert ws.receive_json()["type"] == "error"


def test_disconnect_does_not_release_inference_lock_while_thread_is_running():
    class SlowEngine(FakeEngine):
        def __init__(self):
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()
            self.active = 0
            self.maximum = 0

        def transcribe(self, samples, terms):
            self.active += 1
            self.maximum = max(self.maximum, self.active)
            self.started.set()
            self.release.wait(timeout=2)
            self.active -= 1
            return super().transcribe(samples, terms)

    engine = SlowEngine()
    with TestClient(create_app(Settings(max_sessions=2), engine)) as client:
        connection, hello = connect(client)
        with connection as first:
            first.send_json(hello)
            receive_ready(first)
            for _ in range(60):
                first.send_bytes(packet())
            assert engine.started.wait(timeout=1)
            first.close()
            timer = threading.Timer(0.3, engine.release.set)
            timer.start()
            connection, hello = connect(client)
            with connection as second:
                second.send_json(hello)
                receive_ready(second)
                for _ in range(3):
                    second.send_bytes(packet())
                second.send_json({"type": "stop"})
                assert second.receive_json()["type"] == "transcript"
                assert second.receive_json()["type"] == "translation"
                assert second.receive_json()["type"] == "stopped"
            timer.join()
    assert engine.maximum == 1


def test_preview_is_revised_before_sentence_translation():
    class RevisingEngine(FakeEngine):
        def __init__(self):
            super().__init__()
            self.translated = []

        def transcribe(self, samples, terms):
            return ("We use attention because" if len(samples) <= 64000 else
                    "We use attention because it helps us understand context.")

        def translate(self, text):
            self.translated.append(text)
            return "我们使用注意力机制，因为它帮助我们理解上下文。"

    engine = RevisingEngine()
    with TestClient(create_app(Settings(), engine)) as client:
        connection, hello = connect(client)
        with connection as ws:
            ws.send_json(hello)
            receive_ready(ws)
            for _ in range(40):
                ws.send_bytes(packet())
            assert ws.receive_json() == {"type": "preview", "text": "We use attention because"}
            assert engine.translated == []
            for _ in range(30):
                ws.send_bytes(packet())
            ws.send_json({"type": "stop"})
            messages = []
            while True:
                message = ws.receive_json()
                messages.append(message)
                if message["type"] == "stopped":
                    break
    originals = [m for m in messages if m["type"] == "transcript"]
    assert len(originals) == 1 and originals[0]["complete"] is True
    assert engine.translated == ["We use attention because it helps us understand context."]


def test_stop_translates_tail_once_and_marks_incomplete():
    engine = FakeEngine()
    engine.transcribe = lambda samples, terms: "The remaining unfinished thought"
    with TestClient(create_app(Settings(), engine)) as client:
        connection, hello = connect(client)
        with connection as ws:
            ws.send_json(hello)
            receive_ready(ws)
            for _ in range(4):
                ws.send_bytes(packet())
            ws.send_json({"type": "stop"})
            messages = []
            while True:
                message = ws.receive_json()
                messages.append(message)
                if message["type"] == "stopped":
                    break
    originals = [m for m in messages if m["type"] == "transcript"]
    assert len(originals) == 1
    assert originals[0]["text"] == "The remaining unfinished thought"
    assert originals[0]["complete"] is False
    assert len([m for m in messages if m["type"] == "translation"]) == 1
