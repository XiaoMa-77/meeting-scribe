"""Lightweight speaker diarization: MFCC embeddings + agglomerative clustering.

This is deliberately NOT pyannote: no model downloads, no HF tokens, no GPU —
just numpy. For the 2-4 speaker meetings and lectures this tool targets, MFCC
statistics cluster cleanly; quality degrades with overlapping talkers.
"""

from __future__ import annotations

import numpy as np

from .audio import slice_seconds


def _hz_to_mel(f: float) -> float:
    return 2595.0 * np.log10(1.0 + f / 700.0)


def _mel_to_hz(m: float) -> float:
    return 700.0 * (10.0 ** (m / 2595.0) - 1.0)


def mel_filterbank(n_filters: int, n_fft: int, rate: int) -> np.ndarray:
    """Triangular mel filter matrix of shape (n_filters, n_fft//2+1)."""
    low, high = _hz_to_mel(80.0), _hz_to_mel(min(8000.0, rate / 2))
    points = np.linspace(low, high, n_filters + 2)
    freqs = np.array([_mel_to_hz(p) for p in points])
    bins = np.floor((n_fft + 1) * freqs / rate).astype(int)
    bank = np.zeros((n_filters, n_fft // 2 + 1))
    for i in range(n_filters):
        left, center, right = bins[i], bins[i + 1], bins[i + 2]
        for k in range(left, center):
            if center != left:
                bank[i, k] = (k - left) / (center - left)
        for k in range(center, right):
            if right != center:
                bank[i, k] = (right - k) / (right - center)
    return bank


_DCT_CACHE: dict[tuple[int, int], np.ndarray] = {}


def dct_matrix(n_out: int, n_in: int) -> np.ndarray:
    if (n_out, n_in) not in _DCT_CACHE:
        n = np.arange(n_in)
        k = np.arange(n_out).reshape(-1, 1)
        _DCT_CACHE[(n_out, n_in)] = np.cos(
            np.pi * (2 * n + 1) * k / (2 * n_in)) * np.sqrt(2.0 / n_in)
    return _DCT_CACHE[(n_out, n_in)]


def mfcc_frames(samples: np.ndarray, rate: int, n_mfcc: int = 13,
                frame_ms: float = 25.0, hop_ms: float = 10.0,
                n_filters: int = 26) -> np.ndarray:
    """MFCC matrix (frames × n_mfcc), numpy-only."""
    frame_len = int(rate * frame_ms / 1000.0)
    hop = int(rate * hop_ms / 1000.0)
    if len(samples) < frame_len:
        return np.zeros((0, n_mfcc), dtype=np.float32)
    count = 1 + (len(samples) - frame_len) // max(1, hop)
    window = np.hamming(frame_len).astype(np.float32)
    n_fft = 1
    while n_fft < frame_len:
        n_fft *= 2
    frames = np.stack([samples[i * hop:i * hop + frame_len] * window
                       for i in range(count)])
    spectrum = np.abs(np.fft.rfft(frames, n_fft, axis=1)) ** 2
    bank = mel_filterbank(n_filters, n_fft, rate)
    mel = np.log(bank @ spectrum.T + 1e-10).T
    return (mel @ dct_matrix(n_mfcc, n_filters).T).astype(np.float32)


def segment_embedding(samples: np.ndarray, rate: int,
                      n_mfcc: int = 13) -> np.ndarray:
    """Mean+std of MFCC frames: a compact voice-print for clustering."""
    frames = mfcc_frames(samples, rate, n_mfcc=n_mfcc)
    if len(frames) == 0:
        return np.zeros(n_mfcc * 2, dtype=np.float32)
    stats = np.concatenate([frames.mean(axis=0), frames.std(axis=0)])
    norm = np.linalg.norm(stats)
    return (stats / norm).astype(np.float32) if norm > 0 else stats.astype(np.float32)


def embed_segments(samples: np.ndarray, rate: int,
                   regions: list[tuple[float, float]]) -> np.ndarray:
    rows = [segment_embedding(slice_seconds(samples, rate, a, b), rate)
            for a, b in regions]
    return np.stack(rows) if rows else np.zeros((0, 26), dtype=np.float32)


def cosine_distance_matrix(matrix: np.ndarray) -> np.ndarray:
    if len(matrix) == 0:
        return np.zeros((0, 0))
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    unit = matrix / np.maximum(norms, 1e-9)
    return 1.0 - unit @ unit.T


def agglomerative_cluster(matrix: np.ndarray, n_speakers: int | None = None,
                          distance_threshold: float = 0.35) -> np.ndarray:
    """Cluster embeddings; returns integer labels 0..k-1.

    With ``n_speakers`` given, merge until exactly that many clusters remain;
    otherwise merge while the closest pair stays under ``distance_threshold``.
    """
    count = len(matrix)
    if count == 0:
        return np.zeros(0, dtype=int)
    labels = np.arange(count)
    distances = cosine_distance_matrix(matrix)
    while True:
        unique = np.unique(labels)
        if len(unique) <= 1:
            break
        if n_speakers is not None and len(unique) <= n_speakers:
            break
        centroids = np.stack([matrix[labels == u].mean(axis=0) for u in unique])
        cent_dist = cosine_distance_matrix(centroids)
        np.fill_diagonal(cent_dist, np.inf)
        i, j = np.unravel_index(np.argmin(cent_dist), cent_dist.shape)
        best = cent_dist[i, j]
        if n_speakers is None and best > distance_threshold:
            break
        labels[labels == unique[j]] = unique[i]
    # renumber deterministically by first appearance
    order = {}
    out = np.zeros(count, dtype=int)
    for index, label in enumerate(labels):
        out[index] = order.setdefault(label, len(order))
    return out


def assign_speakers(utterances: list[dict], regions: list[tuple[float, float]],
                    region_labels: np.ndarray) -> list[dict]:
    """Attach the speaker with maximum time overlap to each utterance."""
    for utterance in utterances:
        a, b = utterance["start"], utterance["end"]
        best_label, best_overlap = 0, 0.0
        for (ra, rb), label in zip(regions, region_labels):
            overlap = min(b, rb) - max(a, ra)
            if overlap > best_overlap:
                best_overlap, best_label = overlap, label
        utterance["speaker"] = f"SPK{best_label + 1}"
    return utterances


def speaker_stats(utterances: list[dict]) -> dict[str, float]:
    totals: dict[str, float] = {}
    for utterance in utterances:
        totals[utterance["speaker"]] = totals.get(utterance["speaker"], 0.0) + (
            utterance["end"] - utterance["start"])
    return dict(sorted(totals.items(), key=lambda kv: -kv[1]))
