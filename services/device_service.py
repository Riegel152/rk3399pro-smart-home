from __future__ import annotations

import time as time_module
from datetime import datetime, time

from data.repository import Repository
from drivers.serial_driver import SerialDriver
from common.logger import get_logger


logger = get_logger("device_service")
AUTO_LIGHT_START_TIME = time(19, 0)
LIGHT_COMMAND_INTERVAL_SECONDS = 0.25


class DeviceService:
    def __init__(self, repository: Repository, serial_driver: SerialDriver) -> None:
        self.repository = repository
        self.serial_driver = serial_driver

    def _set_state(self, field: str, value: int) -> None:
        self.repository.execute(
            f"UPDATE device_state SET {field} = ? WHERE id = 1",
            (value,),
        )
        logger.info("设备状态更新: %s=%s", field, value)

    def get_state(self) -> dict:
        row = self.repository.fetch_one("SELECT * FROM device_state WHERE id = 1")
        return dict(row) if row else {}

    def turn_on_yellow(self) -> None:
        self.serial_driver.write_hex("FE 05 00 01 FF 00 C9 F5")
        self._set_state("yellow", 1)

    def turn_off_yellow(self) -> None:
        self.serial_driver.write_hex("FE 05 00 01 00 00 88 05")
        self._set_state("yellow", 0)

    def turn_on_red(self) -> None:
        self.serial_driver.write_hex("FE 05 00 02 FF 00 39 F5")
        self._set_state("red", 1)

    def turn_off_red(self) -> None:
        self.serial_driver.write_hex("FE 05 00 02 00 00 78 05")
        self._set_state("red", 0)

    def turn_on_green(self) -> None:
        self.serial_driver.write_hex("FE 05 00 00 FF 00 98 35")
        self._set_state("green", 1)

    def turn_off_green(self) -> None:
        self.serial_driver.write_hex("FE 05 00 00 00 00 D9 C5")
        self._set_state("green", 0)

    def turn_on_all_lights(self) -> None:
        self.turn_on_red()
        self._wait_between_light_commands()
        self.turn_on_yellow()
        self._wait_between_light_commands()
        self.turn_on_green()

    def turn_off_all_lights(self) -> None:
        self.turn_off_red()
        self._wait_between_light_commands()
        self.turn_off_yellow()
        self._wait_between_light_commands()
        self.turn_off_green()

    @staticmethod
    def _wait_between_light_commands() -> None:
        time_module.sleep(LIGHT_COMMAND_INTERVAL_SECONDS)

    def open_door(self) -> None:
        self.serial_driver.write_hex("01 05 00 13 FF 00 7D FF")
        self._set_state("door", 1)
        if datetime.now().time() < AUTO_LIGHT_START_TIME:
            logger.info("Skip auto living room light before 19:00")
            return

        try:
            self.turn_on_red()
        except Exception:
            logger.exception("开门成功后自动打开客厅灯失败")

    def close_door(self) -> None:
        self.serial_driver.write_hex("01 05 00 13 00 00 3C 0F")
        self._set_state("door", 0)

    def fan_on(self) -> None:
        self.serial_driver.write_hex("FE 05 00 03 FF 00 68 35")
        self._set_state("fan", 1)

    def fan_off(self) -> None:
        self.serial_driver.write_hex("FE 05 00 03 00 00 29 C5")
        self._set_state("fan", 0)

    def buzzer_on(self) -> None:
        self.serial_driver.write_hex("01 05 00 14 FF 00 CC 3E")
        self._set_state("buzzer", 1)

    def buzzer_off(self) -> None:
        self.serial_driver.write_hex("01 05 00 14 00 00 8D CE")
        self._set_state("buzzer", 0)
