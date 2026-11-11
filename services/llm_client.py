from __future__ import annotations

import json
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, Optional

from common.logger import get_logger


logger = get_logger("llm_client")


class LLMClient:
    ALLOWED_INTENTS = {
        "turn_on_light",
        "turn_off_light",
        "fan_on",
        "fan_off",
        "open_door",
        "close_door",
        "refresh_status",
        "open_register_page",
        "open_face_page",
        "close_register_page",
        "close_face_page",
        "back_home",
    }

    REMOVE_CHARS = set(" \t\r\n,，。.!！?？;；:：、\"'“”‘’（）()[]{}<>《》【】/\\|_-+=~`·")
    KEYWORD_INTENTS = (
        ("fan_on", ("有点热", "太热", "很热", "好热", "屋里热", "房间热", "有点闷", "太闷", "降温", "凉快一点"), "好的，已打开风扇"),
        ("fan_off", ("有点冷", "太冷", "很冷", "好冷", "风太大", "不要吹风", "别吹风", "关掉风", "关闭风尚", "关风尚", "关闭通风", "关通风", "关闭通车", "关通车"), "好的，已关闭风扇"),
        ("turn_on_light", ("有点暗", "太暗", "很暗", "好暗", "屋里暗", "房间暗", "看不清", "需要照明", "好黑", "太黑", "很黑", "黑呀", "屋里黑", "房间黑"), "好的，已打开灯光"),
        ("turn_off_light", ("太亮", "很亮", "有点亮", "睡觉", "休息了"), "好的，已关闭灯光"),
        ("open_register_page", ("注册", "添加用户"), "好的，已打开注册页面"),
        ("open_face_page", ("人脸", "人脸识别", "人脸登录"), "好的，已打开人脸页面"),
        ("close_register_page", ("关闭注册", "退出注册", "关掉注册"), "好的，已关闭注册页面"),
        ("close_face_page", ("关闭人脸", "退出人脸", "关掉人脸"), "好的，已关闭人脸页面"),
        ("back_home", ("返回首页", "回到首页", "返回主页", "关闭页面", "退出页面"), "好的，已返回首页"),
        ("refresh_status", ("刷新", "查看状态", "当前状态"), "好的，状态已刷新"),
        ("open_door", ("开门", "打开门", "解锁"), "好的，门已打开"),
        ("close_door", ("关门", "关闭门", "门关上", "锁门"), "好的，门已关闭"),
    )

    SYSTEM_PROMPT = """
你是智能家居语音意图分类器，只输出一个 JSON 对象。
不要输出 Markdown，不要解释，不要反问。

JSON 字段固定如下：
type 只能是 "command" 或 "chat"
intent 只能是 null 或以下值之一：
turn_on_light, turn_off_light, fan_on, fan_off, open_door, close_door, refresh_status, open_register_page, open_face_page, close_register_page, close_face_page, back_home
reply 是不超过 20 个中文字符的播报文本。

判断规则：
热、闷、需要降温、想凉快 => fan_on
冷、风太大、不想吹风 => fan_off
暗、看不清、需要照明 => turn_on_light
太亮、关灯、睡觉 => turn_off_light
开门、解锁 => open_door
关门、锁门 => close_door
刷新、查看状态 => refresh_status
注册、添加用户 => open_register_page
人脸、人脸识别、人脸登录 => open_face_page
关闭注册页、退出注册页 => close_register_page
关闭人脸页、退出人脸识别 => close_face_page
返回首页、关闭页面、退出页面 => back_home
问候、你是谁、闲聊、项目介绍 => chat，intent 为 null
不确定时必须用 chat，intent 为 null。

示例：
用户：我有点热
输出：{"type":"command","intent":"fan_on","reply":"好的，已打开风扇"}
用户：屋里有点暗
输出：{"type":"command","intent":"turn_on_light","reply":"好的，已打开灯光"}
用户：你是谁
输出：{"type":"chat","intent":null,"reply":"我是离线语音助手"}
""".strip()

    def __init__(
        self,
        enabled: bool = False,
        base_url: str = "http://127.0.0.1:8080",
        model: str = "qwen2.5-0.5b-instruct",
        timeout_seconds: float = 20.0,
        max_tokens: int = 80,
        temperature: float = 0.2,
        auto_start: bool = True,
        start_script: str = "/home/nle/offline_llm/start_llm.sh",
    ) -> None:
        self.available = bool(enabled)
        self.enabled = False
        self.base_url = (base_url or "http://127.0.0.1:8080").rstrip("/")
        self.model = (model or "qwen2.5-0.5b-instruct").strip()
        self.timeout_seconds = float(timeout_seconds or 20.0)
        self.max_tokens = int(max_tokens or 80)
        self.temperature = float(temperature or 0.2)
        self.auto_start = bool(auto_start)
        self.start_script = (start_script or "").strip()
        self._auto_start_attempted = False
        self._warmup_lock = threading.Lock()
        self._warmup_thread = None

    def activate(self, wait: bool = True) -> bool:
        if not self.available:
            logger.info("LLM feature is disabled in config")
            return False

        if self._health_check(timeout_seconds=0.8):
            self._prewarm_prompt()
            self.enabled = True
            logger.info("LLM runtime enabled")
            return True

        if not self.auto_start or not self._is_local_base_url():
            return False
        if not self.start_script or not Path(self.start_script).exists():
            logger.warning("LLM start script not found: %s", self.start_script)
            return False

        if not wait:
            self.enabled = True
            self.warm_up_async()
            return True

        with self._warmup_lock:
            self._auto_start_attempted = True
            logger.info("Starting LLM service: %s", self.start_script)
            subprocess.Popen(
                [self.start_script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

        if self._wait_until_ready(timeout_seconds=45.0):
            self._prewarm_prompt()
            self.enabled = True
            logger.info("LLM runtime enabled")
            return True
        return False

    def deactivate(self, stop_service: bool = False) -> None:
        self.enabled = False
        logger.info("LLM runtime disabled")
        if stop_service:
            self.stop_service_async()

    def stop_service_async(self) -> None:
        if not self._is_local_base_url() or not self.start_script:
            return
        stop_script = Path(self.start_script).with_name("stop_llm.sh")
        if not stop_script.exists():
            logger.warning("LLM stop script not found: %s", stop_script)
            return

        def _worker() -> None:
            try:
                subprocess.run(
                    [str(stop_script)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                self._auto_start_attempted = False
                logger.info("LLM service stop script finished")
            except Exception as exc:
                logger.warning("Failed to stop LLM service: %s", exc)

        threading.Thread(target=_worker, name="LLMStop", daemon=True).start()

    def warm_up_async(self) -> None:
        """Start and prewarm the local LLM without blocking UI startup."""
        if not self.available or not self.enabled or not self.auto_start:
            return
        if not self._is_local_base_url():
            return
        if not self.start_script or not Path(self.start_script).exists():
            return

        with self._warmup_lock:
            if self._warmup_thread and self._warmup_thread.is_alive():
                return
            self._warmup_thread = threading.Thread(
                target=self._warm_up_worker,
                name="LLMWarmup",
                daemon=True,
            )
            self._warmup_thread.start()

    def classify(self, text: str) -> Optional[Dict[str, Optional[str]]]:
        text = (text or "").strip()
        if not self.enabled or not text:
            return None

        try:
            content = self._request_chat_completion(text)
        except Exception as exc:
            if self._try_auto_start_after_failure(exc):
                try:
                    content = self._request_chat_completion(text)
                except Exception as retry_exc:
                    logger.warning("LLM classify failed after auto-start: %s", retry_exc)
                    return self._fallback_from_text(text)
            else:
                logger.warning("LLM classify failed: %s", exc)
                return self._fallback_from_text(text)

        try:
            result = self._parse_json(content)
            return self._sanitize_result(result, text)
        except Exception as exc:
            logger.warning("LLM response parse failed: %s", exc)
            return self._fallback_from_text(text)

    def _try_auto_start_after_failure(self, exc: Exception) -> bool:
        if not self.auto_start:
            return False
        if not self._is_local_base_url():
            return False
        if not self.start_script or not Path(self.start_script).exists():
            return False
        if self._auto_start_attempted:
            return self._wait_until_ready(timeout_seconds=3.0)

        self._auto_start_attempted = True
        logger.warning("LLM service unavailable (%s), trying to start: %s", exc, self.start_script)
        try:
            subprocess.Popen(
                [self.start_script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception as start_exc:
            logger.warning("Failed to start LLM service: %s", start_exc)
            return False

        return self._wait_until_ready(timeout_seconds=8.0)

    def _warm_up_worker(self) -> None:
        try:
            if self._health_check(timeout_seconds=0.8):
                logger.info("LLM service is already ready")
                self._prewarm_prompt()
                return

            with self._warmup_lock:
                if self._auto_start_attempted:
                    return
                self._auto_start_attempted = True

            logger.info("Starting LLM service in background: %s", self.start_script)
            subprocess.Popen(
                [self.start_script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            if self._wait_until_ready(timeout_seconds=45.0):
                self._prewarm_prompt()
                self.enabled = True
        except Exception as exc:
            logger.warning("LLM warmup failed: %s", exc)

    def _health_check(self, timeout_seconds: float = 1.0) -> bool:
        try:
            with urllib.request.urlopen(self.base_url + "/health", timeout=timeout_seconds) as resp:
                return 200 <= resp.status < 500
        except Exception:
            return False

    def _prewarm_prompt(self) -> None:
        try:
            self._request_chat_completion("你是谁")
            logger.info("LLM prompt prewarm finished")
        except Exception as exc:
            logger.warning("LLM prompt prewarm failed: %s", exc)

    def _wait_until_ready(self, timeout_seconds: float = 8.0) -> bool:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            if self._health_check(timeout_seconds=1.0):
                logger.info("LLM service is ready")
                return True
            time.sleep(0.5)
        logger.warning("LLM service did not become ready in %.1fs", timeout_seconds)
        return False

    def _is_local_base_url(self) -> bool:
        return (
            self.base_url.startswith("http://127.0.0.1")
            or self.base_url.startswith("http://localhost")
            or self.base_url.startswith("http://0.0.0.0")
        )

    def _request_chat_completion(self, text: str) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": self.SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": False,
            "response_format": {"type": "json_object"},
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/v1/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            raise RuntimeError("HTTP %s: %s" % (exc.code, detail))

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("LLM response has no choices")

        message = choices[0].get("message") or {}
        content = str(message.get("content") or "").strip()
        if not content:
            raise RuntimeError("LLM response content is empty")
        logger.info("LLM raw response: %s", content)
        return content

    @staticmethod
    def _parse_json(content: str) -> Dict[str, Optional[str]]:
        content = (content or "").strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?", "", content, flags=re.IGNORECASE).strip()
            content = re.sub(r"```$", "", content).strip()

        match = re.search(r"\{.*\}", content, flags=re.S)
        if match:
            content = match.group(0)

        result = json.loads(content)
        if not isinstance(result, dict):
            raise ValueError("LLM JSON is not an object")
        return result

    @classmethod
    def _normalize_text(cls, text: str) -> str:
        text = (text or "").lower()
        return "".join(ch for ch in text if ch not in cls.REMOVE_CHARS)

    @classmethod
    def _fallback_from_text(cls, text: str) -> Optional[Dict[str, Optional[str]]]:
        normalized = cls._normalize_text(text)
        if not normalized:
            return None

        for intent, aliases, reply in cls.KEYWORD_INTENTS:
            for alias in aliases:
                if cls._normalize_text(alias) in normalized:
                    return {
                        "type": "command",
                        "intent": intent,
                        "reply": reply,
                    }

        if cls._normalize_text("你是谁") in normalized:
            return {
                "type": "chat",
                "intent": None,
                "reply": "我是离线语音助手",
            }

        return None

    def _sanitize_result(self, result: Dict[str, Optional[str]], text: str = "") -> Dict[str, Optional[str]]:
        fallback = self._fallback_from_text(text)
        if fallback and fallback.get("type") in ("command", "chat"):
            return fallback

        result_type = str(result.get("type") or "chat").strip().lower()
        if result_type not in ("command", "chat"):
            result_type = "chat"

        intent_value = result.get("intent")
        intent = str(intent_value).strip() if intent_value is not None else ""
        if not intent or intent.lower() == "null":
            intent = None

        if result_type == "chat":
            intent = None
        elif intent not in self.ALLOWED_INTENTS:
            logger.warning("LLM returned invalid intent: %s", intent)
            return {
                "type": "chat",
                "intent": None,
                "reply": "我没有理解这条指令",
            }
        else:
            result_type = "command"

        if intent is None and result_type == "command":
            logger.warning("LLM returned invalid intent: %s", intent)
            return {
                "type": "chat",
                "intent": None,
                "reply": "我没有理解这条指令",
            }

        reply = str(result.get("reply") or "").strip()
        if not reply:
            reply = "好的" if result_type == "command" else "我在"
        if len(reply) > 80:
            reply = reply[:80]

        return {
            "type": result_type,
            "intent": intent,
            "reply": reply,
        }
