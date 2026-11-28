import pytest

from flowforge.devices.sim.pitot import pitot_pressure_pa


@pytest.mark.parametrize(("speed_m_s", "expected_pa"), [(4.0, 9.6), (18.0, 194.4)])
def test_pitot_at_reference_air_density(speed_m_s, expected_pa):
    assert pitot_pressure_pa(speed_m_s, 1.2) == pytest.approx(expected_pa)


def test_factor_and_offset_are_applied_in_pressure_space():
    assert pitot_pressure_pa(10.0, 1.2, calibration_factor=1.25, offset_pa=1.5) == pytest.approx(
        39.9
    )


def test_zero_flow_preserves_signed_sensor_bias():
    assert pitot_pressure_pa(0.0, 1.2, offset_pa=-0.3) == -0.3


@pytest.mark.parametrize(
    "override",
    [
        {"speed_m_s": -1.0},
        {"air_density_kg_m3": 0.0},
        {"air_density_kg_m3": -1.0},
        {"calibration_factor": 0.0},
        {"calibration_factor": -1.0},
        {"speed_m_s": float("nan")},
        {"air_density_kg_m3": float("inf")},
        {"calibration_factor": float("inf")},
        {"offset_pa": float("nan")},
    ],
)
def test_invalid_model_inputs_are_rejected(override):
    args = {"speed_m_s": 4.0, "air_density_kg_m3": 1.2}
    with pytest.raises(ValueError, match="Pitot model inputs|speed must be nonnegative"):
        pitot_pressure_pa(**(args | override))


def test_nonfinite_modeled_pressure_is_rejected():
    with pytest.raises(ValueError, match="modeled Pitot pressure must be finite"):
        pitot_pressure_pa(1e300, 1.2)
