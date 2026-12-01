"""Robust same-origin acoustic matching.

The module never executes media codecs.  It works on decoded 16-bit mono PCM
and is deliberately invariant to the three benign edits operators make on a
name-reading take:

* gain changes (volume up/down, including hard clipping);
* resampling between the supported 16 kHz / 24 kHz WAV rates;
* trimming a prefix/suffix and mild playback speed changes.

The public :func:`compare_pair` returns the overlap location on each clip plus
the numeric features the provenance classifier consumes.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import math
import wave

import numpy as np

FRAME_MS = 25.0
HOP_MS = 5.0
N_MELS = 24
MIN_OVERLAP_MS = 120
MIN_OVERLAP_FRAMES = int(MIN_OVERLAP_MS / HOP_MS)
SPEED_GRID = (0.80, 0.86, 0.92, 0.97, 1.0, 1.03, 1.08, 1.15, 1.22)
_EPS = 1e-8


def read_wav(data: bytes) -> tuple[np.ndarray, int]:
    """Decode a mono 16-bit PCM WAV into float32 samples in [-1, 1]."""
    with wave.open(BytesIO(data), "rb") as stream:
        if stream.getnchannels() != 1 or stream.getsampwidth() != 2:
            raise ValueError("Expected mono 16-bit PCM WAV")
        rate = stream.getframerate()
        frames = stream.readframes(stream.getnframes())
    pcm = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    return pcm, rate


def resample_linear(pcm: np.ndarray, rate: int, target_rate: int = 16000) -> np.ndarray:
    """Linear interpolation resampler; no codec or external converter."""
    if rate == target_rate:
        return pcm.astype(np.float32, copy=False)
    if rate <= 0 or len(pcm) < 2:
        raise ValueError("Resampling needs at least two samples")
    duration = (len(pcm) - 1) / rate
    n_out = max(2, int(round(duration * target_rate)) + 1)
    source_pos = np.arange(n_out, dtype=np.float64) * (rate / target_rate)
    idx = np.floor(source_pos).astype(np.int64)
    np.clip(idx, 0, len(pcm) - 2, out=idx)
    frac = (source_pos - idx).astype(np.float32)
    return (pcm[idx] * (1.0 - frac) + pcm[idx + 1] * frac).astype(np.float32)


def _hz_to_mel(hz: np.ndarray) -> np.ndarray:
    return 2595.0 * np.log10(1.0 + hz / 700.0)


def _mel_to_hz(mel: np.ndarray) -> np.ndarray:
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def _mel_filterbank(rate: int, n_fft: int) -> np.ndarray:
    low = _hz_to_mel(np.array(80.0))
    high = _hz_to_mel(np.array(min(7600.0, rate / 2 - 200.0)))
    points = _mel_to_hz(np.linspace(low, high, N_MELS + 2))
    bins = np.floor((n_fft + 1) * points / rate).astype(int)
    bank = np.zeros((N_MELS, n_fft // 2 + 1), dtype=np.float32)
    for m in range(1, N_MELS + 1):
        left, center, right = bins[m - 1], bins[m], bins[m + 1]
        if center == left:
            center = left + 1
        if right == center:
            right = center + 1
        for k in range(left, center):
            bank[m - 1, k] = (k - left) / max(1, center - left)
        for k in range(center, right):
            bank[m - 1, k] = (right - k) / max(1, right - center)
    return bank


def log_mel_frames(pcm: np.ndarray, rate: int = 16000) -> tuple[np.ndarray, int]:
    """25 ms / 10 ms mean-normalised log-mel filterbank frames."""
    frame = max(256, int(round(rate * FRAME_MS / 1000.0)))
    hop = max(64, int(round(rate * HOP_MS / 1000.0)))
    if len(pcm) < frame:
        pad = np.full(frame - len(pcm), _EPS, dtype=np.float32)
        pcm = np.concatenate([pcm, pad])
    window = np.hanning(frame).astype(np.float32)
    n_fft = 1 << (frame - 1).bit_length()
    filterbank = _mel_filterbank(rate, n_fft)
    starts = np.arange(0, len(pcm) - frame + 1, hop)
    if len(starts) == 0:
        starts = np.array([0])
    frames = np.stack([pcm[s:s + frame] * window for s in starts])
    spectrum = np.abs(np.fft.rfft(frames, n_fft)).astype(np.float32)
    mel = spectrum @ filterbank.T
    log_mel = np.log(mel + 1e-4)
    # Per-frequency cepstral mean normalisation removes static colouring and
    # constant-gain differences between takes.
    log_mel -= log_mel.mean(axis=0, keepdims=True)
    norms = np.linalg.norm(log_mel, axis=1, keepdims=True)
    return (log_mel / np.maximum(norms, _EPS)).astype(np.float32), hop


def _frame_energy(pcm: np.ndarray, hop: int, frame: int) -> np.ndarray:
    starts = np.arange(0, max(1, len(pcm) - frame + 1), hop)
    energy = np.array([
        float(np.mean(pcm[s:s + frame] ** 2)) for s in starts
    ], dtype=np.float32)
    return np.log(energy + _EPS)


def _normalised_corr(seq_a: np.ndarray, seq_b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Cross-correlation of unit-norm row sequences over every offset.

    Returns ``(cosine, overlaps)`` for offsets placing seq_b's frame 0 at
    seq_a offset k (k ranges 1-len(b) .. len(a)-1).
    """
    na, nb = len(seq_a), len(seq_b)
    n = na + nb - 1
    nfft = 1 << (n - 1).bit_length()
    # Convolution with the reversed sequence equals correlation.
    fa = np.fft.rfft(seq_a, nfft, axis=0)
    fb = np.fft.rfft(seq_b[::-1], nfft, axis=0)
    corr = np.fft.irfft(fa * fb, nfft, axis=0)[:n].sum(axis=1)
    offsets = np.arange(1 - nb, na)
    overlaps = (np.minimum(na, nb + offsets) - np.maximum(0, offsets)).astype(np.int64)
    # Each frame is unit norm, so the mean cosine is the dot-product sum
    # divided by the number of overlapping frame pairs.
    return np.clip(corr / np.maximum(overlaps, 1), -1.0, 1.0), overlaps


