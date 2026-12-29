"""Pure standard-library statistical rigor utilities (bootstrap CI & permutation tests)."""

from __future__ import annotations

import itertools
import math
import random
import statistics
from collections.abc import Sequence


def _percentile(sorted_vals: list[float], q: float) -> float:
    """Compute linear-interpolated percentile at quantile q in [0.0, 1.0]."""
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    q = max(0.0, min(1.0, q))
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def bootstrap_ci(
    values: Sequence[float],
    *,
    n_boot: int = 5000,
    alpha: float = 0.05,
    seed: int = 42,
) -> dict[str, float]:
    """Compute percentile bootstrap confidence interval for the mean."""
    if n_boot <= 0:
        raise ValueError("n_boot must be positive")
    if not (0.0 < alpha < 1.0):
        raise ValueError("alpha must be in (0, 1)")

    xs = [float(v) for v in values]
    n = len(xs)
    if n == 0:
        return {"mean": 0.0, "ci_low": 0.0, "ci_high": 0.0, "std": 0.0, "n": 0}
    mean_val = sum(xs) / n
    if n == 1:
        return {
            "mean": round(mean_val, 6),
            "ci_low": round(mean_val, 6),
            "ci_high": round(mean_val, 6),
            "std": 0.0,
            "n": 1,
        }

    std_val = statistics.stdev(xs)
    rng = random.Random(seed)
    boot_means: list[float] = []
    for _ in range(n_boot):
        sample = rng.choices(xs, k=n)
        boot_means.append(sum(sample) / n)
    boot_means.sort()

    ci_low = _percentile(boot_means, alpha / 2.0)
    ci_high = _percentile(boot_means, 1.0 - alpha / 2.0)
    return {
        "mean": round(mean_val, 6),
        "ci_low": round(ci_low, 6),
        "ci_high": round(ci_high, 6),
        "std": round(std_val, 6),
        "n": n,
    }


def paired_bootstrap_diff_ci(
    a: Sequence[float],
    b: Sequence[float],
    *,
    n_boot: int = 5000,
    alpha: float = 0.05,
    seed: int = 42,
) -> dict[str, float]:
    """Compute percentile bootstrap confidence interval for the paired mean difference (a - b)."""
    if len(a) != len(b):
        raise ValueError(f"Paired sequences must have equal length: {len(a)} != {len(b)}")
    if n_boot <= 0:
        raise ValueError("n_boot must be positive")
    if not (0.0 < alpha < 1.0):
        raise ValueError("alpha must be in (0, 1)")

    diffs = [float(x) - float(y) for x, y in zip(a, b)]
    n = len(diffs)
    if n == 0:
        return {"mean_diff": 0.0, "ci_low": 0.0, "ci_high": 0.0, "n": 0}
    mean_diff = sum(diffs) / n
    if n == 1:
        return {
            "mean_diff": round(mean_diff, 6),
            "ci_low": round(mean_diff, 6),
            "ci_high": round(mean_diff, 6),
            "n": 1,
        }

    rng = random.Random(seed)
    boot_diffs: list[float] = []
    for _ in range(n_boot):
        sample = rng.choices(diffs, k=n)
        boot_diffs.append(sum(sample) / n)
    boot_diffs.sort()

    ci_low = _percentile(boot_diffs, alpha / 2.0)
    ci_high = _percentile(boot_diffs, 1.0 - alpha / 2.0)
    return {
        "mean_diff": round(mean_diff, 6),
        "ci_low": round(ci_low, 6),
        "ci_high": round(ci_high, 6),
        "n": n,
    }


def paired_permutation_pvalue(
    a: Sequence[float],
    b: Sequence[float],
    *,
    n_perm: int = 10000,
    seed: int = 42,
) -> float:
    """Two-sided paired sign-flip permutation test p-value for (a - b).

    Uses exact enumeration of all 2^n sign flips when len(a) <= 12, and
    deterministic Monte-Carlo sign-flip resampling when len(a) > 12.
    """
    if len(a) != len(b):
        raise ValueError(f"Paired sequences must have equal length: {len(a)} != {len(b)}")
    if n_perm <= 0:
        raise ValueError("n_perm must be positive")

    diffs = [float(x) - float(y) for x, y in zip(a, b)]
    n = len(diffs)
    if n == 0 or all(abs(d) <= 1e-12 for d in diffs):
        return 1.0

    obs = abs(sum(diffs))
    eps = max(1e-12, 1e-12 * abs(obs))

    if n <= 12:
        total = 1 << n
        extreme = 0
        for signs in itertools.product((-1.0, 1.0), repeat=n):
            stat = abs(sum(s * d for s, d in zip(signs, diffs)))
            if stat >= obs - eps:
                extreme += 1
        return round(extreme / total, 6)

    rng = random.Random(seed)
    extreme = 0
    for _ in range(n_perm):
        stat = 0.0
        for d in diffs:
            if rng.getrandbits(1):
                stat += d
            else:
                stat -= d
        if abs(stat) >= obs - eps:
            extreme += 1
    return round((extreme + 1) / (n_perm + 1), 6)
