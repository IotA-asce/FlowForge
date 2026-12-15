"""Structural device contracts shared by simulated and physical backends.

The records describe host-visible data; they do not implement transport, buffering,
validation, or physical safety. A backend must satisfy these protocols structurally.
"""

from collections.abc import Mapping
from typing import NamedTuple, Protocol


class FanState(NamedTuple):
    """Observable fan state returned by a backend."""

    duty: float
    tach_hz: float | None
    armed: bool
    faulted: bool


class TareResult(NamedTuple):
    """Summary of a host-requested force zeroing window."""

    zero_counts: float
    standard_deviation_counts: float
    drift_counts_per_s: float
    sample_count: int
    duration_s: float


class ForceSample(NamedTuple):
    """Latest force sample; si_n is advisory, while counts remain authoritative."""

    time_us: int
    sequence: int
    counts: int
    si_n: float | None
    status: int


class DifferentialPressureSample(NamedTuple):
    """Latest Pitot differential-pressure sample in pascals."""

    time_us: int
    sequence: int
    pressure_pa: float
    status: int


class EnvironmentSample(NamedTuple):
    """Latest environment sample; relative_humidity is a fraction from 0 through 1."""

    time_us: int
    sequence: int
    temperature_c: float
    pressure_pa: float
    relative_humidity: float
    status: int


class ChannelInfo(NamedTuple):
    """One channel advertised by the device during connection."""

    name: str
    kind: str
    unit: str
    hardware: str
    rate_hz: float
    si_unit: str
    si_valid: bool


class DeviceLimits(NamedTuple):
    """Firmware-enforced limits advertised in the protocol hello message."""

    max_duty: float
    ramp_per_s: float
    heartbeat_timeout_ms: int


class DeviceInfo(NamedTuple):
    """Identity and capabilities captured from a connected instrument."""

    device_id: str
    firmware_version: str
    firmware_git: str | None
    protocol_version: int
    board: str
    boot_count: int
    reset_reason: str
    limits: DeviceLimits
    channels: tuple[ChannelInfo, ...]


class FanController(Protocol):
    """Fan actuation surface; stop is unconditional and safe to repeat."""

    def set_duty(self, duty: float) -> None: ...

    def stop(self) -> None: ...

    def state(self) -> FanState: ...


class ForceSensor(Protocol):
    """Buffered force channel that preserves raw counts for later recalculation."""

    channel: str

    def tare(self, duration_s: float) -> TareResult: ...

    def latest(self) -> ForceSample | None: ...


class AirspeedSensor(Protocol):
    """Buffered Pitot pressure channel; velocity is derived above the device layer."""

    def latest(self) -> DifferentialPressureSample | None: ...


class EnvironmentSensor(Protocol):
    """Buffered ambient temperature, pressure and humidity channel."""

    def latest(self) -> EnvironmentSample | None: ...


class AngleController(Protocol):
    """Optional V0-declared angle control, implemented in a later milestone."""

    def set_angle(self, deg: float) -> None: ...

    def angle(self) -> float: ...


class Instrument(Protocol):
    """Composite backend held by the experiment engine."""

    fan: FanController
    forces: Mapping[str, ForceSensor]
    airspeed: AirspeedSensor
    environment: EnvironmentSensor
    angle: AngleController | None

    def connect(self) -> DeviceInfo: ...

    def close(self) -> None: ...

    def heartbeat(self) -> None: ...
