"""In-process instrument assembled from the deterministic simulator models."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from statistics import fmean, stdev
from types import MappingProxyType
from typing import Final

from flowforge.devices.interfaces import (
    AirspeedSensor,
    AngleController,
    ChannelInfo,
    DeviceInfo,
    DeviceLimits,
    DifferentialPressureSample,
    EnvironmentSample,
    EnvironmentSensor,
    FanController,
    FanState,
    ForceSample,
    ForceSensor,
    Instrument,
    TareResult,
)

from .clock import VirtualClock
from .fan import fan_speed_after
from .load_cell import load_cell_counts
from .pitot import pitot_pressure_pa

STATUS_SATURATED: Final = 1 << 0
STATUS_STALE: Final = 1 << 1
_LOAD_CELL_ADC_POSITIVE_RAIL: Final = (1 << 23) - 1
_FORCE_PERIOD_US: Final = 12_500  # 80 Hz
_PITOT_PERIOD_US: Final = 20_000  # 50 Hz
_ENVIRONMENT_PERIOD_US: Final = 1_000_000  # 1 Hz
_CHANNELS: Final = frozenset({"force.drag", "dp", "env"})


@dataclass(frozen=True, slots=True)
class SimInstrumentConfig:
    """Explicit synthetic plant, sensor, and ambient assumptions.

    The force model is a constant ground-truth Cd plus a constant fixture
    force. Environmental values remain fixed in this first composition. The
    models are synthetic and do not claim calibrated physical accuracy.
    """

    fan_slope_m_s: float
    fan_stall_duty: float
    air_density_kg_m3: float
    reference_area_m2: float
    ground_truth_cd: float
    fixture_drag_n: float
    load_cell_slope_counts_per_n: float
    load_cell_zero_counts: float
    temperature_c: float
    ambient_pressure_pa: float
    relative_humidity: float
    seed: int = 0
    fan_time_constant_s: float = 1.5
    pitot_calibration_factor: float = 1.0
    pitot_offset_pa: float = 0.0
    pitot_offset_drift_pa_per_s: float = 0.0
    pitot_noise_std_pa: float = 0.0
    load_cell_noise_std_counts: float = 0.0
    load_cell_zero_drift_counts_per_s: float = 0.0
    load_cell_saturation_samples: frozenset[int] = frozenset()
    dropout_samples: frozenset[tuple[str, int]] = frozenset()

    def __post_init__(self) -> None:
        finite_values = (
            self.fan_slope_m_s,
            self.fan_stall_duty,
            self.air_density_kg_m3,
            self.reference_area_m2,
            self.ground_truth_cd,
            self.fixture_drag_n,
            self.load_cell_slope_counts_per_n,
            self.load_cell_zero_counts,
            self.temperature_c,
            self.ambient_pressure_pa,
            self.relative_humidity,
            self.fan_time_constant_s,
            self.pitot_calibration_factor,
            self.pitot_offset_pa,
            self.pitot_offset_drift_pa_per_s,
            self.pitot_noise_std_pa,
            self.load_cell_noise_std_counts,
            self.load_cell_zero_drift_counts_per_s,
        )
        if not all(math.isfinite(value) for value in finite_values):
            raise ValueError("simulator configuration values must be finite")
        if self.fan_slope_m_s <= 0 or self.fan_time_constant_s <= 0:
            raise ValueError("fan slope and time constant must be positive")
        if not 0 <= self.fan_stall_duty <= 1:
            raise ValueError("fan stall duty must be between zero and one")
        if self.air_density_kg_m3 <= 0 or self.reference_area_m2 <= 0:
            raise ValueError("air density and reference area must be positive")
        if self.ground_truth_cd < 0:
            raise ValueError("ground-truth Cd must be nonnegative")
        if self.load_cell_slope_counts_per_n == 0:
            raise ValueError("load-cell slope must be nonzero")
        if self.pitot_calibration_factor <= 0 or self.ambient_pressure_pa <= 0:
            raise ValueError("Pitot factor and ambient pressure must be positive")
        if self.temperature_c <= -273.15:
            raise ValueError("temperature must be above absolute zero")
        if not 0 <= self.relative_humidity <= 1:
            raise ValueError("relative humidity must be between zero and one")
        if self.pitot_noise_std_pa < 0 or self.load_cell_noise_std_counts < 0:
            raise ValueError("sensor noise standard deviations must be nonnegative")
        if type(self.seed) is not int:
            raise TypeError("seed must be an integer")
        if not isinstance(self.dropout_samples, frozenset):
            raise TypeError("dropout_samples must be a frozenset of channel/index pairs")
        if not isinstance(self.load_cell_saturation_samples, frozenset):
            raise TypeError("load_cell_saturation_samples must be a frozenset of sample indexes")
        for sample_index in self.load_cell_saturation_samples:
            if type(sample_index) is not int:
                raise TypeError("load-cell saturation sample indexes must be integers")
            if sample_index < 0:
                raise ValueError("load-cell saturation sample indexes must be nonnegative")
        for channel, sample_index in self.dropout_samples:
            if channel not in _CHANNELS:
                raise ValueError(f"unsupported dropout channel: {channel}")
            if type(sample_index) is not int:
                raise TypeError("dropout sample indices must be integers")
            if sample_index < 0:
                raise ValueError("dropout sample indices must be nonnegative")
        dropped_force_samples = {
            sample_index
            for channel, sample_index in self.dropout_samples
            if channel == "force.drag"
        }
        if self.load_cell_saturation_samples & dropped_force_samples:
            raise ValueError("a load-cell sample cannot be both dropped and saturated")


class _SimFan:
    def __init__(self, instrument: SimInstrument) -> None:
        self._instrument = instrument
        self._duty = 0.0

    def set_duty(self, duty: float) -> None:
        self._instrument._require_connected()
        if isinstance(duty, bool) or not math.isfinite(duty) or not 0 <= duty <= 1:
            raise ValueError("fan duty must be finite and between zero and one")
        self._duty = duty

    def stop(self) -> None:
        self._duty = 0.0

    def state(self) -> FanState:
        return FanState(self._duty, None, self._instrument._connected, False)


class _SimForceSensor:
    channel = "drag"

    def __init__(self, instrument: SimInstrument) -> None:
        self._instrument = instrument

    def tare(self, duration_s: float) -> TareResult:
        if isinstance(duration_s, bool) or not math.isfinite(duration_s) or duration_s <= 0:
            raise ValueError("tare duration must be finite and positive")
        duration_us = duration_s * 1_000_000
        if not math.isfinite(duration_us):
            raise ValueError("tare duration is too large")
        total_us = round(duration_us)
        if total_us <= 0:
            raise ValueError("tare duration must cover at least one microsecond")
        target_us = self._instrument.clock.time_us + total_us
        if self._instrument._next_force_us > target_us:
            raise ValueError("tare duration must include at least one scheduled force sample")
        readings: list[int] = []
        while self._instrument._next_force_us <= target_us:
            next_sample_us = self._instrument._next_force_us
            self._instrument.advance(next_sample_us - self._instrument.clock.time_us)
            sample = self.latest()
            if sample is not None and not sample.status & STATUS_STALE:
                readings.append(sample.counts)
        if self._instrument.clock.time_us < target_us:
            self._instrument.advance(target_us - self._instrument.clock.time_us)
        if not readings:
            raise RuntimeError("tare window contained no valid force samples")
        return TareResult(
            fmean(readings),
            stdev(readings) if len(readings) > 1 else 0.0,
            0.0,
            len(readings),
            total_us / 1_000_000,
        )

    def latest(self) -> ForceSample | None:
        return self._instrument._force_sample


class _SimAirspeedSensor:
    def __init__(self, instrument: SimInstrument) -> None:
        self._instrument = instrument

    def latest(self) -> DifferentialPressureSample | None:
        return self._instrument._pressure_sample


class _SimEnvironmentSensor:
    def __init__(self, instrument: SimInstrument) -> None:
        self._instrument = instrument

    def latest(self) -> EnvironmentSample | None:
        return self._instrument._environment_sample


class SimInstrument:
    """Deterministic in-process `Instrument` using an explicit virtual clock.

    Call :meth:`advance` to run the plant. Sensor sample periods match the
    V0 device protocol (80 Hz force, 50 Hz differential pressure, 1 Hz ambient
    environment). This class retains only each channel's latest sample; M2
    acquisition buffering remains a separate milestone. Device identity and
    limit metadata are simulated fixtures; this backend does not implement
    firmware arming, duty ramp limits, heartbeat watchdogs, or hardware safety.
    """

    fan: FanController
    forces: Mapping[str, ForceSensor]
    airspeed: AirspeedSensor
    environment: EnvironmentSensor
    angle: AngleController | None = None

    def __init__(self, config: SimInstrumentConfig, *, start_us: int = 0) -> None:
        self.config = config
        self.clock = VirtualClock(start_us=start_us)
        self._start_us = start_us
        self._speed_m_s = 0.0
        self._connected = False
        self._sample_indices = {channel: 0 for channel in _CHANNELS}
        self._next_force_us = start_us
        self._next_pressure_us = start_us
        self._next_environment_us = start_us
        self._force_sample: ForceSample | None = None
        self._pressure_sample: DifferentialPressureSample | None = None
        self._environment_sample: EnvironmentSample | None = None

        self._fan = _SimFan(self)
        self.fan = self._fan
        self.forces = MappingProxyType({"drag": _SimForceSensor(self)})
        self.airspeed = _SimAirspeedSensor(self)
        self.environment = _SimEnvironmentSensor(self)

    @property
    def speed_m_s(self) -> float:
        """Current simulated airspeed in metres per second."""
        return self._speed_m_s

    def connect(self) -> DeviceInfo:
        self._connected = True
        if self._force_sample is None and self._pressure_sample is None:
            self._sample_due_channels(self.clock.time_us)
            self._next_force_us = self.clock.time_us + _FORCE_PERIOD_US
            self._next_pressure_us = self.clock.time_us + _PITOT_PERIOD_US
            self._next_environment_us = self.clock.time_us + _ENVIRONMENT_PERIOD_US
        return DeviceInfo(
            "flowforge-sim",
            "simulated",
            None,
            1,
            "in-process",
            1,
            "virtual-clock",
            DeviceLimits(1.0, 1.0, 1_000),
            (
                ChannelInfo(
                    "force.drag", "force", "counts", "simulated-load-cell", 80.0, "N", False
                ),
                ChannelInfo("dp", "pressure", "Pa", "simulated-pitot", 50.0, "Pa", True),
                ChannelInfo("env", "environment", "SI", "fixed-config", 1.0, "SI", True),
            ),
        )

    def close(self) -> None:
        self._fan.stop()
        self._connected = False

    def heartbeat(self) -> None:
        """Accept a heartbeat; virtual time has no wall-clock watchdog."""
        self._require_connected()

    def advance(self, elapsed_us: int) -> int:
        """Advance the plant and publish due channel samples."""
        self._require_connected()
        if type(elapsed_us) is not int:
            raise TypeError("elapsed_us must be an integer number of microseconds")
        if elapsed_us < 0:
            raise ValueError("elapsed_us must be nonnegative")
        target_us = self.clock.time_us + elapsed_us
        while True:
            due_us = min(self._next_force_us, self._next_pressure_us, self._next_environment_us)
            if due_us > target_us:
                break
            self._advance_plant_to(due_us)
            self._sample_due_channels(due_us)
            if self._next_force_us == due_us:
                self._next_force_us += _FORCE_PERIOD_US
            if self._next_pressure_us == due_us:
                self._next_pressure_us += _PITOT_PERIOD_US
            if self._next_environment_us == due_us:
                self._next_environment_us += _ENVIRONMENT_PERIOD_US
        self._advance_plant_to(target_us)
        return self.clock.time_us

    def _advance_plant_to(self, target_us: int) -> None:
        elapsed_us = target_us - self.clock.time_us
        if elapsed_us < 0:
            raise RuntimeError("simulator sample schedule moved backwards")
        if elapsed_us:
            self._speed_m_s = fan_speed_after(
                self._speed_m_s,
                self._fan._duty,
                elapsed_us / 1_000_000,
                slope_m_s=self.config.fan_slope_m_s,
                stall_duty=self.config.fan_stall_duty,
                time_constant_s=self.config.fan_time_constant_s,
            )
            self.clock.advance(elapsed_us)

    def _sample_due_channels(self, time_us: int) -> None:
        if time_us == self._next_force_us:
            self._publish_force(time_us)
        if time_us == self._next_pressure_us:
            self._publish_pressure(time_us)
        if time_us == self._next_environment_us:
            self._publish_environment(time_us)

    def _publish_force(self, time_us: int) -> None:
        sample_index = self._sample_indices["force.drag"]
        sequence = sample_index + 1
        if ("force.drag", sample_index) in self.config.dropout_samples:
            if self._force_sample is not None:
                self._force_sample = self._force_sample._replace(
                    status=self._force_sample.status | STATUS_STALE
                )
        elif sample_index in self.config.load_cell_saturation_samples:
            self._force_sample = ForceSample(
                time_us,
                sequence,
                _LOAD_CELL_ADC_POSITIVE_RAIL,
                None,
                STATUS_SATURATED,
            )
        else:
            force_n = self._drag_force_n()
            elapsed_s = (time_us - self._start_us) / 1_000_000
            zero_counts = (
                self.config.load_cell_zero_counts
                + self.config.load_cell_zero_drift_counts_per_s * elapsed_s
            )
            counts = load_cell_counts(
                force_n,
                slope_counts_per_n=self.config.load_cell_slope_counts_per_n,
                zero_counts=zero_counts,
                noise_std_counts=self.config.load_cell_noise_std_counts,
                seed=self.config.seed,
                sample_index=sample_index,
            )
            self._force_sample = ForceSample(time_us, sequence, counts, None, 0)
        self._sample_indices["force.drag"] += 1

    def _publish_pressure(self, time_us: int) -> None:
        sample_index = self._sample_indices["dp"]
        sequence = sample_index + 1
        if ("dp", sample_index) in self.config.dropout_samples:
            if self._pressure_sample is not None:
                self._pressure_sample = self._pressure_sample._replace(
                    status=self._pressure_sample.status | STATUS_STALE
                )
        else:
            pressure_pa = pitot_pressure_pa(
                self._speed_m_s,
                self.config.air_density_kg_m3,
                calibration_factor=self.config.pitot_calibration_factor,
                offset_pa=self.config.pitot_offset_pa,
                offset_drift_pa_per_s=self.config.pitot_offset_drift_pa_per_s,
                elapsed_us=time_us - self._start_us,
                noise_std_pa=self.config.pitot_noise_std_pa,
                seed=self.config.seed,
                sample_index=sample_index,
            )
            self._pressure_sample = DifferentialPressureSample(time_us, sequence, pressure_pa, 0)
        self._sample_indices["dp"] += 1

    def _publish_environment(self, time_us: int) -> None:
        sample_index = self._sample_indices["env"]
        sequence = sample_index + 1
        if ("env", sample_index) in self.config.dropout_samples:
            if self._environment_sample is not None:
                self._environment_sample = self._environment_sample._replace(
                    status=self._environment_sample.status | STATUS_STALE
                )
        else:
            self._environment_sample = EnvironmentSample(
                time_us,
                sequence,
                self.config.temperature_c,
                self.config.ambient_pressure_pa,
                self.config.relative_humidity,
                0,
            )
        self._sample_indices["env"] += 1

    def _drag_force_n(self) -> float:
        return (
            0.5
            * self.config.air_density_kg_m3
            * self._speed_m_s**2
            * self.config.reference_area_m2
            * self.config.ground_truth_cd
            + self.config.fixture_drag_n
        )

    def _require_connected(self) -> None:
        if not self._connected:
            raise RuntimeError("simulated instrument is not connected")


def _instrument_is_structural(value: SimInstrument) -> Instrument:
    """Keep the implementation's public contract checked by static typing."""
    return value
