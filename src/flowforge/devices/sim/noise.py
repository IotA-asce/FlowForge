"""Counter-based noise helpers shared by simulated sensors."""

import math

_MASK_64 = (1 << 64) - 1
_GOLDEN_RATIO_64 = 0x9E3779B97F4A7C15


def _counter_white_noise(seed: int, sample_index: int, standard_deviation: float) -> float:
    """Return bounded uniform white noise with the requested RMS deviation.

    Callers validate the seed, sample index, and deviation before using this
    internal helper. Counter-based generation makes each sample independently
    replayable without mutable PRNG state.
    """
    value = ((seed & _MASK_64) + (sample_index + 1) * _GOLDEN_RATIO_64) & _MASK_64
    value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & _MASK_64
    value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & _MASK_64
    value ^= value >> 31

    # Midpoints of the 2**53 equiprobable bins avoid ever reaching the endpoints.
    unit_value = ((value >> 11) + 0.5) / (1 << 53)
    return (unit_value - 0.5) * math.sqrt(12.0) * standard_deviation
