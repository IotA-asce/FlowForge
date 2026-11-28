"""Deterministic differential pressure for a simulated Pitot probe."""

import math


def pitot_pressure_pa(
    speed_m_s: float,
    air_density_kg_m3: float,
    *,
    calibration_factor: float = 1.0,
    offset_pa: float = 0.0,
) -> float:
    """Return simulated differential pressure in pascals.

    The dimensionless calibration factor inverts the measurement relation
    between airspeed and pressure. The signed offset models sensor bias.
    """
    if not all(
        math.isfinite(value)
        for value in (speed_m_s, air_density_kg_m3, calibration_factor, offset_pa)
    ):
        raise ValueError("Pitot model inputs must be finite")
    if speed_m_s < 0 or air_density_kg_m3 <= 0 or calibration_factor <= 0:
        raise ValueError(
            "speed must be nonnegative and density and calibration factor must be positive"
        )

    scaled_speed = speed_m_s / calibration_factor
    pressure_pa = 0.5 * air_density_kg_m3 * scaled_speed * scaled_speed + offset_pa
    if not math.isfinite(pressure_pa):
        raise ValueError("modeled Pitot pressure must be finite")
    return pressure_pa
