from __future__ import annotations

import threading
from typing import Optional

try:
    import serial
except Exception:  # pragma: no cover
    serial = None

from common.logger import get_logger


logger = get_logger("serial_driver")


class SerialDriver:
    def __init__(self, port: str, baudrate: int, timeout: float = 0.2, enabled: bool = False) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.enabled = enabled
        self.lock = threading.RLock()
        self._ser: Optional["serial.Serial"] = None

    @property
    def serial_connection(self) -> Optional["serial.Serial"]:
        return self._ser

    def connect(self) -> None:
        if not self.enabled:
            logger.info("Serial driver is in mock mode; real hardware is not connected")
            return
        if serial is None:
            raise RuntimeError("pyserial is not installed; cannot enable real serial hardware")
        with self.lock:
            self._ser = serial.Serial(self.port, self.baudrate, timeout=self.timeout)
        logger.info("Serial connected: %s", self.port)

    def disconnect(self) -> None:
        with self.lock:
            if self._ser and self._ser.is_open:
                self._ser.close()
                logger.info("Serial closed: %s", self.port)

    def write_hex(self, command: str) -> None:
        if not self.enabled:
            logger.info("[MOCK] Serial write: %s", command)
            return
        if not self._ser:
            raise RuntimeError("Serial port is not connected")
        with self.lock:
            self._ser.write(bytes.fromhex(command))

    def read(self, size: int = 1) -> bytes:
        if not self.enabled:
            logger.info("[MOCK] Serial read: %s bytes", size)
            return b""
        if not self._ser:
            raise RuntimeError("Serial port is not connected")
        with self.lock:
            return self._ser.read(size)
