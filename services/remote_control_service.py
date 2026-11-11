from __future__ import annotations

import json
import mimetypes
import os
import socket
import threading
import urllib.parse
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional

from common.logger import get_logger
from config.version import APP_VERSION


logger = get_logger("remote_control_service")

CAPTIVE_PORTAL_PATHS = {
    "/generate_204",
    "/gen_204",
    "/hotspot-detect.html",
    "/library/test/success.html",
    "/ncsi.txt",
    "/connecttest.txt",
    "/redirect",
}


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class RemoteControlService:
    def __init__(
        self,
        enabled: bool,
        host: str,
        port: int,
        auth_token: str,
        allow_cors: bool,
        project_root: Path,
        device_service,
        sensor_service,
        voice_service,
        llm_client=None,
        hotspot_service=None,
        home_page=None,
        ui_executor=None,
    ) -> None:
        self.enabled = bool(enabled)
        self.host = host or "0.0.0.0"
        self.port = int(port or 8000)
        self.auth_token = str(auth_token or "").strip()
        self.allow_cors = bool(allow_cors)
        self.project_root = Path(project_root).resolve()
        self.pwa_dir = self.project_root / "web" / "pwa"
        self.assets_dir = self.project_root / "assets"
        self.device_service = device_service
        self.sensor_service = sensor_service
        self.voice_service = voice_service
        self.llm_client = llm_client
        self.hotspot_service = hotspot_service
        self.home_page = home_page
        self.ui_executor = ui_executor
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._action_lock = threading.RLock()
        self._llm_lock = threading.Lock()
        self._llm_starting = False

    def start(self) -> None:
        if not self.enabled:
            logger.info("Remote control service disabled")
            return
        if self._server is not None:
            return

        handler_class = self._make_handler_class()
        try:
            self._server = ReusableThreadingHTTPServer((self.host, self.port), handler_class)
        except OSError as exc:
            logger.warning("Remote control service failed to start on %s:%s: %s", self.host, self.port, exc)
            return

        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="RemoteControlHTTP",
            daemon=True,
        )
        self._thread.start()
        logger.info("Remote control service started: %s", self.access_url())
        if not self.auth_token:
            logger.warning("Remote control token is empty; API authentication is disabled")

    def stop(self) -> None:
        server = self._server
        if server is None:
            return
        logger.info("Stopping remote control service")
        server.shutdown()
        server.server_close()
        self._server = None
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None

    def access_url(self) -> str:
        ip = self._local_ip()
        return "http://%s:%s" % (ip, self.port)

    def _make_handler_class(self):
        service = self

        class RemoteRequestHandler(BaseHTTPRequestHandler):
            def do_OPTIONS(self):  # noqa: N802
                service._send_empty(self, HTTPStatus.NO_CONTENT)

            def do_GET(self):  # noqa: N802
                service._handle_get(self)

            def do_HEAD(self):  # noqa: N802
                service._handle_head(self)

            def do_POST(self):  # noqa: N802
                service._handle_post(self)

            def log_message(self, fmt, *args) -> None:
                logger.debug("%s - %s", self.address_string(), fmt % args)

        return RemoteRequestHandler

    def _handle_get(self, handler: BaseHTTPRequestHandler) -> None:
        parsed = urllib.parse.urlparse(handler.path)
        path = parsed.path or "/"
        try:
            if path.startswith("/api/"):
                if not self._is_authorized(handler, parsed):
                    self._send_json(handler, HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "unauthorized"})
                    return
                if path == "/api/health":
                    self._send_json(handler, HTTPStatus.OK, self._health_payload())
                    return
                if path == "/api/status":
                    self._send_json(handler, HTTPStatus.OK, self._status_payload())
                    return
                self._send_json(handler, HTTPStatus.NOT_FOUND, {"ok": False, "error": "api not found"})
                return

            if self._should_redirect_to_portal(handler, path):
                self._send_redirect(handler, self._portal_url())
                return

            if path == "/":
                self._serve_file(handler, self.pwa_dir / "index.html")
                return
            if path == "/manifest.json":
                self._serve_file(handler, self.pwa_dir / "manifest.json")
                return
            if path == "/sw.js":
                self._serve_file(handler, self.pwa_dir / "sw.js")
                return
            if path.startswith("/assets/"):
                self._serve_static_from_root(handler, self.project_root, path.lstrip("/"))
                return

            static_path = path.lstrip("/")
            self._serve_static_from_root(handler, self.pwa_dir, static_path)
        except Exception as exc:
            logger.exception("Remote GET failed: %s", path)
            self._send_json(handler, HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def _handle_head(self, handler: BaseHTTPRequestHandler) -> None:
        parsed = urllib.parse.urlparse(handler.path)
        path = parsed.path or "/"
        try:
            if path.startswith("/api/"):
                if not self._is_authorized(handler, parsed):
                    self._send_empty(handler, HTTPStatus.UNAUTHORIZED)
                    return
                self._send_empty(handler, HTTPStatus.OK)
                return

            if self._should_redirect_to_portal(handler, path):
                self._send_redirect(handler, self._portal_url(), body=False)
                return

            self._send_empty(handler, HTTPStatus.OK)
        except Exception:
            logger.exception("Remote HEAD failed: %s", path)
            self._send_empty(handler, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _handle_post(self, handler: BaseHTTPRequestHandler) -> None:
        parsed = urllib.parse.urlparse(handler.path)
        path = parsed.path or "/"
        try:
            if not path.startswith("/api/"):
                self._send_json(handler, HTTPStatus.NOT_FOUND, {"ok": False, "error": "api not found"})
                return
            if not self._is_authorized(handler, parsed):
                self._send_json(handler, HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "unauthorized"})
                return
            if path != "/api/action":
                self._send_json(handler, HTTPStatus.NOT_FOUND, {"ok": False, "error": "api not found"})
                return

            payload = self._read_json_body(handler)
            action = str(payload.get("action") or "").strip()
            if not action:
                self._send_json(handler, HTTPStatus.BAD_REQUEST, {"ok": False, "error": "missing action"})
                return

            result = self._perform_action(action, payload)
            status_code = HTTPStatus.OK if result.get("ok") else HTTPStatus.BAD_REQUEST
            self._send_json(handler, status_code, result)
        except Exception as exc:
            logger.exception("Remote POST failed: %s", path)
            self._send_json(handler, HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})

    def _perform_action(self, action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        background_actions = {
            "voice_trigger": self._action_voice_trigger,
            "llm_start": self._action_llm_start,
            "llm_stop": self._action_llm_stop,
            "volume_set": lambda: self._action_volume_set(payload),
        }
        if action in background_actions:
            return background_actions[action]()

        with self._action_lock:
            handlers = {
                "living_light_on": lambda: self._device_call("turn_on_red", "turn_on_living_light", "已打开客厅灯"),
                "living_light_off": lambda: self._device_call("turn_off_red", "turn_off_living_light", "已关闭客厅灯"),
                "living_light_toggle": lambda: self._toggle("red", "turn_on_red", "turn_off_red", "turn_on_living_light", "turn_off_living_light", "客厅灯"),
                "bedroom_light_on": lambda: self._device_call("turn_on_yellow", "turn_on_bedroom_light", "已打开卧室灯"),
                "bedroom_light_off": lambda: self._device_call("turn_off_yellow", "turn_off_bedroom_light", "已关闭卧室灯"),
                "bedroom_light_toggle": lambda: self._toggle("yellow", "turn_on_yellow", "turn_off_yellow", "turn_on_bedroom_light", "turn_off_bedroom_light", "卧室灯"),
                "bathroom_light_on": lambda: self._device_call("turn_on_green", "turn_on_bathroom_light", "已打开卫生间灯"),
                "bathroom_light_off": lambda: self._device_call("turn_off_green", "turn_off_bathroom_light", "已关闭卫生间灯"),
                "bathroom_light_toggle": lambda: self._toggle("green", "turn_on_green", "turn_off_green", "turn_on_bathroom_light", "turn_off_bathroom_light", "卫生间灯"),
                "all_lights_on": lambda: self._device_call("turn_on_all_lights", "turn_on_light", "已打开全部灯光"),
                "all_lights_off": lambda: self._device_call("turn_off_all_lights", "turn_off_light", "已关闭全部灯光"),
                "fan_on": lambda: self._device_call("fan_on", "fan_on", "已打开风扇"),
                "fan_off": lambda: self._device_call("fan_off", "fan_off", "已关闭风扇"),
                "fan_toggle": lambda: self._toggle("fan", "fan_on", "fan_off", "fan_on", "fan_off", "风扇"),
                "door_open": self._action_door_open,
                "door_close": lambda: self._device_call("close_door", "close_door", "门已关闭"),
                "refresh_status": lambda: self._ok("状态已刷新", "refresh_status"),
                "security_on": lambda: self._action_security_mode(True),
                "security_off": lambda: self._action_security_mode(False),
                "security_toggle": lambda: self._action_security_mode(None),
                "open_face_page": self._action_open_face_page,
                "open_register_page": self._action_open_register_page,
                "back_home": self._action_back_home,
            }
            handler = handlers.get(action)
            if handler is None:
                return {"ok": False, "error": "unknown action: %s" % action}
            result = handler()
            result["status"] = self._status_payload(fast=True).get("data")
            return result

    def _device_call(self, method_name: str, feedback: str, message: str) -> Dict[str, Any]:
        method = getattr(self.device_service, method_name)
        method()
        self._after_action(feedback, message)
        return {"ok": True, "message": message}

    def _toggle(
        self,
        state_key: str,
        on_method: str,
        off_method: str,
        on_feedback: str,
        off_feedback: str,
        label: str,
    ) -> Dict[str, Any]:
        state = self.device_service.get_state()
        enabled = int(state.get(state_key, 0) or 0) == 1
        if enabled:
            return self._device_call(off_method, off_feedback, "已关闭%s" % label)
        return self._device_call(on_method, on_feedback, "已打开%s" % label)

    def _action_door_open(self) -> Dict[str, Any]:
        self.device_service.open_door()
        self._after_action("open_door", "门已打开，3秒后自动关闭")
        timer = threading.Timer(3.0, self._auto_close_door)
        timer.daemon = True
        timer.start()
        return {"ok": True, "message": "门已打开，3秒后自动关闭"}

    def _auto_close_door(self) -> None:
        try:
            self.device_service.close_door()
            self._after_action("close_door", "门已自动关闭")
        except Exception:
            logger.exception("Remote auto close door failed")

    def _action_voice_trigger(self) -> Dict[str, Any]:
        trigger = getattr(self.voice_service, "trigger_once", None)
        if not callable(trigger):
            return {"ok": False, "error": "voice service unavailable"}
        threading.Thread(target=trigger, name="RemoteVoiceTrigger", daemon=True).start()
        return {"ok": True, "message": "已开始语音采集"}

    def _action_llm_start(self) -> Dict[str, Any]:
        llm_client = self.llm_client
        if llm_client is None or not getattr(llm_client, "available", False):
            return {"ok": False, "error": "智能小智未启用"}
        if getattr(llm_client, "enabled", False):
            return {"ok": True, "message": "智能小智已开启"}

        with self._llm_lock:
            if self._llm_starting:
                return {"ok": True, "message": "智能小智正在启动"}
            self._llm_starting = True

        self._append_ui_log("正在通过手机端启动智能小智")
        self._refresh_smart_button()
        threading.Thread(target=self._llm_start_worker, name="RemoteLLMStart", daemon=True).start()
        return {"ok": True, "message": "智能小智正在启动"}

    def _llm_start_worker(self) -> None:
        ok = False
        error = ""
        try:
            activate = getattr(self.llm_client, "activate", None)
            ok = bool(activate(wait=True)) if callable(activate) else False
        except Exception as exc:
            error = str(exc)
            logger.exception("Remote LLM start failed")
        finally:
            with self._llm_lock:
                self._llm_starting = False

        if ok:
            self._append_ui_log("智能小智已开启")
        else:
            self._append_ui_log("智能小智启动失败%s" % ("：" + error if error else ""))
        self._refresh_smart_button()

    def _action_llm_stop(self) -> Dict[str, Any]:
        llm_client = self.llm_client
        if llm_client is None:
            return {"ok": False, "error": "智能小智未配置"}
        deactivate = getattr(llm_client, "deactivate", None)
        if callable(deactivate):
            deactivate(stop_service=True)
        else:
            llm_client.enabled = False
        with self._llm_lock:
            self._llm_starting = False
        self._append_ui_log("已通过手机端关闭智能小智")
        self._refresh_smart_button()
        return {"ok": True, "message": "智能小智已关闭"}

    def _action_volume_set(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        audio_io = getattr(self.voice_service, "audio_io", None)
        setter = getattr(audio_io, "set_volume_percent", None)
        if not callable(setter):
            return {"ok": False, "error": "音量控制不可用"}

        try:
            value = int(payload.get("value"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "invalid volume value"}

        value = setter(value)
        if bool(payload.get("preview", False)):
            preview = getattr(audio_io, "play_volume_preview", None)
            if callable(preview):
                threading.Thread(target=preview, name="RemoteVolumePreview", daemon=True).start()
        return {"ok": True, "message": "音量已设置为%d%%" % value, "volume": value}

    def _action_security_mode(self, enabled: Optional[bool]) -> Dict[str, Any]:
        if not self.home_page:
            return {"ok": False, "error": "安保模式不可用"}
        if enabled is None:
            action = getattr(self.home_page, "toggle_security_mode", None)
        else:
            setter = getattr(self.home_page, "set_security_mode", None)
            action = (lambda: setter(enabled)) if callable(setter) else None
        if not callable(action):
            return {"ok": False, "error": "安保模式不可用"}

        active = bool(self._run_ui_wait(action))
        feedback = "security_on" if active else "security_off"
        self._after_action(feedback, "安保模式已%s" % ("开启" if active else "关闭"))
        return {
            "ok": True,
            "message": "安保模式已%s" % ("开启" if active else "关闭"),
            "security": active,
        }

    def _action_open_face_page(self) -> Dict[str, Any]:
        if not self.home_page or not hasattr(self.home_page, "on_face_clicked"):
            return {"ok": False, "error": "人脸识别页面不可用"}
        self._run_ui(self.home_page.on_face_clicked)
        self._after_action("open_face_page", "已打开人脸识别页面")
        return {"ok": True, "message": "已打开人脸识别页面"}

    def _action_open_register_page(self) -> Dict[str, Any]:
        if not self.home_page or not hasattr(self.home_page, "on_register_clicked"):
            return {"ok": False, "error": "注册页面不可用"}
        self._run_ui(self.home_page.on_register_clicked)
        self._after_action("open_register_page", "已打开注册页面")
        return {"ok": True, "message": "已打开注册页面"}

    def _action_back_home(self) -> Dict[str, Any]:
        if not self.home_page or not hasattr(self.home_page, "close_child_pages"):
            return {"ok": False, "error": "首页控制不可用"}
        self._run_ui(self.home_page.close_child_pages)
        self._after_action("back_home", "已返回首页")
        return {"ok": True, "message": "已返回首页"}

    def _ok(self, message: str, feedback: str = "") -> Dict[str, Any]:
        self._after_action(feedback, message)
        return {"ok": True, "message": message}

    def _after_action(self, feedback: str, log_message: str = "") -> None:
        if not self.home_page:
            return

        def _update() -> None:
            if feedback and hasattr(self.home_page, "show_action_feedback"):
                self.home_page.show_action_feedback(feedback)
            if hasattr(self.home_page, "refresh_state"):
                self.home_page.refresh_state()
            if log_message and hasattr(self.home_page, "append_log"):
                self.home_page.append_log("[手机端] " + log_message)

        self._run_ui(_update)

    def _append_ui_log(self, message: str) -> None:
        if self.home_page and hasattr(self.home_page, "append_log"):
            self._run_ui(lambda: self.home_page.append_log("[手机端] " + message))

    def _refresh_smart_button(self) -> None:
        if self.home_page and hasattr(self.home_page, "_refresh_smart_button"):
            self._run_ui(self.home_page._refresh_smart_button)

    def _run_ui(self, fn) -> None:
        if callable(self.ui_executor):
            self.ui_executor(fn)
        elif callable(fn):
            fn()

    def _run_ui_wait(self, fn, timeout: float = 2.0):
        if not callable(fn):
            return None
        if not callable(self.ui_executor):
            return fn()

        done = threading.Event()
        result: Dict[str, Any] = {}

        def _wrapper() -> None:
            try:
                result["value"] = fn()
            except Exception as exc:
                result["error"] = exc
            finally:
                done.set()

        self.ui_executor(_wrapper)
        done.wait(timeout)
        if "error" in result:
            raise result["error"]
        return result.get("value")

    def _health_payload(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "data": {
                "service": "remote_control",
                "version": APP_VERSION,
                "time": self._now_text(),
                "access_url": self.access_url(),
            },
        }

    def _status_payload(self, fast: bool = False) -> Dict[str, Any]:
        return {
            "ok": True,
            "data": {
                "version": APP_VERSION,
                "time": self._now_text(),
                "devices": self._device_status(),
                "sensors": self._sensor_status(fast=fast),
                "voice": self._voice_status(),
                "llm": self._llm_status(),
                "security": self._security_status(),
                "hotspot": self._hotspot_status(fast=fast),
                "volume": self._volume_status(),
            },
        }

    def _device_status(self) -> Dict[str, Any]:
        state = self.device_service.get_state()

        def enabled(key: str) -> bool:
            return int(state.get(key, 0) or 0) == 1

        return {
            "living_light": enabled("red"),
            "bedroom_light": enabled("yellow"),
            "bathroom_light": enabled("green"),
            "door": enabled("door"),
            "fan": enabled("fan"),
            "buzzer": enabled("buzzer"),
            "raw": state,
        }

    def _sensor_status(self, fast: bool = False) -> Dict[str, Any]:
        try:
            if fast:
                getter = getattr(self.sensor_service, "get_cached", None)
                data = getter() if callable(getter) else None
                if data is None:
                    return self._empty_sensor_status()
                return self._sensor_data_payload(data)

            reader = getattr(self.sensor_service, "read_cached", None)
            if callable(reader):
                try:
                    data = reader(5.0 if fast else 1.0)
                except TypeError:
                    data = reader()
            else:
                data = self.sensor_service.read_all()
            return self._sensor_data_payload(data)
        except Exception as exc:
            logger.exception("Remote sensor status failed")
            payload = self._empty_sensor_status()
            payload["error"] = str(exc)
            return payload

    @staticmethod
    def _sensor_data_payload(data) -> Dict[str, Any]:
        return {
            "light": data.light,
            "temperature": data.temperature,
            "humidity": data.humidity,
            "body_detected": data.body_detected,
            "error": "",
        }

    @staticmethod
    def _empty_sensor_status() -> Dict[str, Any]:
        return {
            "light": None,
            "temperature": None,
            "humidity": None,
            "body_detected": False,
            "error": "",
        }

    def _voice_status(self) -> Dict[str, Any]:
        snapshot = getattr(self.voice_service, "snapshot", None)
        if callable(snapshot):
            return snapshot()
        return {}

    def _llm_status(self) -> Dict[str, Any]:
        llm_client = self.llm_client
        return {
            "available": bool(llm_client is not None and getattr(llm_client, "available", False)),
            "enabled": bool(llm_client is not None and getattr(llm_client, "enabled", False)),
            "starting": bool(self._llm_starting),
        }

    def _security_status(self) -> Dict[str, Any]:
        getter = getattr(self.home_page, "is_security_mode_enabled", None)
        enabled = bool(getter()) if callable(getter) else False
        return {"enabled": enabled}

    def _hotspot_status(self, fast: bool = False) -> Dict[str, Any]:
        if self.hotspot_service is None:
            return {
                "active": False,
                "ssid": "",
                "ip": "",
                "count": 0,
                "clients": [],
                "error": "hotspot service unavailable",
            }

        try:
            status = None
            if fast:
                getter = getattr(self.hotspot_service, "get_cached_status", None)
                status = getter() if callable(getter) else None
                if status is None:
                    return {
                        "active": False,
                        "ssid": "",
                        "ip": "",
                        "count": 0,
                        "clients": [],
                        "error": "",
                    }
            if status is None:
                status = self.hotspot_service.read_status(max_age=5.0 if fast else 2.0)
            return {
                "active": bool(status.active),
                "ssid": status.ssid,
                "ip": status.ip,
                "count": status.count,
                "clients": [
                    {"name": client.name, "ip": client.ip, "mac": client.mac}
                    for client in status.clients
                ],
                "error": "",
            }
        except Exception as exc:
            logger.exception("Remote hotspot status failed")
            return {
                "active": False,
                "ssid": "",
                "ip": "",
                "count": 0,
                "clients": [],
                "error": str(exc),
            }

    def _volume_status(self) -> int:
        audio_io = getattr(self.voice_service, "audio_io", None)
        getter = getattr(audio_io, "get_volume_percent", None)
        if callable(getter):
            return int(getter())
        return 100

    def _is_authorized(self, handler: BaseHTTPRequestHandler, parsed) -> bool:
        if not self.auth_token:
            return True
        header_token = handler.headers.get("X-Smart-Home-Token", "")
        query = urllib.parse.parse_qs(parsed.query or "")
        query_token = (query.get("token") or [""])[0]
        return header_token == self.auth_token or query_token == self.auth_token

    def _read_json_body(self, handler: BaseHTTPRequestHandler) -> Dict[str, Any]:
        try:
            content_length = int(handler.headers.get("Content-Length", "0") or 0)
        except ValueError:
            content_length = 0
        if content_length <= 0:
            return {}
        if content_length > 65536:
            raise ValueError("request body too large")
        raw = handler.rfile.read(content_length)
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def _send_json(self, handler: BaseHTTPRequestHandler, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        handler.send_response(int(status))
        self._send_common_headers(handler)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    def _send_redirect(self, handler: BaseHTTPRequestHandler, location: str, body: bool = True) -> None:
        body = (
            "<!doctype html><meta charset='utf-8'>"
            "<meta http-equiv='refresh' content='0;url=%s'>"
            "<a href='%s'>Open SmartHome</a>" % (location, location)
        ).encode("utf-8") if body else b""
        handler.send_response(HTTPStatus.FOUND)
        self._send_common_headers(handler)
        handler.send_header("Location", location)
        handler.send_header("Content-Type", "text/html; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    def _send_empty(self, handler: BaseHTTPRequestHandler, status: int) -> None:
        handler.send_response(int(status))
        self._send_common_headers(handler)
        handler.send_header("Content-Length", "0")
        handler.end_headers()

    def _send_common_headers(self, handler: BaseHTTPRequestHandler) -> None:
        handler.send_header("Cache-Control", "no-store" if handler.path.startswith("/api/") else "public, max-age=300")
        if self.allow_cors:
            handler.send_header("Access-Control-Allow-Origin", "*")
            handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            handler.send_header("Access-Control-Allow-Headers", "Content-Type, X-Smart-Home-Token")

    def _serve_static_from_root(self, handler: BaseHTTPRequestHandler, root: Path, relative_path: str) -> None:
        file_path = self._safe_path(root, relative_path)
        if file_path is None:
            self._send_json(handler, HTTPStatus.FORBIDDEN, {"ok": False, "error": "forbidden"})
            return
        self._serve_file(handler, file_path)

    def _serve_file(self, handler: BaseHTTPRequestHandler, file_path: Path) -> None:
        file_path = Path(file_path)
        if not file_path.exists() or not file_path.is_file():
            self._send_json(handler, HTTPStatus.NOT_FOUND, {"ok": False, "error": "not found"})
            return

        body = file_path.read_bytes()
        content_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        if file_path.suffix == ".js":
            content_type = "application/javascript; charset=utf-8"
        elif file_path.suffix in (".html", ".css", ".json"):
            content_type = content_type + "; charset=utf-8"

        handler.send_response(HTTPStatus.OK)
        self._send_common_headers(handler)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    @staticmethod
    def _safe_path(root: Path, relative_path: str) -> Optional[Path]:
        clean = urllib.parse.unquote(relative_path or "").replace("\\", "/").lstrip("/")
        candidate = (root / clean).resolve()
        root_resolved = root.resolve()
        try:
            if os.path.commonpath([str(root_resolved), str(candidate)]) != str(root_resolved):
                return None
        except ValueError:
            return None
        return candidate

    def _should_redirect_to_portal(self, handler: BaseHTTPRequestHandler, path: str) -> bool:
        host = (handler.headers.get("Host") or "").lower()
        if host.endswith(":%s" % self.port):
            return path in CAPTIVE_PORTAL_PATHS
        return path == "/" or path in CAPTIVE_PORTAL_PATHS

    def _portal_url(self) -> str:
        return "http://10.42.0.1:%s/" % self.port

    @staticmethod
    def _now_text() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _local_ip() -> str:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        except Exception:
            try:
                return socket.gethostbyname(socket.gethostname())
            except Exception:
                return "127.0.0.1"
        finally:
            sock.close()
