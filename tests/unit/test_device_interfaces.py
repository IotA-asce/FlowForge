"""The device contracts accept independent structural implementations."""

from collections.abc import Mapping

from flowforge.devices.interfaces import (
    AirspeedSensor,
    AngleController,
    DeviceInfo,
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


class _Fan:
    duty = 0.0

    def set_duty(self, duty: float) -> None:
        self.duty = duty

    def stop(self) -> None:
        self.duty = 0.0

    def state(self) -> FanState:
        return FanState(self.duty, None, False, False)


class _Force:
    channel = "drag"

    def tare(self, duration_s: float) -> TareResult:
        return TareResult(100.0, 0.5, 0.0, int(duration_s), duration_s)

    def latest(self) -> ForceSample:
        return ForceSample(1000, 1, 101, None, 0)


class _Airspeed:
    def latest(self) -> DifferentialPressureSample | None:
        return None


class _Environment:
    def latest(self) -> EnvironmentSample:
        return EnvironmentSample(1000, 1, 22.0, 101_000.0, 0.4, 0)


class _Angle:
    deg = 0.0

    def set_angle(self, deg: float) -> None:
        self.deg = deg

    def angle(self) -> float:
        return self.deg


class _Instrument:
    fan: FanController = _Fan()
    forces: Mapping[str, ForceSensor] = {"drag": _Force()}
    airspeed: AirspeedSensor = _Airspeed()
    environment: EnvironmentSensor = _Environment()
    angle: AngleController | None = _Angle()

    def connect(self) -> DeviceInfo:
        raise NotImplementedError

    def close(self) -> None:
        pass

    def heartbeat(self) -> None:
        pass


def test_independent_objects_satisfy_device_protocols_structurally() -> None:
    instrument: Instrument = _Instrument()

    assert instrument.fan.state().duty == 0.0
    force = instrument.forces["drag"].latest()
    assert force is not None
    assert force.counts == 101
    tare = instrument.forces["drag"].tare(3.0)
    assert tare.zero_counts == 100.0
    assert tare.sample_count == 3
    environment = instrument.environment.latest()
    assert environment is not None
    assert environment.temperature_c == 22.0
    assert instrument.angle is not None
    instrument.angle.set_angle(5.0)
    assert instrument.angle.angle() == 5.0
