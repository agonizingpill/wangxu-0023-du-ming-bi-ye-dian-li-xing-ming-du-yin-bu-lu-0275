"""Discriminator fitting: fold separation, threshold and inference."""
import numpy as np
import pytest

from core.errors import DomainError
from domain import origin_model


def _library(n_per_class=5, separable=True):
    rng = np.random.default_rng(0)
    pairs = []
    for i in range(n_per_class):
        if separable:
            features = [rng.uniform(0.7, 1.0), rng.uniform(0.7, 1.0),
                        rng.uniform(0.6, 1.0), rng.uniform(0.6, 1.0)]
        else:
            features = list(rng.normal(0.5, 0.2, size=4))
        pairs.append({"clip_a": f"SA{i:02d}", "clip_b": f"SB{i:02d}",
                      "label": True, "features": features})
    for i in range(n_per_class):
        if separable:
            features = [rng.uniform(0.0, 0.35), rng.uniform(0.0, 0.35),
                        rng.uniform(-0.1, 0.4), rng.uniform(0.2, 1.0)]
        else:
            features = list(rng.normal(0.5, 0.2, size=4))
        pairs.append({"clip_a": f"DA{i:02d}", "clip_b": f"DB{i:02d}",
                      "label": False, "features": features})
    return pairs


def test_fit_separates_folds_without_shared_clips():
    fitted = origin_model.fit("ORIG-T1", "cmn", _library())
    assert fitted.metrics["acceptance_accuracy"] == 1.0
    train_clips = {c for row in fitted.train_rows for c in (row["clip_a"], row["clip_b"])}
    accept_clips = {c for row in fitted.accept_rows for c in (row["clip_a"], row["clip_b"])}
    assert not (train_clips & accept_clips)
    assert len(fitted.weights) == 4
    assert len(fitted.digest) == 64


def test_inference_orders_same_above_distinct():
    fitted = origin_model.fit("ORIG-T2", "cmn", _library())
    row = {"coefficients": {"weights": fitted.weights, "bias": fitted.bias}}
    same = origin_model.score(row, [0.9, 0.95, 0.8, 0.9])
    distinct = origin_model.score(row, [0.1, 0.1, 0.0, 0.5])
    assert same > fitted.threshold > distinct


def test_rejects_cross_fold_clip_leak():
    library = _library()
    # Force one clip to appear in many pairs so the deterministic split leaks.
    library.append({"clip_a": "SA00", "clip_b": "ZZ99", "label": False,
                    "features": [0.1, 0.1, 0.1, 0.5]})
    with pytest.raises(DomainError):
        origin_model.fit("ORIG-T3", "cmn", library)


def test_requires_both_classes_in_acceptance():
    tiny = _library(n_per_class=1)
    with pytest.raises(DomainError):
        origin_model.fit("ORIG-T4", "cmn", tiny)
