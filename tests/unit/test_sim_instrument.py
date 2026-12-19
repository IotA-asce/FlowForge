import math

import pytest

from flowforge.devices.interfaces import Instrument
from flowforge.devices.sim.instrument import (
    STATUS_SATURATED,
    STATUS_STALE,
    SimInstrument,
    SimInstrumentConfig,
)
from flowforge.devices.sim.load_cell import load_cell_counts
from flowforge.devices.sim.pitot import pitot_pressure_pa


def make_config(**overrides):
    values = {
        "fan_slope_m_s": 30.0,
        "fan_stall_duty": 0.1,
        "air_density_kg_m3": 1.2,
        "reference_area_m2": 0.05,
        "ground_truth_cd": 0.47,
        "fixture_drag_n": 0.2,
        "load_cell_slope_counts_per_n": 8_000.0,
        "load_cell_zero_counts": 1_200.0,
        "temperature_c": 20.0,
        "ambient_pressure_pa": 101_325.0,
        "relative_humidity": 0.5,
        "seed": 42,
        "pitot_noise_std_pa": 0.25,
        "load_cell_noise_std_counts": 1.0,
    }
    return SimInstrumentConfig(**(values | overrides))


def connected(config=None):
    instrument = SimInstrument(config or make_config())
    descriptor = instrument.connect()
    return instrument, descriptor


def test_sim_instrument_implements_protocol_and_initializes_samples():
    instrument, descriptor = connected()
    backend: Instrument = instrument

    assert descriptor.device_id == "flowforge-sim"
    assert backend.fan.state().armed
    assert backend.forces["drag"].latest().sequence == 1
    assert backend.airspeed.latest().sequence == 1
    assert backend.environment.latest().sequence == 1
    assert backend.forces["drag"].latest().si_n is None


def test_virtual_time_drives_fan_pitot_and_drag_samples():
    instrument, _ = connected()
    instrument.fan.set_duty(0.7)

    assert instrument.advance(1_000_000) == 1_000_000
    assert instrument.speed_m_s == pytest.approx(30.0 * (0.7 - 0.1) * (1 - math.exp(-1 / 1.5)))
    pressure = instrument.airspeed.latest()
    force = instrument.forces["drag"].latest()
    assert pressure is not None and force is not None
    assert pressure.time_us == 1_000_000
    assert pressure.sequence == 51
    assert force.time_us == 1_000_000
    assert force.sequence == 81
    assert pressure.pressure_pa == pytest.approx(
        pitot_pressure_pa(
            instrument.speed_m_s,
            1.2,
            noise_std_pa=0.25,
            seed=42,
            sample_index=50,
            elapsed_us=1_000_000,
        )
    )
    expected_force_n = 0.5 * 1.2 * instrument.speed_m_s**2 * 0.05 * 0.47 + 0.2
    assert force.counts == load_cell_counts(
        expected_force_n,
        slope_counts_per_n=8_000.0,
        zero_counts=1_200.0,
        noise_std_counts=1.0,
        seed=42,
        sample_index=80,
    )
    assert instrument.environment.latest().time_us == 1_000_000


def test_same_seed_and_schedule_replay_identical_samples():
    first, _ = connected(make_config(seed=2026))
    second, _ = connected(make_config(seed=2026))
    for duty, elapsed_us in ((0.4, 200_000), (0.8, 800_000), (0.0, 100_000)):
        first.fan.set_duty(duty)
        second.fan.set_duty(duty)
        first.advance(elapsed_us)
        second.advance(elapsed_us)
        assert first.forces["drag"].latest() == second.forces["drag"].latest()
        assert first.airspeed.latest() == second.airspeed.latest()
        assert first.environment.latest() == second.environment.latest()


@pytest.mark.parametrize(("drift", "expected"), [(2.0, 102), (-1.0, 99)])
def test_load_cell_zero_drift_uses_elapsed_virtual_time_from_instrument_start(drift, expected):
    config = make_config(
        fixture_drag_n=0.0,
        ground_truth_cd=0.0,
        load_cell_slope_counts_per_n=1.0,
        load_cell_zero_counts=100.0,
        load_cell_zero_drift_counts_per_s=drift,
        load_cell_noise_std_counts=0.0,
    )
    instrument = SimInstrument(config, start_us=10_000_000)
    instrument.connect()

    initial = instrument.forces["drag"].latest()
    assert initial is not None
    assert initial.time_us == 10_000_000
    assert initial.counts == 100

    instrument.advance(1_000_000)
    final = instrument.forces["drag"].latest()
    assert final is not None
    assert final.time_us == 11_000_000
    assert final.sequence == 81
    assert final.counts == expected
    assert final.status == 0


def test_load_cell_zero_drift_replays_from_virtual_schedule():
    config = make_config(load_cell_zero_drift_counts_per_s=0.75)
    first = SimInstrument(config, start_us=2_000_000)
    second = SimInstrument(config, start_us=2_000_000)
    first.connect()
    second.connect()

    first.advance(987_500)
    second.advance(987_500)

    assert first.forces["drag"].latest() == second.forces["drag"].latest()