def _resample_segment(seq: np.ndarray, n_out: int) -> np.ndarray:
    """Sub-frame linear resampling of a frame segment to ``n_out`` rows."""
    n_out = max(2, n_out)
    if n_out == len(seq):
        return seq
    pos = np.arange(n_out, dtype=np.float64) * (len(seq) - 1) / max(1, n_out - 1)
    idx = np.floor(pos).astype(np.int64)
    np.clip(idx, 0, len(seq) - 2, out=idx)
    frac = (pos - idx).astype(np.float32)[:, None]
    return (seq[idx] * (1.0 - frac) + seq[idx + 1] * frac).astype(np.float32)


def _coarse_alignment(reference: np.ndarray, candidate: np.ndarray) -> tuple[float, int, int, int]:
    """FFT alignment on a 30 ms coarse grid (every third fine frame)."""
    ref_coarse = reference[::3]
    cand_coarse = candidate[::3]
    swapped = len(cand_coarse) > len(ref_coarse)
    long, short = (cand_coarse, ref_coarse) if swapped else (ref_coarse, cand_coarse)
    if len(short) < 2:
        return 0.0, 0, 0, 0
    cosine, overlaps = _normalised_corr(long, short)
    min_coarse = max(2, MIN_OVERLAP_FRAMES // 3)
    eligible = overlaps >= min(min_coarse, len(short))
    if not eligible.any():
        return 0.0, 0, 0, 0
    # Only compare offsets that use nearly the whole shorter sequence: this
    # rules out boundary alignments backed by a handful of frames, without
    # forcing two unrelated recordings into a full-length false alignment.
    full_overlap = int(overlaps[eligible].max())
    eligible &= overlaps >= full_overlap - 1
    cosine = np.where(eligible, cosine, -2.0)
    chosen = int(np.argmax(cosine))
    offset = (1 - len(short)) + chosen  # short coarse-frame 0 on the long axis
    start_long = max(0, offset) * 3
    start_short = max(0, -offset) * 3
    overlap = (min(len(short) - max(0, -offset), len(long) - max(0, offset))) * 3
    if swapped:
        return float(cosine[chosen]), start_short, start_long, overlap
    return float(cosine[chosen]), start_long, start_short, overlap


def _segment_score(reference: np.ndarray, candidate: np.ndarray,
                   hint_ref: int, hint_cand: int) -> tuple[float, int, int, int, float]:
    """Score the shared segment after warping both sides to one frame grid.

    The coarse FFT pass locates the offset; the overlapping blocks are then
    resampled to a common length (absorbing constant playback-speed drift) and
    compared as whole unit-norm sequences.  Returns
    ``(score, reference_start, candidate_start, reference_overlap, path_ratio)``.
    """
    min_overlap = min(MIN_OVERLAP_FRAMES, len(reference), len(candidate))
    room_ref = len(reference) - hint_ref
    room_cand = len(candidate) - hint_cand
    if room_ref < min_overlap or room_cand < min_overlap:
        return 0.0, 0, 0, 0, 1.0
    best = (-2.0, hint_ref, hint_cand, min_overlap, 1.0)
    # Let the segment starts and lengths flex within one coarse frame so the
    # coarse-grid offset can be corrected on the fine grid.
    span = min(room_ref, room_cand)
    for shift_ref in range(-6, 7):
        for shift_cand in range(-6, 7):
            sr = hint_ref + shift_ref
            sc = hint_cand + shift_cand
            if sr < 0 or sc < 0:
                continue
            n_ref = min(span, len(reference) - sr)
            n_cand = min(span, len(candidate) - sc)
            if n_ref < min_overlap or n_cand < min_overlap:
                continue
            block_ref = reference[sr:sr + n_ref]
            block_cand = candidate[sc:sc + n_cand]
            target = max(n_ref, n_cand)
            warped_ref = _resample_segment(block_ref, target)
            warped_cand = _resample_segment(block_cand, target)
            raw = float(np.clip(np.sum(warped_ref * warped_cand) / target, -1.0, 1.0))
            # A short accidental match must not rival a full shared segment.
            cover_penalty = math.sqrt(min(n_ref, n_cand) / max(1, min(len(reference), len(candidate))))
            score = raw * cover_penalty
            if score > best[0]:
                best = (score, sr, sc, min(n_ref, n_cand), n_ref / max(1, n_cand))
    if best[3] < min_overlap:
        return 0.0, 0, 0, 0, 1.0
    return best


def _best_alignment(reference: np.ndarray, candidate: np.ndarray) -> tuple[float, int, int, int, float]:
    """Coarse FFT offset followed by whole-segment warped refinement."""
    _, start_ref, start_cand, _ = _coarse_alignment(reference, candidate)
    return _segment_score(reference, candidate, start_ref, start_cand)


def _add_deltas(frames: np.ndarray) -> np.ndarray:
    """Append temporal delta and delta-delta channels (standard 9-point window)."""
    if len(frames) < 9:
        pad = np.repeat(frames[:1], 9 - len(frames), axis=0)
        frames = np.concatenate([pad, frames], axis=0)
    kernel = np.array([4, 3, 2, 1, 0, -1, -2, -3, -4], dtype=np.float32)
    delta = np.zeros_like(frames)
    for t in range(len(frames)):
        acc = np.zeros(frames.shape[1], dtype=np.float32)
        for n, weight in enumerate(kernel, start=-4):
            acc += weight * frames[min(max(t + n, 0), len(frames) - 1)]
        delta[t] = acc / 60.0
    stacked = np.concatenate([frames, 1.5 * delta], axis=1)
    norms = np.linalg.norm(stacked, axis=1, keepdims=True)
    return (stacked / np.maximum(norms, _EPS)).astype(np.float32)


@dataclass
class Overlap:
    score: float
    coverage: float
    energy_rank: float
    level_ratio: float
    speed_factor: float
    path_ratio: float
    a_start_ms: int
    a_end_ms: int
    b_start_ms: int
    b_end_ms: int


def _rank_correlation(x: np.ndarray, y: np.ndarray) -> float:
    if len(x) < 3:
        return 0.0
    rx = np.argsort(np.argsort(x)).astype(np.float32)
    ry = np.argsort(np.argsort(y)).astype(np.float32)
    rx -= rx.mean()
    ry -= ry.mean()
    denom = math.sqrt(float((rx ** 2).sum()) * float((ry ** 2).sum()))
    return float((rx * ry).sum() / denom) if denom > _EPS else 0.0


def compare_pcm(pcm_a: np.ndarray, rate_a: int, pcm_b: np.ndarray, rate_b: int) -> Overlap:
    """Locate the shared segment of two takes and score their common origin."""
def _time_scale_pcm(pcm: np.ndarray, factor: float) -> np.ndarray:
    """Sample-level linear time scaling; factor > 1 shortens the playback."""
    if abs(factor - 1.0) < 1e-3 or len(pcm) < 2:
        return pcm
    n = max(2, int(round(len(pcm) / factor)))
    pos = np.arange(n, dtype=np.float64) * factor
    idx = np.floor(pos).astype(np.int64)
    np.clip(idx, 0, len(pcm) - 2, out=idx)
    frac = (pos - idx).astype(np.float32)
    return (pcm[idx] * (1.0 - frac) + pcm[idx + 1] * frac).astype(np.float32)


def compare_pcm(pcm_a: np.ndarray, rate_a: int, pcm_b: np.ndarray, rate_b: int) -> Overlap:
    """Locate the shared segment of two takes and score their common origin."""
    a = resample_linear(pcm_a, rate_a)
    b_native = resample_linear(pcm_b, rate_b)
    frame_size = int(round(16000 * FRAME_MS / 1000.0))
    frames_a, hop = log_mel_frames(a)
    frames_a = _add_deltas(frames_a)
    energy_a = _frame_energy(a, hop, frame_size)
    rms_a = float(np.sqrt(np.mean(a ** 2)) + _EPS)
    rms_b = float(np.sqrt(np.mean(b_native ** 2)) + _EPS)

    best = None
    for factor in SPEED_GRID:
        # Compensate playback speed at sample level so frame grids stay aligned.
        b = _time_scale_pcm(b_native, factor)
        frames_b = _add_deltas(log_mel_frames(b)[0])
        score, start_a, start_b, overlap_frames, path_ratio = _best_alignment(frames_a, frames_b)
        candidate = (score, factor, start_a, start_b, overlap_frames, path_ratio,
                     frames_b, b)
        if best is None or score > best[0]:
            best = candidate

    score, factor, start_a, start_b, overlap_frames, path_ratio, frames_b, b = best
    if overlap_frames < MIN_OVERLAP_FRAMES:
        # No acoustically meaningful shared segment: emit an empty location.
        return Overlap(0.0, 0.0, 0.0,
                       round(min(rms_a, rms_b) / max(rms_a, rms_b), 6),
                       1.0, 1.0, 0, 0, 0, 0)
    energy_b = _frame_energy(b, hop, frame_size)
    overlap_frames = max(2, min(overlap_frames, len(frames_a) - start_a,
                                len(frames_b) - start_b))
    end_a = min(len(frames_a), start_a + overlap_frames)
    end_b = min(len(frames_b), start_b + overlap_frames)
    coverage = overlap_frames / max(1, min(len(frames_a), len(frames_b)))
    common_energy_a = energy_a[start_a:start_a + overlap_frames]
    common_energy_b = energy_b[start_b:start_b + overlap_frames]
    n = min(len(common_energy_a), len(common_energy_b))
    energy_rank = _rank_correlation(common_energy_a[:n], common_energy_b[:n])
    level_ratio = min(rms_a, rms_b) / max(rms_a, rms_b)

    def to_ms(index: int) -> int:
        return int(round(index * HOP_MS))

    return Overlap(
        score=round(score, 6),
        coverage=round(float(coverage), 6),
        energy_rank=round(energy_rank, 6),
        level_ratio=round(level_ratio, 6),
        speed_factor=round(factor, 4),
        path_ratio=round(float(path_ratio), 6),
        a_start_ms=to_ms(start_a),
        a_end_ms=to_ms(end_a),
        b_start_ms=to_ms(start_b),
        b_end_ms=to_ms(end_b),
    )


def compare_wav(wav_a: bytes, wav_b: bytes) -> Overlap:
    pcm_a, rate_a = read_wav(wav_a)
    pcm_b, rate_b = read_wav(wav_b)
    return compare_pcm(pcm_a, rate_a, pcm_b, rate_b)


def feature_vector(overlap: Overlap) -> list[float]:
    """Classifier features; order is part of the stored model contract."""
    return [overlap.score, overlap.coverage, overlap.energy_rank, overlap.level_ratio]


FEATURE_NAMES = ("frame_cosine", "overlap_coverage", "energy_rank_corr", "level_ratio")
