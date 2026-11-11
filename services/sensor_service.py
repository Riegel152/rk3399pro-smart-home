from dataclasses import dataclass
import threading
import time
from typing import Optional


@dataclass
class SensorData:
    light: int
    temperature: Optional[float]
    humidity: float
    body_detected: bool


class SensorService:
    MIN_BODY_TEMPERATURE = 30.0
    MAX_BODY_TEMPERATURE = 45.0
    TEMP_ONLY_TRIGGER_DELTA = 1.2
    TEMP_ONLY_HOLD_SECONDS = 3.0
    BACKGROUND_ALPHA = 0.2

    def __init__(
        self,
        mock: bool = True,
        port: str = "/dev/ttyS0",
        baudrate: int = 9600,
        timeout: float = 0.2,
        serial_driver=None,
        temperature_port: str = "",
        temperature_baudrate: int = 9600,
        temperature_timeout: float = 0.2,
        temperature_protocol: str = "pending",
        temperature_frame_header: str = "",
        temperature_frame_length: int = 0,
        temperature_value_offset: int = 0,
        temperature_value_length: int = 2,
        temperature_value_scale: float = 0.1,
        temperature_value_signed: bool = False,
        temperature_value_endian: str = "big",
        temperature_checksum: str = "none",
    ) -> None:
        self.mock = mock
        self.qs = None
        self._background_temperature: Optional[float] = None
        self._temperature_target_until = 0.0
        self._cache_lock = threading.RLock()
        self._cached_data: Optional[SensorData] = None
        self._cached_at = 0.0

        if not self.mock:
            from serialServer import QuerySerial
            self.qs = QuerySerial(
                port=port,
                baudrate=baudrate,
                timeout=timeout,
                shared_serial=getattr(serial_driver, "serial_connection", None),
                shared_lock=getattr(serial_driver, "lock", None),
                temperature_port=temperature_port or port,
                temperature_baudrate=temperature_baudrate,
                temperature_timeout=temperature_timeout,
                temperature_protocol=temperature_protocol,
                temperature_frame_header=temperature_frame_header,
                temperature_frame_length=temperature_frame_length,
                temperature_value_offset=temperature_value_offset,
                temperature_value_length=temperature_value_length,
                temperature_value_scale=temperature_value_scale,
                temperature_value_signed=temperature_value_signed,
                temperature_value_endian=temperature_value_endian,
                temperature_checksum=temperature_checksum,
            )

    def read_cached(self, max_age: float = 1.0) -> SensorData:
        now = time.monotonic()
        with self._cache_lock:
            if self._cached_data is not None and now - self._cached_at <= max_age:
                return self._cached_data
            data = self.read_all()
            self._cached_data = data
            self._cached_at = time.monotonic()
            return data

    def get_cached(self) -> Optional[SensorData]:
        with self._cache_lock:
            return self._cached_data

    def read_all(self) -> SensorData:
        if self.mock:
            return SensorData(
                light=200,
                temperature=25.0,
                humidity=50.0,
                body_detected=False,
            )

        light = self.qs.get_beam_data()
        body = self.qs.get_body_di_data()
        humidity, temperature = self.qs.read_sensor_data()
        temperature_value = self._valid_body_temperature(temperature)
        body_detected = body == 0 or self._temperature_target_detected(temperature_value)

        return SensorData(
            light=int(light or 0),
            temperature=temperature_value if body_detected else None,
            humidity=float(humidity),
            body_detected=body_detected,
        )

    @classmethod
    def _valid_body_temperature(cls, value) -> Optional[float]:
        try:
            temperature = float(value)
        except (TypeError, ValueError):
            return None

        if cls.MIN_BODY_TEMPERATURE <= temperature <= cls.MAX_BODY_TEMPERATURE:
            return temperature
        return None

    def _temperature_target_detected(self, temperature: Optional[float]) -> bool:
        now = time.monotonic()
        if temperature is None:
            return now < self._temperature_target_until

        baseline = self._background_temperature
        if baseline is None:
            self._background_temperature = temperature
            return False

        if temperature - baseline >= self.TEMP_ONLY_TRIGGER_DELTA:
            self._temperature_target_until = now + self.TEMP_ONLY_HOLD_SECONDS
            return True

        if now >= self._temperature_target_until:
            self._background_temperature = (
                baseline * (1.0 - self.BACKGROUND_ALPHA)
                + temperature * self.BACKGROUND_ALPHA
            )
            return False

        return True
