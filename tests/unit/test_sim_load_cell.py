import pytest

from flowforge.devices.sim.load_cell import _white_noise_counts, load_cell_counts


@pytest.mark.parametrize(
    ("force_n", "slope", "expected"),
    [(0.0, 8000.0, 1200), (0.125, 8000.0, 2200), (-0.125, 8000.0, 200), (0.125, -8000.0, 200)],
)
def test_affine_conversion_preserves_force_and_polarity(force_n, slope, expected):
    assert load_cell_counts(force_n, slope_counts_per_n=slope, zero_counts=1200.0) == expected


@pytest.mark.parametrize(
    ("zero_counts", "expected"),
    [(2.49, 2), (2.5, 2), (3.5, 4), (-2.5, -2), (-3.5, -4)],
)
def test_quantizes_to_nearest_integer_with_even_ties(zero_counts, expected):
    reading = load_cell_counts(0.0, slope_counts_per_n=1.0, zero_counts=zero_counts)
    assert reading == expected
    assert isinstance(reading, int)


@pytest.mark.parametrize(
    "override",
    [
        {"force_n": float("nan")},
        {"slope_counts_per_n": float("inf")},
        {"zero_counts": float("-inf")},
        {"slope_counts_per_n": 0.0},
    ],
)
def test_invalid_model_inputs_are_rejected(override):
    args = {"force_n": 0.125, "slope_counts_per_n": 8000.0, "zero_counts": 1200.0}
    with pytest.raises(ValueError, match="must be finite|slope must be nonzero"):
        load_cell_counts(**(args | override))


def test_nonfinite_modeled_counts_are_rejected():
    with pytest.raises(ValueError, match="modeled load-cell counts must be finite"):
        load_cell_counts(1e300, slope_counts_per_n=1e300, zero_counts=0)


def test_seeded_noise_has_a_stable_counter_based_sequence():
    samples = [
        load_cell_counts(
            0.0,
            slope_counts_per_n=1.0,
            zero_counts=300.0,
            noise_std_counts=6.0,
            seed=42,
            sample_index=index,
        )
        for index in range(8)
    ]

    assert samples == [305, 293, 295, 297, 290, 308, 294, 306]
    assert samples == [
        load_cell_counts(
            0.0,
            slope_counts_per_n=1.0,
            zero_counts=300.0,
            noise_std_counts=6.0,
            seed=42,
            sample_index=index,
        )
        for index in range(8)
    ]


def test_zero_noise_preserves_legacy_counts_and_ignores_seed():
    assert (
        load_cell_counts(
            0.125,
            slope_counts_per_n=8000.0,
            zero_counts=1200.0,
            seed=42,
            sample_index=9,
        )
        == 2200
    )


def test_noise_parameter_is_rms_standard_deviation():
    values = [_white_noise_counts(7, index, 3.0) for index in range(10_000)]
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)

    assert abs(mean) < 0.1
    assert variance**0.5 == pytest.approx(3.0, rel=0.04)


@pytest.mark.parametrize("noise_std_counts", [-1.0, float("nan"), float("inf")])
def test_invalid_noise_standard_deviation_is_rejected(noise_std_counts):
    with pytest.raises(ValueError, match="noise standard deviation must be finite"):
        load_cell_counts(
            0.0,
            slope_counts_per_n=1.0,
            zero_counts=0.0,
            noise_std_counts=noise_std_counts,
        )


def test_seed_and_sample_index_are_validated():
    with pytest.raises(TypeError, match="seed must be an integer"):
        load_cell_counts(0.0, slope_counts_per_n=1.0, zero_counts=0.0, seed=True)
    with pytest.raises(TypeError, match="sample index must be an integer"):
        load_cell_counts(0.0, slope_counts_per_n=1.0, zero_counts=0.0, sample_index=True)
    with pytest.raises(ValueError, match="sample index must be nonnegative"):
        load_cell_counts(0.0, slope_counts_per_n=1.0, zero_counts=0.0, sample_index=-1)
