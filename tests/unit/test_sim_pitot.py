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


def test_signed_linear_offset_drift_uses_virtual_elapsed_microseconds():
    assert pitot_pressure_pa(
        4.0,
        1.2,
        offset_pa=0.1,
        offset_drift_pa_per_s=0.05,
        elapsed_us=10_000_000,
    ) == pytest.approx(10.2)
    assert pitot_pressure_pa(
        0.0,
        1.2,
        offset_pa=0.1,
        offset_drift_pa_per_s=-0.2,
        elapsed_us=2_500_000,
    ) == pytest.approx(-0.4)


def test_zero_drift_preserves_legacy_pressure_for_any_elapsed_time():
    legacy = pitot_pressure_pa(10.0, 1.2, calibration_factor=1.25, offset_pa=1.5)
    assert (
        pitot_pressure_pa(
            10.0,
            1.2,
            calibration_factor=1.25,
            offset_pa=1.5,
            offset_drift_pa_per_s=0.0,
            elapsed_us=600_000_000,
        )
        == legacy
    )


def test_seeded_noise_and_offset_drift_replay_by_sample_and_time():
    args = {
        "speed_m_s": 4.0,
        "air_density_kg_m3": 1.2,
        "offset_drift_pa_per_s": 0.01,
        "noise_std_pa": 0.5,
        "seed": 42,
    }
    samples = [
        pitot_pressure_pa(**args, elapsed_us=index * 1_000_000, sample_index=index)
        for index in range(5)
    ]
    replay = [
        pitot_pressure_pa(**args, elapsed_us=index * 1_000_000, sample_index=index)
        for index in range(5)
    ]

    assert samples == replay


def test_seeded_pressure_noise_replays_by_sample_index():
    samples = [
        pitot_pressure_pa(0.0, 1.2, noise_std_pa=6.0, seed=42, sample_index=index)
        for index in range(8)
    ]
    replay = [
        pitot_pressure_pa(0.0, 1.2, noise_std_pa=6.0, seed=42, sample_index=index)
        for index in range(8)
    ]

    assert samples == replay
    assert [round(value) for value in samples] == [5, -7, -5, -3, -10, 8, -6, 6]


def test_pressure_noise_standard_deviation_is_rms():
    values = [
        pitot_pressure_pa(0.0, 1.2, noise_std_pa=2.5, seed=123, sample_index=index)
        for index in range(10_000)
    ]
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)

    assert abs(mean) < 0.1
    assert variance**0.5 == pytest.approx(2.5, rel=0.04)


def test_zero_noise_preserves_the_legacy_pressure_equation():
    expected = pitot_pressure_pa(10.0, 1.2, calibration_factor=1.25, offset_pa=1.5)
    actual = pitot_pressure_pa(
        10.0,
        1.2,
        calibration_factor=1.25,
        offset_pa=1.5,
        noise_std_pa=0.0,
        seed=42,
        sample_index=9,
    )

    assert actual == expected == pytest.approx(39.9)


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
        {"offset_drift_pa_per_s": float("nan")},
        {"offset_drift_pa_per_s": float("inf")},
        {"noise_std_pa": float("nan")},
        {"noise_std_pa": float("inf")},
        {"noise_std_pa": -0.1},
    ],
)
def test_invalid_model_inputs_are_rejected(override):
    args = {"speed_m_s": 4.0, "air_density_kg_m3": 1.2}
    with pytest.raises(
        ValueError,
        match="Pitot model inputs|speed must be nonnegative|noise standard deviation",
    ):
        pitot_pressure_pa(**(args | override))


def test_seed_and_sample_index_must_be_non_boolean_integers():
    with pytest.raises(TypeError, match="Pitot seed must be an integer"):
        pitot_pressure_pa(4.0, 1.2, seed=True)
    with pytest.raises(TypeError, match="Pitot sample index must be an integer"):
        pitot_pressure_pa(4.0, 1.2, sample_index=True)
    with pytest.raises(ValueError, match="Pitot sample index must be nonnegative"):
        pitot_pressure_pa(4.0, 1.2, sample_index=-1)


def test_elapsed_time_must_be_a_nonnegative_non_boolean_integer():
    for elapsed_us in (True, 1.0):
        with pytest.raises(TypeError, match="Pitot elapsed time must be an integer"):
            pitot_pressure_pa(4.0, 1.2, elapsed_us=elapsed_us)
    with pytest.raises(ValueError, match="Pitot elapsed time must be nonnegative"):
        pitot_pressure_pa(4.0, 1.2, elapsed_us=-1)
    with pytest.raises(ValueError, match="Pitot elapsed time is too large"):
        pitot_pressure_pa(4.0, 1.2, elapsed_us=10**1000)


def test_nonfinite_modeled_pressure_is_rejected():
    with pytest.raises(ValueError, match="modeled Pitot pressure must be finite"):
        pitot_pressure_pa(1e300, 1.2)


def test_nonfinite_pressure_after_noise_is_rejected():
    with pytest.raises(ValueError, match="modeled Pitot pressure must be finite"):
        pitot_pressure_pa(0.0, 1.2, noise_std_pa=1.7e308, seed=0, sample_index=0)


def test_overflowing_drift_is_rejected_as_nonfinite_pressure():
    with pytest.raises(ValueError, match="modeled Pitot pressure must be finite"):
        pitot_pressure_pa(0.0, 1.2, offset_drift_pa_per_s=1e308, elapsed_us=10**20)
