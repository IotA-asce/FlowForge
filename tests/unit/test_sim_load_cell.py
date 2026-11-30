import pytest

from flowforge.devices.sim.load_cell import load_cell_counts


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
