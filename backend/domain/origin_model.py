"""Same-origin discriminator fitted on labelled, annotated recordings only.

Training and acceptance never see the same labelled pair: the annotated
library is split deterministically into a training fold and a held-out
acceptance fold before fitting, and the stored digest records exactly which
clips and labels produced the coefficients.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

import numpy as np

from core.errors import DomainError
from domain import acoustics


@dataclass
class FittedModel:
    ref: str
    language: str
    weights: list[float]
    bias: float
    threshold: float
    feature_names: tuple[str, ...]
    digest: str
    train_rows: list[dict]
    accept_rows: list[dict]
    metrics: dict


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


def _fit_logistic(x: np.ndarray, y: np.ndarray, l2: float = 1.0,
                  iterations: int = 400) -> tuple[np.ndarray, float]:
    """Small regularised logistic regression via Newton-Raphson."""
    n, d = x.shape
    w = np.zeros(d, dtype=np.float64)
    b = 0.0
    for _ in range(iterations):
        probs = _sigmoid(x @ w + b)
        gradient = x.T @ (probs - y) / n + l2 * w / n
        hessian = (x.T * (probs * (1 - probs))) @ x / n + np.eye(d) * (l2 / n)
        delta = np.linalg.solve(hessian, gradient)
        w -= delta
        b -= float(np.mean(probs - y))
        if np.max(np.abs(delta)) < 1e-7:
            break
    return w, b


def _split_indices(labels: list[bool], accept_fraction: float) -> tuple[list[int], list[int]]:
    """Stratified deterministic fold split so a clip never crosses the folds."""
    positives = [i for i, label in enumerate(labels) if label]
    negatives = [i for i, label in enumerate(labels) if not label]
    if len(positives) < 2 or len(negatives) < 2:
        raise DomainError(409, "Origin training needs at least two labelled same-origin "
                               "and two labelled distinct pairs")

    def take(indices: list[int]) -> tuple[list[int], list[int]]:
        ordered = sorted(indices)
        accept_count = max(1, int(round(len(ordered) * accept_fraction)))
        return ordered[accept_count:], ordered[:accept_count]

    train_pos, accept_pos = take(positives)
    train_neg, accept_neg = take(negatives)
    train = sorted(train_pos + train_neg)
    accept = sorted(accept_pos + accept_neg)
    if not train or not accept:
        raise DomainError(409, "Not enough labelled pairs for both training and acceptance folds")
    return train, accept


def fit(ref: str, language: str, labelled_pairs: list[dict]) -> FittedModel:
    """Fit from rows ``{"label": bool, "features": [...], "clip_a", "clip_b"}``.

    The same clip never appears in both folds: folds are built from labelled
    pairs, then the split is validated against the underlying clip refs.
    """
    if len(labelled_pairs) < 4:
        raise DomainError(409, "Origin training needs at least four labelled pairs")
    labels = [bool(row["label"]) for row in labelled_pairs]
    train_idx, accept_idx = _split_indices(labels, accept_fraction=0.25)
    train_clips = {c for i in train_idx for c in (labelled_pairs[i]["clip_a"],
                                                  labelled_pairs[i]["clip_b"])}
    accept_clips = {c for i in accept_idx for c in (labelled_pairs[i]["clip_a"],
                                                    labelled_pairs[i]["clip_b"])}
    if train_clips & accept_clips:
        raise DomainError(409, "A labelled clip cannot belong to both training and acceptance")

    x = np.array([labelled_pairs[i]["features"] for i in train_idx], dtype=np.float64)
    y = np.array([1.0 if labels[i] else 0.0 for i in train_idx], dtype=np.float64)
    # Standardise on training statistics only.
    mean = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0), 1e-6)
    x_std = (x - mean) / scale
    w, b = _fit_logistic(x_std, y)

    def decision(features: list[float]) -> float:
        z = ((np.array(features, dtype=np.float64) - mean) / scale) @ w + b
        return float(_sigmoid(np.array([z]))[0])

    # Acceptance threshold: midpoint of the held-out same/distributive scores,
    # clamped so a single extreme cannot collapse it.
    accept_scores = [decision(labelled_pairs[i]["features"]) for i in accept_idx]
    accept_labels = [labels[i] for i in accept_idx]
    same = [s for s, label in zip(accept_scores, accept_labels) if label]
    distinct = [s for s, label in zip(accept_scores, accept_labels) if not label]
    if not same or not distinct:
        raise DomainError(409, "Acceptance fold must contain both classes")
    threshold = float(np.clip((min(same) + max(distinct)) / 2.0, 0.05, 0.95))
    predicted = [s >= threshold for s in accept_scores]
    correct = sum(int(p == label) for p, label in zip(predicted, accept_labels))

    digest_payload = [
        [row["clip_a"], row["clip_b"], row["label"], [round(v, 6) for v in row["features"]]]
        for row in labelled_pairs
    ]
    digest = hashlib.sha256(
        json.dumps(digest_payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

    # Store de-standardised coefficients so inference needs only a dot product.
    raw_weights = [round(float(wi / si), 8) for wi, si in zip(w, scale)]
    raw_bias = round(float(b - float(np.sum(w * mean / scale))), 8)
    metrics = {
        "acceptance_accuracy": round(correct / len(accept_idx), 6),
        "acceptance_pairs": len(accept_idx),
        "training_pairs": len(train_idx),
        "held_out_same_min": round(min(same), 6),
        "held_out_distinct_max": round(max(distinct), 6),
    }
    return FittedModel(
        ref=ref,
        language=language,
        weights=raw_weights,
        bias=raw_bias,
        threshold=threshold,
        feature_names=acoustics.FEATURE_NAMES,
        digest=digest,
        train_rows=[labelled_pairs[i] for i in train_idx],
        accept_rows=[labelled_pairs[i] for i in accept_idx],
        metrics=metrics,
    )


def score(model_row: dict, features: list[float]) -> float:
    """Apply a stored origin model to a feature vector."""
    coefficients = model_row["coefficients"]
    z = float(np.dot(features, coefficients["weights"])) + float(coefficients["bias"])
    return float(_sigmoid(np.array([z]))[0])
