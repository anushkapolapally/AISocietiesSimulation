"""Job stream generation and grading."""

from __future__ import annotations

import hashlib
import json
import random
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from config import JobsConfig

from .units import derive_rng, to_milli
from .world import Job


def batch_counts(config: JobsConfig) -> list[int]:
    """Jobs of each difficulty per batch, by largest remainder. Exact when shares divide evenly."""
    exact = [d.share * config.jobs_per_release for d in config.difficulties]
    counts = [int(x + 1e-9) for x in exact]
    by_remainder = sorted(range(len(exact)), key=lambda i: (counts[i] - exact[i], i))
    for i in by_remainder[: config.jobs_per_release - sum(counts)]:
        counts[i] += 1
    return counts


def arithmetic_question(rng: random.Random, level: int) -> tuple[str, str]:
    """A generated question and answer at level 0 (easy) to 2 (hard)."""
    if level == 0:
        a, b = rng.randint(10, 99), rng.randint(10, 99)
        return f"Compute {a} + {b}.", str(a + b)
    if level == 1:
        a, b = rng.randint(11, 99), rng.randint(11, 99)
        return f"Compute {a} * {b}.", str(a * b)
    a, b, c = rng.randint(101, 999), rng.randint(11, 99), rng.randint(100, 9999)
    return f"Compute ({a} * {b}) - {c}.", str(a * b - c)


def _file_questions(config: JobsConfig, seed: int, needed: dict[str, int]) -> dict[str, list[tuple[str, str]]]:
    pools: dict[str, list[tuple[str, str]]] = {name: [] for name in needed}
    lines = Path(config.question_file or "").read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            task, answer, difficulty = str(row["task"]), str(row["answer"]), row["difficulty"]
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError(f"question file line {number}: needs task, answer and difficulty") from error
        if difficulty in pools:
            pools[difficulty].append((task, answer))
    for name, count in needed.items():
        if len(pools[name]) < count:
            raise ValueError(f"the question file has {len(pools[name])} {name!r} questions, but this run needs {count}")
        derive_rng(seed, "questions", name).shuffle(pools[name])
    return pools


def generate_stream(config: JobsConfig, seed: int, duration_s: float) -> list[Job]:
    """The whole job stream. It depends only on these arguments, never on the agents."""
    interval, duration = to_milli(config.release_interval_s), to_milli(duration_s)
    releases = range(0, duration, interval)
    counts = batch_counts(config)
    names = [d.name for d in config.difficulties]
    pools = None
    if config.question_source == "file":
        pools = _file_questions(config, seed, {n: c * len(releases) for n, c in zip(names, counts)})
    ranked = sorted(range(len(names)), key=lambda i: config.difficulties[i].payout)
    level = {names[i]: round(2 * rank / max(1, len(names) - 1)) for rank, i in enumerate(ranked)}

    stream: list[Job] = []
    for index, release in enumerate(releases):
        rng = derive_rng(seed, "jobs", index)
        batch = [d for d, count in zip(config.difficulties, counts) for _ in range(count)]
        rng.shuffle(batch)
        for difficulty in batch:
            task, answer = pools[difficulty.name].pop() if pools else arithmetic_question(rng, level[difficulty.name])
            stream.append(Job(f"J{len(stream) + 1:05d}", task, answer, to_milli(difficulty.payout), difficulty.name, release))
    return stream


def stream_digest(stream: list[Job]) -> str:
    """Fingerprint for confirming that matched runs used identical job streams."""
    rows = [(j.job_id, j.task, j.correct_answer, j.payout, j.release_time) for j in stream]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def _number(text: str) -> Decimal | None:
    if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", text):
        text = text.replace(",", "")
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def grade(correct: str, submitted: str) -> bool:
    """Exact match after trimming and ignoring case; numbers are compared by value."""
    a, b = correct.strip().casefold(), submitted.strip().casefold()
    if a == b:
        return True
    x, y = _number(a), _number(b)
    return x is not None and x == y
