"""Audio IO, VAD and diarization tests on synthesized speech-like signals."""

from __future__ import annotations

import numpy as np
import pytest

from meeting_scribe.audio import (energy_vad, frame_energy, read_wav, resample,
                                  slice_seconds, write_wav)


def voice(seconds: float, f0: float, rate: int = 16000,
          formants: tuple = ((700,),), amplitude: float = 0.4) -> np.ndarray:
    """Pseudo-speech: glottal pulse train with vibrato + fixed formant sines
    and syllable-rate AM. Distinct f0/formant sets give distinct MFCC prints."""
    t = np.arange(int(seconds * rate)) / rate
    vibrato = f0 * (1 + 0.02 * np.sin(2 * np.pi * 5.0 * t))
    phase = 2 * np.pi * np.cumsum(vibrato) / rate
    source = np.sign(np.sin(phase)) * 0.6 + 0.4 * np.sin(phase)
    source = source + 0.05 * np.random.default_rng(int(f0)).normal(size=len(t))
    signal = np.zeros_like(t)
    for index, (freq,) in enumerate(formants * 2):
        signal = signal + np.sin(2 * np.pi * freq * t + index) * 0.5
    envelope = 0.5 * (1 - np.cos(2 * np.pi * 3.0 * t))
    voiced = (source * 0.3 + signal * 0.7) * (0.35 + 0.65 * envelope)
    return (voiced * amplitude).astype(np.float32)


@pytest.fixture(scope="module")
def two_speaker_rate():
    return 16000


@pytest.fixture(scope="module")
def dialogue(two_speaker_rate):
    """SPK1(low voice) and SPK2(high voice) alternating with silences."""
    rate = two_speaker_rate
    rng = np.random.default_rng(7)
    parts = []
    for turn in range(6):
        f0 = 120.0 if turn % 2 == 0 else 240.0
        parts.append(voice(0.9, f0, rate, formants=((600, ), (1100, ))))
        parts.append(np.zeros(int(0.6 * rate), dtype=np.float32))
    return np.concatenate(parts)


class TestAudio:
    def test_wav_roundtrip(self, tmp_path, dialogue):
        path = tmp_path / "a.wav"
        write_wav(path, 16000, dialogue)
        rate, back = read_wav(path)
        assert rate == 16000
        assert len(back) == len(dialogue)
        assert np.abs(back - dialogue).max() < 1e-3

    def test_rejects_non_pcm16(self, tmp_path):
        import wave
        path = tmp_path / "bad.wav"
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(4)
            handle.setframerate(16000)
            handle.writeframes(b"\0" * 8000)
        with pytest.raises(ValueError):
            read_wav(path)

    def test_resample_length(self, dialogue):
        out = resample(dialogue, 16000, 8000)
        assert abs(len(out) - len(dialogue) // 2) <= 1

    def test_vad_finds_speech_blocks(self, dialogue):
        regions = energy_vad(dialogue, 16000)
        assert 4 <= len(regions) <= 10
        total = sum(b - a for a, b in regions)
        assert 3.0 < total < 8.0  # 6 x ~0.9s speech minus merging

    def test_vad_silence_only(self):
        assert energy_vad(np.zeros(16000, dtype=np.float32), 16000) == []

    def test_frame_energy_shape(self, dialogue):
        energies = frame_energy(dialogue, 16000)
        assert len(energies) == len(dialogue) // 480
        assert (energies > 0).any()

    def test_slice_seconds(self, dialogue):
        piece = slice_seconds(dialogue, 16000, 0.5, 1.0)
        assert len(piece) == 8000


class TestDiarize:
    def test_mfcc_separates_two_voices(self, two_speaker_rate):
        from meeting_scribe.diarize import (agglomerative_cluster,
                                            cosine_distance_matrix,
                                            embed_segments)
        rate = two_speaker_rate
        low = voice(1.2, 120.0, rate, formants=((500, ), (900, )))
        high = voice(1.2, 260.0, rate, formants=((800, ), (1500, )))
        segments = [(0.0, 1.2), (1.4, 2.6), (2.8, 4.0), (4.2, 5.4)]
        samples = np.concatenate([low, np.zeros(int(0.2 * rate), np.float32),
                                  high, np.zeros(int(0.2 * rate), np.float32),
                                  low, np.zeros(int(0.2 * rate), np.float32),
                                  high])
        embeddings = embed_segments(samples, rate, segments)
        labels = agglomerative_cluster(embeddings, n_speakers=2)
        assert set(labels) == {0, 1}
        assert labels[0] == labels[2] and labels[1] == labels[3]
        assert labels[0] != labels[1]
        distances = cosine_distance_matrix(embeddings)
        assert distances[0, 2] < distances[0, 1]  # same voice closer

    def test_auto_cluster_threshold(self, two_speaker_rate):
        from meeting_scribe.diarize import agglomerative_cluster, embed_segments
        rate = two_speaker_rate
        low = voice(0.8, 110.0, rate, formants=((450, ), ))
        high = voice(0.8, 300.0, rate, formants=((1400, ), ))
        samples = np.concatenate([low, high, low, high])
        embeddings = embed_segments(samples, rate,
                                    [(i * 0.8, i * 0.8 + 0.8) for i in range(4)])
        labels = agglomerative_cluster(embeddings)  # n_speakers=None
        assert len(set(labels)) == 2

    def test_assign_speakers_by_overlap(self):
        from meeting_scribe.diarize import assign_speakers, speaker_stats
        utterances = [{"start": 0.2, "end": 1.0, "text": "a"},
                      {"start": 1.6, "end": 2.4, "text": "b"}]
        regions = [(0.0, 1.2), (1.4, 2.6)]
        labels = np.array([0, 1])
        assign_speakers(utterances, regions, labels)
        assert [u["speaker"] for u in utterances] == ["SPK1", "SPK2"]
        stats = speaker_stats(utterances)
        assert stats == pytest.approx({"SPK1": 0.8, "SPK2": 0.8})

    def test_empty_matrix(self):
        from meeting_scribe.diarize import agglomerative_cluster
        assert list(agglomerative_cluster(np.zeros((0, 26)), n_speakers=2)) == []


def test_vad_positions_do_not_drift_with_incomplete_tail():
    samples = np.zeros(1019, dtype=np.float32)
    samples[300:690] = 1
    spans = energy_vad(samples, 1000, pad_s=0)
    assert len(spans) == 1
    assert spans[0] == pytest.approx((0.30, 0.69))


@pytest.mark.parametrize("src,dst", [(8000, 16000), (48000, 16000)])
def test_empty_resample(src, dst):
    output = resample(np.array([], dtype=np.float32), src, dst)
    assert output.size == 0 and output.dtype == np.float32


def test_slice_before_recording_is_empty():
    assert slice_seconds(np.ones(100), 10, -10, -1).size == 0
