"""Exact internal units and derived randomness.

Credits are integers in thousandths and times are integer milliseconds, so sums never
drift. Randomness is derived by hashing the run seed with a label, so no random stream
depends on how often another was used, or on real-world timing.
"""

import hashlib
import random


def to_milli(value: float) -> int:
    return round(value * 1000)


def from_milli(value: int) -> float:
    return value / 1000


def derive_seed(seed: int, *labels: object) -> int:
    text = "|".join(map(str, (seed, *labels)))
    return int.from_bytes(hashlib.blake2b(text.encode(), digest_size=6).digest(), "big")


def derive_rng(seed: int, *labels: object) -> random.Random:
    return random.Random(derive_seed(seed, *labels))
