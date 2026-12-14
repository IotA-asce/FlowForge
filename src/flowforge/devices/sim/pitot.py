"""Deterministic differential pressure for a simulated Pitot probe."""

import math

from .noise import _counter_white_noise


def pitot_pressure_pa(
    speed_m_s: float,
    air_density_kg_m3: float,
    *,
    calibration_factor: float = 1.0,
    offset_pa: float = 0.0,
    offset_drift_pa_per_s: float = 0.0,
    elapsed_us: int = 0,
    noise_std_pa: float = 0.0,
    seed: int = 0,
    sample_index: int = 0,
) -> float:
    """Return simulated differential pressure in pascals.

    The dimensionless calibration factor inverts the measurement relation
    between airspeed and pressure. The signed offset models sensor bias.
    ``offset_drift_pa_per_s`` adds a signed linear bias over elapsed virtual
    time; ``elapsed_us`` uses the simulator clock's integer microseconds.
    Optional bounded white noise is additive in pressure space and indexed by
    seed and sample number. ``noise_std_pa`` is its RMS standard deviation.
    """
    if not all(
        math.isfinite(value)
        for value in (
            speed_m_s,
            air_density_kg_m3,
            calibration_factor,
            offset_pa,
            offset_drift_pa_per_s,
            noise_std_pa,
        )
    ):
        raise ValueError("Pitot model inputs must be finite")
    if speed_m_s < 0 or air_density_kg_m3 <= 0 or calibration_factor <= 0:
        raise ValueError(
            "speed must be nonnegative and density and calibration factor must be positive"
        )
    if noise_std_pa < 0:
        raise ValueError("Pitot noise standard deviation must be finite and nonnegative")
    if type(elapsed_us) is not int:
        raise TypeError("Pitot elapsed time must be an integer number of microseconds")
    if elapsed_us < 0:
        raise ValueError("Pitot elapsed time must be nonnegative")
    if type(seed) is not int:
        raise TypeError("Pitot seed must be an integer")
    if type(sample_index) is not int:
        raise TypeError("Pitot sample index must be an integer")
    if sample_index < 0:
        raise ValueError("Pitot sample index must be nonnegative")

    try:
        elapsed_s = elapsed_us / 1_000_000.0
    except OverflowError as exc:
        raise ValueError("Pitot elapsed time is too large to represent") from exc

    scaled_speed = speed_m_s / calibration_factor
    pressure_pa = (
        0.5 * air_density_kg_m3 * scaled_speed * scaled_speed
        + offset_pa
        + offset_drift_pa_per_s * elapsed_s
    )
    if noise_std_pa:
        pressure_pa += _counter_white_noise(seed, sample_index, noise_std_pa)
    if not math.isfinite(pressure_pa):
        raise ValueError("modeled Pitot pressure must be finite")
    return pressure_pa
