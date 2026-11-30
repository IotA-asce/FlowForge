"""Deterministic load-cell counts for the simulator."""

import math


def load_cell_counts(force_n: float, *, slope_counts_per_n: float, zero_counts: float) -> int:
    """Return the modeled reading in integer counts.

    The slope can be negative for a reversed sensor polarity. Quantization
    rounds to the nearest count, with ties going to the even integer.
    """
    if not all(math.isfinite(value) for value in (force_n, slope_counts_per_n, zero_counts)):
        raise ValueError("load-cell model inputs must be finite")
    if slope_counts_per_n == 0:
        raise ValueError("load-cell slope must be nonzero")

    modeled_counts = zero_counts + slope_counts_per_n * force_n
    if not math.isfinite(modeled_counts):
        raise ValueError("modeled load-cell counts must be finite")
    return round(modeled_counts)
