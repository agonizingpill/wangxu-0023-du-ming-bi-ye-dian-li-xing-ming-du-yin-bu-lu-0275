"""Acoustic same-origin matching: robustness to the supported benign edits."""
import io
import wave

import numpy as np
import pytest

from domain import acoustics


def _wav(pcm, rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes((np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def _voice(seed, seconds=1.6):
    rng = np.random.default_rng(seed * 131 + 7)
    n = int(seconds * 16000)
    t = np.arange(n) / 16000
    f0 = rng.uniform(120, 220)
    glottis = np.tanh(3 * np.sin(2 * np.pi * f0 * t + 0.01 * np.cumsum(rng.normal(0, 1, n))))
    sig = np.zeros(n)
    for k, fc in enumerate(sorted(rng.uniform(300, 3200, size=4))):
        sig += (0.55 ** k) * np.sin(2 * np.pi * fc * t + rng.uniform(0, 6)) * glottis
    rhythm = rng.uniform(2.2, 4.2)
    env = np.clip(0.5 + 0.5 * np.sin(2 * np.pi * rhythm * t), 0, 1) ** 1.5
    sig *= env / max(1e-6, np.max(np.abs(sig)))
    return (sig * 0.8 + rng.normal(0, 0.008, n)).astype(np.float32)


def _gain(pcm, factor):
    return np.clip(pcm * factor, -1, 1).astype(np.float32)


def _trim(pcm, start_ms, end_ms):
    return pcm[int(start_ms / 1000 * 16000):int((len(pcm) / 16000 - end_ms / 1000) * 16000)].copy()


def _resample(pcm, new_rate):
    n = int(round(len(pcm) * new_rate / 16000))
    pos = np.arange(n) * (16000 / new_rate)
    idx = np.floor(pos).astype(int)
    frac = (pos - idx).astype(np.float32)
    return (pcm[idx] * (1 - frac) + pcm[np.minimum(idx + 1, len(pcm) - 1)] * frac).astype(np.float32)


def _speed(pcm, factor):
    n = int(round(len(pcm) / factor))
    idx = np.clip(np.round(np.arange(n) * factor).astype(int), 0, len(pcm) - 1)
    return pcm[idx].copy()


@pytest.mark.parametrize("edit,rate", [
    (lambda s: _gain(s, 0.25), 16000),
    (lambda s: _gain(s, 4.0), 16000),
    (lambda s: s, 24000),
    (lambda s: _trim(s, 200, 250), 16000),
    (lambda s: _speed(s, 1.08), 16000),
    (lambda s: _trim(_speed(s, 0.92), 150, 200), 16000),
])
def test_same_origin_edits_score_high(edit, rate):
    source = _voice(3)
    edited = edit(_resample(source, rate) if rate == 24000 else source)
    overlap = acoustics.compare_wav(_wav(source), _wav(edited, rate))
    assert overlap.score > 0.55
    assert overlap.coverage > 0.5


def _distinct_voice(seed, high=False, seconds=1.6):
    """A voice deliberately far from :func:`_voice` in f0 and formants."""
    rng = np.random.default_rng(seed * 977 + 3)
    n = int(seconds * 16000)
    t = np.arange(n) / 16000
    f0 = rng.uniform(240, 340) if high else rng.uniform(80, 130)
    glottis = np.tanh(2 * np.sin(2 * np.pi * f0 * t))
    sig = np.zeros(n)
    formants = sorted(rng.uniform(500, 3600, size=5))
    for k, fc in enumerate(formants):
        sig += (0.4 ** k) * np.sin(2 * np.pi * fc * t + rng.uniform(0, 6)) * glottis
    rhythm = rng.uniform(5.0, 7.5) if high else rng.uniform(1.0, 2.0)
    env = np.clip(0.5 + 0.5 * np.sin(2 * np.pi * rhythm * t), 0, 1) ** 2.0
    sig *= env / max(1e-6, np.max(np.abs(sig)))
    # Independent coloured noise gives each take a distinct spectral floor.
    noise = rng.normal(0, 0.03, n)
    return (sig * 0.7 + noise).astype(np.float32)


def test_distinct_voices_stay_below_floor():
    a = _voice(1)
    b = _distinct_voice(2, high=True)
    overlap = acoustics.compare_wav(_wav(a), _wav(b))
    # Distinct recordings never produce a confident, near-full match.
    assert overlap.coverage < 0.5 or overlap.score < 0.5


def test_trim_localisation_points_to_shared_segment():
    source = _voice(5)
    edited = _trim(source, 300, 400)
    overlap = acoustics.compare_wav(_wav(source), _wav(edited))
    assert abs(overlap.b_start_ms) <= 60
    assert abs(overlap.a_start_ms - 300) <= 60
    assert overlap.a_end_ms > overlap.a_start_ms
    assert overlap.b_end_ms > overlap.b_start_ms


def test_feature_vector_contract():
    overlap = acoustics.compare_wav(_wav(_voice(7)), _wav(_gain(_voice(7), 0.5)))
    vector = acoustics.feature_vector(overlap)
    assert len(vector) == len(acoustics.FEATURE_NAMES) == 4
    assert all(np.isfinite(vector))


def test_short_accidental_overlap_cannot_impersonate_full_match():
    overlap = acoustics.compare_wav(_wav(_voice(11)), _wav(_distinct_voice(12, high=True)))
    if overlap.coverage >= 0.5:
        assert overlap.score < 0.5
