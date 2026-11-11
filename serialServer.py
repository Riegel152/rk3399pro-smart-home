# -*- coding: utf-8 -*-
import sqlite3
import time
import re
import threading
from typing import Optional

import serial
from PyQt5 import QtCore
from PyQt5.QtCore import QThread
from gpio4 import SysfsGPIO
from serverLog import LogHandler

logger = LogHandler('serialServer')

# AHT10相关指令
AHT10_ADDRESS = 0x38 # AHT10 i2c地址
AHT_TEMPERATURE_CONST = 200 #温度常量
AHT_TEMPERATURE_OFFSET = 50 #温度偏移
CMD_INITIALIZE = [0xE1, 0x08, 0x00] #初始化命令
CMD_RESET = 0xBA #复位命令
CMD_MEASURE = [0xAC, 0x33, 0x00] #测量命令

class Voice:
    def __init__(self, port, baudrate) -> None:
        self.connect(port, baudrate)

    def connect(self, port, baudrate):
        self.port = port
        self.ser = serial.Serial(port, baudrate)

    def checksum(self, data):
        bcc = 0
        for byte in data:
            bcc ^= byte
        return bcc

    def speak(self, str):
        data = bytes(str, 'gbk')
        size = len(data) + 3
        buf = bytes([0xFD, size // 256, size % 256, 0x01, 0x01]) + bytes(str, 'gbk')
        content = buf + bytes([self.checksum(buf)])
        self.ser.write(content)
        time.sleep(0.7)


class QuerySerial(object):
    """
    获取相应传感器的值
    """

    def __init__(
        self,
        port,
        baudrate=9600,
        timeout=0.2,
        shared_serial=None,
        shared_lock=None,
        temperature_port=None,
        temperature_baudrate=9600,
        temperature_timeout=0.2,
        temperature_protocol="pending",
        temperature_frame_header="",
        temperature_frame_length=0,
        temperature_value_offset=0,
        temperature_value_length=2,
        temperature_value_scale=0.1,
        temperature_value_signed=False,
        temperature_value_endian="big",
        temperature_checksum="none",
    ):
        self.port = port
        self.serial_lock = shared_lock or threading.RLock()
        self._owns_serial = shared_serial is None
        self.ser = shared_serial or serial.Serial(self.port, baudrate, timeout=timeout)
        with self.serial_lock:
            self.ser.flushInput()
            self.ser.flushOutput()

        temp_port = temperature_port or port
        if temp_port == port:
            temp_ser = self.ser
            temp_lock = self.serial_lock
            temp_owns_serial = False
        else:
            temp_ser = serial.Serial(temp_port, temperature_baudrate, timeout=temperature_timeout)
            temp_lock = threading.RLock()
            temp_owns_serial = True

        self.temperature_sensor = UartTemperatureSensor(
            temp_ser,
            port=temp_port,
            lock=temp_lock,
            owns_serial=temp_owns_serial,
            protocol=temperature_protocol,
            frame_header=temperature_frame_header,
            frame_length=temperature_frame_length,
            value_offset=temperature_value_offset,
            value_length=temperature_value_length,
            value_scale=temperature_value_scale,
            value_signed=temperature_value_signed,
            value_endian=temperature_value_endian,
            checksum=temperature_checksum,
        )

    def exec_cmd(self, command):
        """
        执行led控制
        :param command: 16进制值
        :return:
        """
        try:
            cmd = bytes.fromhex(command)
            with self.serial_lock:
                self.ser.flushInput()
                self.ser.flushOutput()
                self.ser.write(cmd)
#             data = self.ser.read(8)
        except Exception as e:
            logger.error('4150_data error: ' + str(e))
            
    def turn_on_fan(self):
        """
        开启风扇,四路
        :return:
        """
        # print('打开风扇')
        command = 'FE 05 00 03 FF 00 68 35'
        self.exec_cmd(command)

    def turn_off_fan(self):
        """
        关闭风扇
        :return:
        """
        # print('关闭风扇')
        command = 'FE 05 00 03 00 00 29 C5'
        self.exec_cmd(command)

    def turn_on_red(self):
        """
        开启红灯
        :return:
        """
        command='FE 05 00 02 FF 00 39 F5'
        self.exec_cmd(command)

    def turn_off_red(self):
        """
        关闭红灯
        :return:
        """
        command='FE 05 00 02 00 00 78 05'
        self.exec_cmd(command)

    def turn_on_yellow(self):
        """
        开启黄灯
        :return:
        """
        command = 'FE 05 00 01 FF 00 C9 F5'
        self.exec_cmd(command)

    def turn_off_yellow(self):
        """
        关闭黄灯
        :return:
        """
        command = 'FE 05 00 01 00 00 88 05'
        self.exec_cmd(command)

    def turn_on_green(self):
        """
        开启绿灯
        :return:
        """
        command = 'FE 05 00 00 FF 00 98 35'
        self.exec_cmd(command)

    def turn_off_green(self):
        """
        关闭绿灯
        :return:
        """
        command='FE 05 00 00 00 00 D9 C5'
        self.exec_cmd(command)

    def turn_on_door(self):
        """
        开门
        :return:
        """
        command = '01 05 00 13 FF 00 7D FF'
        self.exec_cmd(command)

    def turn_off_door(self):
        """
        关门
        :return:
        """
        command='01 05 00 13 00 00 3C 0F'
        self.exec_cmd(command)

    def turn_on_buzzer(self):
        """
        打开蜂鸣器
        :return:
        """
        command = '01 05 00 14 FF 00 CC 3E'
        self.exec_cmd(command)

    def turn_off_buzzer(self):
        """
        关闭蜂鸣器
        :return:
        """
        command = '01 05 00 14 00 00 8D CE'
        self.exec_cmd(command)

    def get_beam_data(self, command='0C 03 00 00 00 02 C5 16'):
        """
        查询光照强度
        :param command:
        :return:
        """
        try:
            cmd = bytes.fromhex(command)
            with self.serial_lock:
                self.ser.flushInput()
                self.ser.flushOutput()
                self.ser.write(cmd)
                data = self.ser.read(9)
            # logger.debug('beam_data: ' + str(data.hex()))
            data = str(data.hex())
            if data[0:2] == '0c':
                beam_var = int('0x' + data[6:14], 16)
                return beam_var
            else:
                return None
        except Exception as e:
            logger.error('beam_data error: ' + str(e))
            return None

    def read_sensor_data(self):
        """
        Read the UART temperature module.
        Return: (humidity, temperature). The MXB0001 module does not provide
        humidity, so humidity is kept as a compatibility placeholder.
        """
        try:
            humidity = self.temperature_sensor.humidity()
            temperature = self.temperature_sensor.temperature()
            return humidity, temperature
        except Exception as e:
            logger.error("read_sensor_data error: " + str(e))
            return "50.00", "25.00"
    
    def get_body_data(self, command='01 01 00 00 00 07 7D C8'):
        """
        查询人体感应传感器
        :param command: 16进制值
        :return:
        """
        try:
            cmd = bytes.fromhex(command)
            while True:
                with self.serial_lock:
                    self.ser.flushInput()
                    self.ser.flushOutput()
                    self.ser.write(cmd)
                    data = self.ser.read(6)
                time.sleep(1)
        except Exception as e:
            logger.error('body_data error: ' + str(e))

    def fan_power_on(self):
        """
        风扇上电
        :return:
        """
        command = 'FE 05 00 03 FF 00 68 35'
        self.exec_cmd(command)
        time.sleep(0.5)

    def fan_power_off(self):
        """
        风扇断电
        :return:
        """
        command = 'FE 05 00 03 00 00 29 C5'
        self.exec_cmd(command)

    def fan_high_level(self):
        """
        风扇高电平
        :return:
        """
        command = '01 05 00 16 FF 00 6D FE'
        self.exec_cmd(command)

    def fan_low_level(self):
        """
        风扇低电平
        :return:
        """
        command = '01 05 00 16 00 00 2C 0E'
        self.exec_cmd(command)

    def open_fan(self):
        """
        打开风扇的脉冲信号
        :return:
        """
        self.fan_high_level()
        time.sleep(0.3)
        self.fan_low_level()

    def open_ambiance_lamp(self):
        """
        打开风扇的气氛灯脉冲信号
        :return:
        """
        self.fan_high_level()
        time.sleep(1)
        self.fan_low_level()

    def get_body_di_data(self, command='01 01 00 00 00 07 7D C8'):
        """
        获取继电器DI的值，人体传感通过DI口，获取状态值
        :param command: 16进制值
        :return:
        """
        try:
            cmd = bytes.fromhex(command)
            with self.serial_lock:
                self.ser.flushInput()
                self.ser.flushOutput()
                self.ser.write(cmd)
                data = self.ser.read(6)
            data = str(data.hex())
            if data[0:6] == '010101':
                status_var = int('0x' + data[6:8], 16)
                # logger.debug('body_data_status: ' + str(status_var))
                return status_var
            else:
                return None
        except Exception as e:
            logger.error('body_data error: ' + str(e))
            return None

    def get_led_do_data(self):
        """
        获取继电器DO的值，灯光通过DO口获取状态值
        :param command: 16进制值
        :return:
        """
        try:
            command = '01 01 00 10 00 08 3C 09'
            cmd = bytes.fromhex(command)
            with self.serial_lock:
                self.ser.flushInput()
                self.ser.flushOutput()
                self.ser.write(cmd)
                data = self.ser.read(8)
            data = str(data.hex())
            status_var = int('0x' + data[6:8], 16)
            return status_var
        except Exception as e:
            logger.error('Do_data error: ' + str(e))
            return None

    def create_led_table(self):
        create_led = 'create table led(id integer primary key,  red integer, yellow integer, green integer, door integer, fan integer)'
        sql_cmd = 'insert into led (red, yellow, green, door, fan) values (0, 0, 0, 0, 0)'
        conn = sqlite3.connect("face.db")
        # 创建一个游标 curson
        cursor = conn.cursor()
        try:
            cursor.execute(create_led)
            conn.commit()
            cursor.execute(sql_cmd)
            conn.commit()
        except Exception as e:
            pass
        # 执行提交的操作
        conn.commit()
        # 关闭游标
        cursor.close()
        # 关闭数据库
        conn.close()

    def create_livingroom_table(self):
        create_living = 'create table living(id integer primary key, yellow integer, door integer, fan integer)'
        sql_cmd = 'insert into living (yellow, door, fan) values (0, 0, 0)'
        conn = sqlite3.connect("face.db")
        # 创建一个游标 curson
        cursor = conn.cursor()
        try:
            cursor.execute(create_living)
            conn.commit()
            cursor.execute(sql_cmd)
            conn.commit()
        except Exception as e:
            pass
        # 执行提交的操作
        conn.commit()
        # 关闭游标
        cursor.close()
        # 关闭数据库
        conn.close()

    def set_sql_led_status(self, dev):
        if dev == 'red_on':
            sql_cmd = 'UPDATE led SET red = 1;'
        elif dev == 'red_off':
            sql_cmd = 'UPDATE led SET red = 0;'
        elif dev == 'yellow_on':
            sql_cmd = 'UPDATE led SET yellow = 1;'
        elif dev == 'yellow_off':
            sql_cmd = 'UPDATE led SET yellow = 0;'
        elif dev == 'green_on':
            sql_cmd = 'UPDATE led SET green = 1;'
        elif dev == 'green_off':
            sql_cmd = 'UPDATE led SET green = 0;'
        elif dev == 'door_on':
            sql_cmd = 'UPDATE led SET door = 1;'
        elif dev == 'door_off':
            sql_cmd = 'UPDATE led SET door = 0;'
        elif dev == 'fan_on':
            sql_cmd = 'UPDATE led SET fan = 1;'
        elif dev == 'fan_off':
            sql_cmd = 'UPDATE led SET fan = 0;'
        conn = sqlite3.connect("face.db")
        # 创建一个游标 curson
        cursor = conn.cursor()
        try:
            cursor.execute(sql_cmd)
            conn.commit()
        except Exception as e:
            pass
        # 执行提交的操作
        conn.commit()
        # 关闭游标
        cursor.close()
        # 关闭数据库
        conn.close()

    def get_sql_led_status(self):
        sql_cmd = 'select * from led;'
        res_list = []
        conn = sqlite3.connect("face.db")
        # 创建一个游标 curson
        cursor = conn.cursor()
        try:
            led_status = cursor.execute(sql_cmd)
            for row in led_status:
                res_list.append(row)
            conn.commit()
        except Exception as e:
            res_list = []
        # 执行提交的操作
        conn.commit()
        # 关闭游标
        cursor.close()
        # 关闭数据库
        conn.close()
        return res_list

    def close_serial(self):
        """
        关闭串口
        :return:
        """
        if getattr(self.temperature_sensor, "owns_serial", False):
            self.temperature_sensor.ser.close()
        if self._owns_serial:
            self.ser.close()


class AHT10:
    def __init__(self, i2c):
        if i2c is None:
            raise ValueError('I2C object required.') 
        self.i2c = i2c
        self.address = AHT10_ADDRESS
        self.aht10_init()
        self.readings_raw = []
        self.results_parsed = [0, 0]

    def aht10_init(self):
        self.aht10_reset()
        self.i2c.write_i2c_block_data(self.address, 0x70, CMD_INITIALIZE)

    def aht10_reset(self):
        self.i2c.write_byte_data(self.address, 0x70, CMD_RESET)
        time.sleep(0.1)

    def read_raw(self):
        self.i2c.write_i2c_block_data(self.address, 0x70, CMD_MEASURE)
        time.sleep(0.075)
        self.readings_raw = self.i2c.read_i2c_block_data(AHT10_ADDRESS, 0x71, 6)
        self.results_parsed[0] = self.readings_raw[1] << 12 | self.readings_raw[2] << 4 | self.readings_raw[3] >> 4
        self.results_parsed[1] = (self.readings_raw[3] & 0x0F) << 16 | self.readings_raw[4] << 8 | self.readings_raw[5]

    def humidity(self):
        self.read_raw()
        # return (self.results_parsed[0] / 0x100000) * 100
        humidity = (self.results_parsed[0] / 0x100000) * 100
        return f"{humidity:.2f}"

    def temperature(self):
        self.read_raw()
        # return (self.results_parsed[1] / 0x100000) * AHT_TEMPERATURE_CONST - AHT_TEMPERATURE_OFFSET
        temperature = (self.results_parsed[1] / 0x100000) * AHT_TEMPERATURE_CONST - AHT_TEMPERATURE_OFFSET
        return f"{temperature:.2f}"

class UartTemperatureSensor:
    """
    UART temperature reader for the MXB0001 temperature module.

    The old implementation guessed temperature from an unrelated I2C byte.
    This reader only accepts validated UART frames. Keep protocol="pending"
    until the board-side diagnostic script captures the real frame format.
    """

    MIN_VALID_TEMP = -40.0
    MAX_VALID_TEMP = 125.0

    def __init__(
        self,
        ser,
        port,
        lock=None,
        owns_serial=False,
        protocol="pending",
        frame_header="",
        frame_length=0,
        value_offset=0,
        value_length=2,
        value_scale=0.1,
        value_signed=False,
        value_endian="big",
        checksum="none",
    ):
        self.ser = ser
        self.port = port
        self.lock = lock or threading.RLock()
        self.owns_serial = owns_serial
        self.protocol = (protocol or "pending").lower()
        self.frame_header = self._parse_hex(frame_header)
        self.frame_length = int(frame_length or 0)
        self.value_offset = int(value_offset or 0)
        self.value_length = int(value_length or 2)
        self.value_scale = float(value_scale or 1.0)
        self.value_signed = bool(value_signed)
        self.value_endian = "little" if str(value_endian).lower() == "little" else "big"
        self.checksum = (checksum or "none").lower()
        self.buffer = bytearray()
        self.last_temperature: Optional[float] = None
        self._last_warning_at = 0.0

    @staticmethod
    def _parse_hex(value):
        text = str(value or "").replace(" ", "")
        if not text:
            return b""
        try:
            return bytes.fromhex(text)
        except ValueError:
            logger.error("Invalid temperature frame header hex: %s", value)
            return b""

    def humidity(self):
        # The MXB0001 temperature module has no confirmed humidity protocol.
        return "50.00"

    def temperature(self):
        value = self.read_temperature()
        if value is not None:
            self.last_temperature = value
            return f"{value:.2f}"

        if self.protocol == "mxb0001":
            self.last_temperature = None
            return "0.00"

        if self.last_temperature is not None:
            return f"{self.last_temperature:.2f}"

        self._warn_throttled(
            "No valid UART temperature frame yet on %s; returning compatibility fallback",
            self.port,
        )
        return "25.00"

    def read_temperature(self):
        if self.protocol in ("", "pending", "disabled"):
            self._warn_throttled(
                "UART temperature protocol is pending on %s; run tools/probe_temperature_uart.py first",
                self.port,
            )
            return None

        data = self._read_available()
        if not data:
            return None

        if self.protocol == "mxb0001":
            return self._parse_mxb0001(data)

        if self.protocol == "ascii":
            return self._parse_ascii(data)

        if self.protocol == "binary_frame":
            return self._parse_binary(data)

        self._warn_throttled("Unsupported UART temperature protocol: %s", self.protocol)
        return None

    def _read_available(self, collect_seconds=0.6, chunk_size=64):
        if self.protocol == "mxb0001":
            with self.lock:
                self.ser.reset_input_buffer()
                self.ser.write(bytes.fromhex("5A 01 00 5B"))
                return self.ser.read(9)

        chunks = []
        deadline = time.monotonic() + collect_seconds
        with self.lock:
            while time.monotonic() < deadline:
                chunk = self.ser.read(chunk_size)
                if chunk:
                    chunks.append(chunk)
                else:
                    time.sleep(0.02)
        return b"".join(chunks)

    def _warn_throttled(self, msg, *args):
        now = time.time()
        if now - self._last_warning_at >= 10:
            logger.warning(msg, *args)
            self._last_warning_at = now

    def _parse_ascii(self, data):
        text = data.decode("ascii", errors="ignore")
        for match in re.finditer(r"[-+]?\d+(?:\.\d+)?", text):
            temp = float(match.group(0))
            if self._valid_temperature(temp):
                return temp
        return None

    def _parse_mxb0001(self, data):
        if len(data) != 9:
            self._warn_throttled("MXB0001 returned %s bytes on %s, expected 9", len(data), self.port)
            return None

        if data[:2] != b"\xA5\x81":
            self._warn_throttled("MXB0001 invalid frame header on %s: %s", self.port, data.hex())
            return None

        if (sum(data[:-1]) & 0xFF) != data[-1]:
            self._warn_throttled("MXB0001 checksum failed on %s: %s", self.port, data.hex())
            return None

        raw = int.from_bytes(data[6:8], byteorder="big", signed=False)
        temp = raw / 10.0 + 0.2

        # The module reports a low placeholder when no face/body is in range.
        if temp < 30.0:
            self._warn_throttled("MXB0001 has no valid body target on %s: %.1f", self.port, temp)
            return None

        if temp > 45.0:
            self._warn_throttled("MXB0001 out-of-range body temperature on %s: %.1f", self.port, temp)
            return None

        return temp

    def _parse_binary(self, data):
        if self.frame_length <= 0:
            self._warn_throttled("binary_frame protocol requires temperature_frame_length")
            return None

        self.buffer.extend(data)
        if len(self.buffer) > 2048:
            del self.buffer[:-self.frame_length]

        while len(self.buffer) >= self.frame_length:
            if self.frame_header:
                start = self.buffer.find(self.frame_header)
                if start < 0:
                    del self.buffer[:-len(self.frame_header)]
                    return None
                if start > 0:
                    del self.buffer[:start]
                if len(self.buffer) < self.frame_length:
                    return None

            frame = bytes(self.buffer[:self.frame_length])
            if not self._checksum_ok(frame):
                del self.buffer[0]
                continue

            temp = self._decode_temperature(frame)
            if temp is not None and self._valid_temperature(temp):
                del self.buffer[:self.frame_length]
                return temp

            del self.buffer[0]

        return None

    def _decode_temperature(self, frame):
        start = self.value_offset
        end = start + self.value_length
        if start < 0 or end > len(frame) or self.value_length not in (1, 2, 4):
            self._warn_throttled("Invalid temperature value field config")
            return None
        raw = int.from_bytes(
            frame[start:end],
            byteorder=self.value_endian,
            signed=self.value_signed,
        )
        return raw * self.value_scale

    def _checksum_ok(self, frame):
        if self.checksum in ("", "none"):
            return True
        if self.checksum == "sum8":
            return (sum(frame[:-1]) & 0xFF) == frame[-1]
        if self.checksum == "xor8":
            value = 0
            for byte in frame[:-1]:
                value ^= byte
            return value == frame[-1]
        if self.checksum == "crc16_modbus":
            if len(frame) < 3:
                return False
            expected = int.from_bytes(frame[-2:], byteorder="little")
            return self._crc16_modbus(frame[:-2]) == expected
        self._warn_throttled("Unsupported temperature checksum: %s", self.checksum)
        return False

    @staticmethod
    def _crc16_modbus(data):
        crc = 0xFFFF
        for byte in data:
            crc ^= byte
            for _ in range(8):
                if crc & 1:
                    crc = (crc >> 1) ^ 0xA001
                else:
                    crc >>= 1
        return crc & 0xFFFF

    def _valid_temperature(self, value):
        return self.MIN_VALID_TEMP <= value <= self.MAX_VALID_TEMP


class DeprecatedBoardTempSensor:
    def __init__(self, *args, **kwargs):
        raise RuntimeError("Deprecated I2C temperature sensor is disabled; use UartTemperatureSensor")
        if i2c is None:
            raise ValueError("I2C object required.")
        self.i2c = i2c
        self.address = address
        self.reg = reg

    def _read_raw_once(self):
        return self.i2c.read_byte_data(self.address, self.reg)

    def _read_raw_filtered(self, n=9):
        vals = []
        for _ in range(n):
            try:
                vals.append(self._read_raw_once())
            except Exception:
                pass
            time.sleep(0.02)

        if not vals:
            return 0.0

        vals.sort()
        if len(vals) >= 3:
            vals = vals[1:-1]

        return sum(vals) / len(vals)

    def humidity(self):
        # 当前模块未确认有真实湿度协议，先固定返回
        return "50.00"

    def temperature(self):
        raise RuntimeError("Deprecated I2C temperature mapping is disabled; use UartTemperatureSensor")

        # 临时映射：0~255 -> 0~50℃
        temp = 0.0

        # 限幅，避免异常值
        if temp < 0:
            temp = 0.0
        if temp > 50:
            temp = 50.0

        return f"{temp:.2f}"


class AHT10Thread(QThread):
    """
    AHT10 温湿度传感器读取线程
    """
    
    temperatureUpdated = QtCore.pyqtSignal(str)
    humidityUpdated = QtCore.pyqtSignal(str)
    # beamUpdated = pyqtSignal(int)

    def __init__(self,  i2c_bus=1):
        super().__init__()
        # self.parent = parent
        serial_port = '/dev/ttyS0'
        self.qs = QuerySerial(port=serial_port)
        self.working = True
        self.i2c_bus = i2c_bus
        QThread.__init__(self)

    def __del__(self):
        self.working = False
        self.wait()

    def run(self):
        while self.working:
            try:
                # 读取温度和湿度数据
                humidity, temperature = self.qs.read_sensor_data()
                
                # 发射温度更新信号
                self.temperatureUpdated.emit(str(temperature))
                self.humidityUpdated.emit(str(humidity))
#                 # 获取光照强度数据
#                 beam_var = self.parent.get_beam_data()
                
#                 # 发射光照强度更新信号
#                 self.beamUpdated.emit(beam_var)

                time.sleep(2)  # 每2秒读取一次温湿度和光照强度数据，可以根据需求调整间隔
            except Exception as e:
                print(f'AHT10 线程发生错误: {str(e)}')
                time.sleep(1)

    def stop(self):
        self.working = False
        
        
class BeamThread(QThread):
    """
    获取光照值刷新线程
    """
    beamUpdate = QtCore.pyqtSignal(str)

    def __init__(self, beam):
        self.beam = beam
        self.working = True
        QThread.__init__(self)

    def __del__(self):
        self.wait()

    def run(self):
        while self.working:
            try:
                if not self.beam.serial_state:
                    beam = self.beam.qs.get_beam_data()
                    if beam:
                        self.beamUpdate.emit(str(beam))
                    time.sleep(1)
                else:
                    time.sleep(2)
                    # self.msleep(2000)
            except Exception as e:
                logger.error('beam thread error: ' + str(e))
                time.sleep(1)
    def stop(self):
        if self.working:
            self.working = False
            
            


class BodyThread(QThread):
    """
    获取人体红外传感器的状态值和监控摄像头人脸识别后的用户信息，来判断是否为陌生人
    """
    bodyUpdate = QtCore.pyqtSignal(int)

    def __init__(self, body):
        self.body = body
        self.working = True
        QThread.__init__(self)

    def __del__(self):
        self.wait()

    def run(self):
        while self.working:
            try:
                if not self.body.serial_state:
                    body_status = self.body.qs.get_body_di_data()
                    if body_status == 0:
                        user_list = []
                        # body_user = self.body.user
                        for i in range(10):
                            body_user = self.body.user
                            user_list.append(body_user)
                            time.sleep(0.1)
                        if user_list:
                            varity_user = user_list.count(2)
                            stranger = user_list.count(1)
                            no_user = user_list.count(0)
                            if varity_user >= 2:
                                self.bodyUpdate.emit(body_status)
                            elif stranger > 6:
                                self.bodyUpdate.emit(2)
                            elif no_user >8:
                                self.bodyUpdate.emit(1)
                        else:
                            self.bodyUpdate.emit(1)
                    else:
                        self.bodyUpdate.emit(1)
                    time.sleep(3)
                else:
                    time.sleep(3)
            except Exception as e:
                logger.error('body thread error: ' + str(e))
                time.sleep(1)
        # try:
        #     self.body.qs.close_serial()
        # except:
        #     pass

    def stop(self):
        if self.working:
            self.working = False