def test_dropout_repeats_last_sample_as_stale_and_exposes_sequence_gap():
    instrument, _ = connected(make_config(dropout_samples=frozenset({("dp", 1)})))
    initial = instrument.airspeed.latest()
    assert initial is not None and initial.sequence == 1

    instrument.advance(20_000)
    stale = instrument.airspeed.latest()
    assert stale == initial._replace(status=STATUS_STALE)

    instrument.advance(20_000)
    recovered = instrument.airspeed.latest()
    assert recovered is not None
    assert recovered.sequence == 3
    assert recovered.time_us == 40_000
    assert recovered.status == 0


def test_first_sample_dropout_is_visible_as_a_sequence_gap():
    instrument, _ = connected(make_config(dropout_samples=frozenset({("force.drag", 0)})))
    assert instrument.forces["drag"].latest() is None

    instrument.advance(12_500)
    sample = instrument.forces["drag"].latest()
    assert sample is not None
    assert sample.sequence == 2


def test_selected_load_cell_samples_report_positive_adc_rail_as_saturated():
    instrument, _ = connected(make_config(load_cell_saturation_samples=frozenset({1})))
    initial = instrument.forces["drag"].latest()
    assert initial is not None
    assert initial.status == 0
    assert initial.counts != (1 << 23) - 1

    instrument.advance(12_500)
    saturated = instrument.forces["drag"].latest()
    assert saturated is not None
    assert saturated.time_us == 12_500
    assert saturated.sequence == 2
    assert saturated.counts == (1 << 23) - 1
    assert saturated.status == STATUS_SATURATED

    pressure = instrument.airspeed.latest()
    environment = instrument.environment.latest()
    assert pressure is not None and pressure.status == 0
    assert environment is not None and environment.status == 0

    instrument.advance(12_500)
    recovered = instrument.forces["drag"].latest()
    assert recovered is not None
    assert recovered.sequence == 3
    assert recovered.status == 0


def test_saturated_sample_indexes_replay_for_the_same_seed_and_schedule():
    config = make_config(load_cell_saturation_samples=frozenset({2, 5}))
    first, _ = connected(config)
    second, _ = connected(config)

    first.advance(62_500)
    second.advance(62_500)

    assert first.forces["drag"].latest() == second.forces["drag"].latest()
    assert first.forces["drag"].latest().status == STATUS_SATURATED


def test_tare_uses_a_virtual_force_window_and_advances_device_time():
    instrument, _ = connected()
    result = instrument.forces["drag"].tare(0.05)

    assert result.sample_count == 4
    assert result.duration_s == pytest.approx(0.05)
    assert result.zero_counts > 0
    assert instrument.clock.time_us == 50_000


def test_tare_rejects_window_without_a_scheduled_force_sample():
    instrument, _ = connected()

    with pytest.raises(ValueError, match="scheduled force sample"):
        instrument.forces["drag"].tare(0.001)

    assert instrument.clock.time_us == 0


@pytest.mark.parametrize(
    ("override", "error"),
    [
        ({"fan_stall_duty": 1.1}, ValueError),
        ({"air_density_kg_m3": 0.0}, ValueError),
        ({"ground_truth_cd": -0.1}, ValueError),
        ({"load_cell_zero_drift_counts_per_s": float("nan")}, ValueError),
        ({"load_cell_zero_drift_counts_per_s": float("inf")}, ValueError),
        ({"load_cell_slope_counts_per_n": 0.0}, ValueError),
        ({"seed": True}, TypeError),
        ({"dropout_samples": frozenset({("unknown", 0)})}, ValueError),
        ({"dropout_samples": frozenset({("dp", -1)})}, ValueError),
        ({"load_cell_saturation_samples": frozenset({-1})}, ValueError),
        ({"load_cell_saturation_samples": frozenset({True})}, TypeError),
        ({"load_cell_saturation_samples": frozenset({1.5})}, TypeError),
        (
            {
                "load_cell_saturation_samples": frozenset({1}),
                "dropout_samples": frozenset({("force.drag", 1)}),
            },
            ValueError,
        ),
    ],
)
def test_invalid_configuration_is_rejected(override, error):
    with pytest.raises(error):
        make_config(**override)


def test_invalid_advance_and_fan_duty_are_rejected_without_mutation():
    instrument, _ = connected()
    for value, error in ((-1, ValueError), (1.5, TypeError), (True, TypeError)):
        with pytest.raises(error):
            instrument.advance(value)
    for value in (-0.1, 1.1, float("nan"), True):
        with pytest.raises(ValueError):
            instrument.fan.set_duty(value)
    assert instrument.clock.time_us == 0
    assert instrument.fan.state().duty == 0


def test_close_stops_fan_and_prevents_further_time_advancement():
    instrument, _ = connected()
    instrument.fan.set_duty(0.6)
    instrument.close()

    assert instrument.fan.state().duty == 0
    with pytest.raises(RuntimeError, match="not connected"):
        instrument.advance(1)
