from __future__ import annotations

import os
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

from common.logger import get_logger


logger = get_logger("hotspot_service")


@dataclass
class HotspotClient:
    name: str
    ip: str
    mac: str


@dataclass
class HotspotStatus:
    active: bool
    ssid: str
    ip: str
    clients: List[HotspotClient]

    @property
    def count(self) -> int:
        return len(self.clients)


class HotspotService:
    def __init__(
        self,
        interface: str = "wlan0",
        ssid: str = "SmartHome",
        password: str = "12345678",
        connection_name: str = "SmartHomeHotspot",
        hotspot_ip: str = "10.42.0.1",
        start_script: str = "/usr/local/bin/start_smart_home_hotspot",
        start_timeout_seconds: float = 20.0,
        lease_path: str = "",
        sudo_reader: str = "/usr/local/bin/read_smart_home_hotspot_clients",
    ) -> None:
        self.interface = interface
        self.ssid = ssid
        self.password = password
        self.connection_name = connection_name
        self.hotspot_ip = hotspot_ip
        self.start_script = start_script
        self.start_timeout_seconds = start_timeout_seconds
        self.lease_path = Path(lease_path or "/var/lib/NetworkManager/dnsmasq-%s.leases" % interface)
        self.sudo_reader = sudo_reader
        self._cache_lock = threading.RLock()
        self._cached_status: HotspotStatus | None = None
        self._cached_at = 0.0
        self._start_lock = threading.RLock()
        self._start_thread = None

    def start_async(self) -> None:
        with self._start_lock:
            if self._start_thread is not None and self._start_thread.is_alive():
                return
            self._start_thread = threading.Thread(
                target=self.start,
                name="SmartHomeHotspotStart",
                daemon=True,
            )
            self._start_thread.start()

    def start(self) -> bool:
        if self._is_hotspot_active():
            logger.info("SmartHome hotspot already active: %s", self._interface_ip())
            self.read_status(max_age=0.0)
            return True

        script = self._resolve_start_script()
        if not script:
            logger.warning("SmartHome hotspot start script not found")
            return False

        cmd = self._start_command(script)
        env = os.environ.copy()
        env.update(
            {
                "IFACE": self.interface,
                "SSID": self.ssid,
                "PASSWORD": self.password,
                "CON_NAME": self.connection_name,
                "HOTSPOT_IP": self.hotspot_ip,
                "PORTAL_URL": "http://%s:8000/" % self.hotspot_ip,
            }
        )

        logger.info("Starting SmartHome hotspot: %s", " ".join(cmd))
        try:
            result = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                timeout=self.start_timeout_seconds,
                check=False,
            )
        except Exception:
            logger.exception("Failed to start SmartHome hotspot")
            return False

        stdout = result.stdout.decode("utf-8", "replace").strip()
        stderr = result.stderr.decode("utf-8", "replace").strip()
        if result.returncode != 0:
            logger.warning("SmartHome hotspot start failed: rc=%s stderr=%s", result.returncode, stderr)
            return False

        logger.info("SmartHome hotspot started: %s", stdout.replace("\n", " | "))
        with self._cache_lock:
            self._cached_status = None
            self._cached_at = 0.0
        self.read_status(max_age=0.0)
        return True

    def read_status(self, max_age: float = 2.0) -> HotspotStatus:
        now = time.monotonic()
        with self._cache_lock:
            if self._cached_status is not None and now - self._cached_at <= max_age:
                return self._cached_status

            active = self._is_hotspot_active()
            status = HotspotStatus(
                active=active,
                ssid=self.ssid,
                ip=self._interface_ip() if active else "",
                clients=self._read_clients() if active else [],
            )
            self._cached_status = status
            self._cached_at = time.monotonic()
            return status

    def get_cached_status(self) -> HotspotStatus | None:
        with self._cache_lock:
            return self._cached_status

    def _resolve_start_script(self) -> str:
        candidates = [
            self.start_script,
            "/usr/local/bin/start_smart_home_hotspot",
            str(Path(__file__).resolve().parent.parent / "tools" / "start_smart_home_hotspot.sh"),
        ]
        for candidate in candidates:
            if candidate and Path(candidate).exists():
                return candidate
        return ""

    def _start_command(self, script: str) -> List[str]:
        runner = ["bash", script] if script.endswith(".sh") else [script]
        if os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() != 0:
            return ["sudo", "-n"] + runner
        return runner

    def format_status_text(self, status: HotspotStatus) -> str:
        if not status.active:
            return "热点：%s（未开启）\n热点连接设备数 0" % self.ssid

        hotspot_line = "热点：%s    地址：%s" % (status.ssid, status.ip or "--")
        count_line = "热点连接设备数 %d" % status.count
        if not status.clients:
            return "%s\n%s" % (hotspot_line, count_line)

        users = []
        for index, client in enumerate(status.clients, 1):
            users.append("用户%d：%s" % (index, client.name))
        return "%s\n%s\n%s" % (hotspot_line, count_line, "   ".join(users))

    def _read_clients(self) -> List[HotspotClient]:
        leases = self._read_lease_text()
        clients = self._parse_leases(leases)
        if clients:
            return clients
        return self._read_neigh_clients()

    def _read_lease_text(self) -> str:
        if Path(self.sudo_reader).exists():
            return self._read_lease_text_with_sudo()
        try:
            return self.lease_path.read_text(encoding="utf-8", errors="replace")
        except PermissionError:
            return self._read_lease_text_with_sudo()
        except FileNotFoundError:
            return self._read_lease_text_with_sudo()
        except Exception:
            logger.exception("Failed to read hotspot lease file")
            return ""

    def _read_lease_text_with_sudo(self) -> str:
        if not Path(self.sudo_reader).exists():
            return ""
        try:
            return subprocess.check_output(
                ["sudo", "-n", self.sudo_reader],
                stderr=subprocess.DEVNULL,
                timeout=4.0,
            ).decode("utf-8", "replace")
        except Exception:
            return ""

    def _parse_leases(self, text: str) -> List[HotspotClient]:
        now = int(time.time())
        clients: List[HotspotClient] = []
        seen: Dict[str, bool] = {}

        for line in (text or "").splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            try:
                expires = int(parts[0])
            except ValueError:
                expires = 0
            if expires and expires < now:
                continue

            mac = parts[1]
            ip = parts[2]
            raw_name = parts[3]
            key = mac.lower() if mac else ip
            if not key or seen.get(key):
                continue
            seen[key] = True

            name = self._friendly_name(raw_name, ip, mac)
            clients.append(HotspotClient(name=name, ip=ip, mac=mac))
        return clients

    def _read_neigh_clients(self) -> List[HotspotClient]:
        try:
            output = subprocess.check_output(
                ["ip", "neigh", "show", "dev", self.interface],
                stderr=subprocess.DEVNULL,
                timeout=1.0,
            ).decode("utf-8", "replace")
        except Exception:
            return []

        clients: List[HotspotClient] = []
        seen: Dict[str, bool] = {}
        for line in output.splitlines():
            parts = line.split()
            if len(parts) < 5 or "lladdr" not in parts:
                continue
            state = parts[-1].upper()
            if state in ("FAILED", "INCOMPLETE"):
                continue
            ip = parts[0]
            mac = parts[parts.index("lladdr") + 1]
            key = mac.lower() if mac else ip
            if seen.get(key):
                continue
            seen[key] = True
            clients.append(HotspotClient(name=ip, ip=ip, mac=mac))
        return clients

    def _is_hotspot_active(self) -> bool:
        try:
            output = subprocess.check_output(
                ["nmcli", "-t", "-f", "DEVICE,STATE,CONNECTION", "dev", "status"],
                stderr=subprocess.DEVNULL,
                timeout=1.0,
            ).decode("utf-8", "replace")
        except Exception:
            return bool(self._interface_ip())

        interface_ip = self._interface_ip()
        hotspot_ip = interface_ip.startswith("10.42.")

        for line in output.splitlines():
            parts = line.split(":")
            if len(parts) >= 3 and parts[0] == self.interface:
                return parts[1] == "connected" and (
                    "Hotspot" in parts[2]
                    or self.ssid in parts[2]
                    or hotspot_ip
                )
        return False

    def _interface_ip(self) -> str:
        try:
            output = subprocess.check_output(
                ["ip", "-4", "-o", "addr", "show", self.interface],
                stderr=subprocess.DEVNULL,
                timeout=1.0,
            ).decode("utf-8", "replace")
        except Exception:
            return ""

        for line in output.splitlines():
            parts = line.split()
            if len(parts) >= 4:
                return parts[3].split("/", 1)[0]
        return ""

    @staticmethod
    def _friendly_name(raw_name: str, ip: str, mac: str) -> str:
        name = (raw_name or "").strip()
        if not name or name == "*":
            return ip or mac or "未知设备"
        return name.replace("-", " ")
