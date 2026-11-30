"""Rank phoneme n-gram exemplars with corpus-fitted inverse document frequencies."""
from collections import Counter
from hashlib import sha256
import json
import math

from core.errors import DomainError


def grams(tokens):
    marked = ["^", *tokens, "$"]
    return Counter(tuple(marked[i:i + n]) for n in (1, 2, 3) for i in range(len(marked) - n + 1))


def nearest(tokens, examples):
    if len(examples) < 3:
        raise DomainError(409, "Three same-language curated phoneme exemplars are required")
    sample_counts = [grams(example["token_sequence"]) for example in examples]
    counts = Counter(term for sample in sample_counts for term in sample)
    inverse = {term: 1 + math.log((1 + len(examples)) / (1 + n)) for term, n in counts.items()}

    def project(vector):
        weighted = {k: (1 + math.log(v)) * inverse[k] for k, v in vector.items() if k in inverse}
        norm = math.sqrt(sum(w*w for w in weighted.values()))
        return {k: w/norm for k, w in weighted.items()} if norm else {}

    query = project(grams(tokens))
    ranked = []
    for example, sample in zip(examples, sample_counts, strict=True):
        dot = min(1.0, sum(query.get(k, 0) * w for k, w in project(sample).items()))
        ranked.append({"ref": example["ref"], "score": round(dot, 6)})
    ranked.sort(key=lambda v: (-v["score"], v["ref"]))
    first, second = ranked[:2]
    fingerprint = sha256(json.dumps(examples, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return ranked[:3], first["score"] < .24 or first["score"] - second["score"] <= .08, fingerprint
