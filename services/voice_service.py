from __future__ import annotations

import threading
import time
import subprocess
from pathlib import Path
from typing import Callable, Iterable, Optional

from common.logger import get_logger


logger = get_logger("voice_service")


class VoiceService:
    REMOVE_CHARS = set(" \t\r\n,，。.!！?？;；:：、\"'“”‘’（）()[]{}<>《》【】/\\|_-+=~`·")
    STATE_LABELS = {
        "idle": "待命",
        "listening": "录音中",
        "recognizing": "识别中",
        "executing": "执行中",
        "speaking": "播报中",
        "error": "异常",
    }

    def __init__(
        self,
        enabled: bool,
        audio_io,
        speech_client,
        command_router,
        wake_enabled: bool = True,
        wake_words: Optional[Iterable[str]] = None,
        wake_record_seconds: int = 2,
        command_record_seconds: int = 4,
        listen_timeout_seconds: int = 8,
        input_wav: str = "assets/audio/input.wav",
        wake_wav: str = "assets/audio/wake.wav",
        mono_wav: str = "assets/audio/input_mono.wav",
        reply_wav: str = "assets/audio/reply.wav",
        manual_trigger_first: bool = True,
    ) -> None:
        self.enabled = enabled
        self.audio_io = audio_io
        self.speech_client = speech_client
        self.command_router = command_router
        self.wake_enabled = wake_enabled
        self.wake_words = list(wake_words or ["你好小智"])
        self.wake_record_seconds = max(1, int(wake_record_seconds or 2))
        self.command_record_seconds = max(1, int(command_record_seconds or 4))
        self.listen_timeout_seconds = max(1, int(listen_timeout_seconds or 8))
        self.input_wav = input_wav
        self.wake_wav = wake_wav
        self.mono_wav = mono_wav
        self.reply_wav = reply_wav
        self.manual_trigger_first = manual_trigger_first

        self._activity_lock = threading.RLock()
        self._manual_gate = threading.Lock()
        self._state_lock = threading.RLock()
        self._stop_event = threading.Event()
        self._hotword_thread = None
        self._state = "idle"
        self._state_detail = ""
        self._last_text = ""
        self._last_reply = ""
        self._last_error = ""
        self._manual_pending = False
        self._state_callback = None
        self._log_callback = None
        self._wake_fragments = []
        self._wake_fragment_window_seconds = max(6.0, float(self.wake_record_seconds) * 3.0)

    def set_event_hooks(
        self,
        state_callback: Optional[Callable[[str], None]] = None,
        log_callback: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._state_callback = state_callback
        self._log_callback = log_callback
        self._emit_state()

    def start(self) -> None:
        if not self.enabled:
            self._log("语音服务未启用")
            return
        if not self.wake_enabled:
            self._log("热词监听未启用，仅保留手动语音触发")
            return
        if self._hotword_thread and self._hotword_thread.is_alive():
            return

        self._stop_event.clear()
        self._wake_fragments.clear()
        self._hotword_thread = threading.Thread(
            target=self._hotword_loop,
            name="VoiceHotwordListener",
            daemon=True,
        )
        self._hotword_thread.start()
        self._log("热词监听已启动：%s" % " / ".join(self.wake_words))

    def stop(self) -> None:
        self._stop_event.set()
        stop_recording = getattr(self.audio_io, "stop_recording", None)
        if callable(stop_recording):
            stop_recording()
        stop_playback = getattr(self.audio_io, "stop_playback", None)
        if callable(stop_playback):
            stop_playback()
        thread = self._hotword_thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=5.0)
        self._set_state("idle", "stopped")

    def trigger_once(self) -> None:
        if not self.enabled:
            self._log("语音服务未启用")
            return

        if not self._manual_gate.acquire(blocking=False):
            self._log("已有手动语音触发在等待，忽略重复点击")
            return

        self._manual_pending = True
        try:
            with self._activity_lock:
                self._run_command_session_locked("manual")
        except Exception as exc:
            self._last_error = str(exc)
            self._set_state("error", str(exc))
            logger.exception("Manual voice session failed")
            self._log("语音流程失败：%s" % exc)
        finally:
            self._manual_pending = False
            self._set_state("idle", "")
            self._manual_gate.release()

    def speak_async(self, text: str) -> threading.Thread:
        thread = threading.Thread(target=self.speak, args=(text,), daemon=True)
        thread.start()
        return thread

    def speak(self, text: str) -> bool:
        text = (text or "").strip()
        if not text or self._stop_event.is_set():
            return False

        with self._activity_lock:
            if self._stop_event.is_set():
                return False
            try:
                self._set_state("speaking", text)
                wav_path = self.speech_client.synthesize(text, self.reply_wav)
                if not wav_path:
                    self._log("TTS 未生成音频，仅返回文本：%s" % text)
                    return False

                if self._stop_event.is_set():
                    return False
                self.audio_io.play_wav(wav_path)
                self._last_reply = text
                self._log("语音播报完成：%s" % text)
                return True
            except Exception as exc:
                self._last_error = str(exc)
                self._set_state("error", str(exc))
                logger.exception("speak failed")
                self._log("语音播报失败：%s" % exc)
                return False
            finally:
                self._set_state("idle", "")

    def status_text(self) -> str:
        with self._state_lock:
            label = self.STATE_LABELS.get(self._state, self._state)
            detail = self._state_detail
            last_text = self._last_text

        if detail:
            return "语音状态：%s（%s）" % (label, detail)
        if last_text:
            return "语音状态：%s；上次识别：%s" % (label, last_text)
        return "语音状态：%s" % label

    def snapshot(self) -> dict:
        with self._state_lock:
            return {
                "state": self._state,
                "detail": self._state_detail,
                "last_text": self._last_text,
                "last_reply": self._last_reply,
                "last_error": self._last_error,
            }

    def _hotword_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._manual_pending:
                time.sleep(0.1)
                continue

            acquired = self._activity_lock.acquire(blocking=False)
            if not acquired:
                time.sleep(0.2)
                continue

            try:
                self._set_state("listening", "等待唤醒词")
                wake_text = self._capture_and_transcribe(
                    wav_path=self.wake_wav,
                    seconds=self.wake_record_seconds,
                    grammar=self._wake_grammar(),
                )
                if self._matches_wake_word(wake_text):
                    self._wake_fragments.clear()
                    self._log("检测到唤醒词：%s" % wake_text)
                    self.speak("我在，请说指令")
                    if not self._stop_event.is_set():
                        self._run_continuous_command_session_locked("hotword")
                else:
                    self._set_state("idle", "")
            except Exception as exc:
                if self._stop_event.is_set():
                    logger.info("Hotword listener stopped")
                    break
                self._last_error = str(exc)
                self._set_state("error", str(exc))
                logger.exception("Hotword listener failed")
                self._log("热词监听失败：%s" % exc)
                time.sleep(1.0)
            finally:
                self._activity_lock.release()

            time.sleep(0.2)

    def _run_continuous_command_session_locked(self, trigger_source: str) -> None:
        deadline = time.monotonic() + self.listen_timeout_seconds
        first_round = True

        while not self._stop_event.is_set():
            if time.monotonic() > deadline and not first_round:
                self._log("命令窗口超时，返回热词监听")
                self._set_state("idle", "")
                return

            try:
                handled = self._run_command_session_locked(
                    trigger_source,
                    speak_on_empty=first_round,
                )
            except subprocess.CalledProcessError:
                if self._stop_event.is_set():
                    return
                raise
            first_round = False

            if handled:
                deadline = time.monotonic() + self.listen_timeout_seconds
                self._log("已保持唤醒，%s 秒内可继续直接说指令" % self.listen_timeout_seconds)
            elif time.monotonic() > deadline:
                self._log("未继续收到有效命令，返回热词监听")
                self._set_state("idle", "")
                return
            else:
                time.sleep(0.2)

    def _run_command_session_locked(self, trigger_source: str, speak_on_empty: bool = True) -> bool:
        self._set_state("listening", "命令窗口：%s" % trigger_source)
        text = self._capture_and_transcribe(
            wav_path=self.input_wav,
            seconds=self.command_record_seconds,
            grammar=self._command_grammar(),
        )
        self._last_text = text

        if not text:
            if self._stop_event.is_set():
                return False
            self._log("未识别到有效语音命令")
            if speak_on_empty:
                self.speak("我没有听清，请再说一遍")
            return False

        self._set_state("executing", text)
        reply = self.command_router.route(text)
        shutdown_requested = False
        pop_shutdown_requested = getattr(self.command_router, "pop_shutdown_requested", None)
        if callable(pop_shutdown_requested):
            shutdown_requested = bool(pop_shutdown_requested())

        self._last_reply = reply
        self._log("命令识别：%s -> %s" % (text, reply))
        self.speak(reply)
        if shutdown_requested:
            self._stop_event.set()
            self._log("收到关闭程序语音指令，正在退出")
            perform_shutdown = getattr(self.command_router, "perform_shutdown", None)
            if callable(perform_shutdown):
                perform_shutdown()
            else:
                self._stop_event.set()
        return True

    def _capture_and_transcribe(self, wav_path: str, seconds: int, grammar=None) -> str:
        if self._stop_event.is_set():
            return ""
        try:
            self.audio_io.record_wav(wav_path, seconds)
            if self._stop_event.is_set():
                return ""
            self._set_state("recognizing", Path(wav_path).name)
            mono_path = self.audio_io.stereo_to_mono_16k(wav_path, self.mono_wav)
            text = self.speech_client.transcribe(mono_path, grammar=grammar).strip()
            logger.info("ASR result: %s", text)
            return text
        except subprocess.CalledProcessError:
            if self._stop_event.is_set():
                logger.info("Recording stopped while shutting down")
                return ""
            raise
        finally:
            self._cleanup_files(wav_path, self.mono_wav)

    def _command_grammar(self):
        phrases = getattr(self.command_router, "recognition_phrases", None)
        if callable(phrases):
            return phrases()
        return None

    def _wake_grammar(self):
        phrases = []
        for word in self.wake_words:
            phrase = str(word or "").strip()
            if phrase and phrase not in phrases:
                phrases.append(phrase)

            normalized = self._normalize_text(phrase)
            for candidate in self._wake_variants(normalized):
                if candidate and candidate not in phrases:
                    phrases.append(candidate)
        return phrases

    def _matches_wake_word(self, text: str) -> bool:
        normalized_text = self._normalize_text(text)
        combined_text = self._remember_wake_fragment(normalized_text)
        if not combined_text:
            return False

        for word in self.wake_words:
            normalized_word = self._normalize_text(word)
            if normalized_word in normalized_text or normalized_word in combined_text:
                return True
            if len(normalized_word) >= 4 and (
                normalized_word[:3] in normalized_text
                or normalized_word[:3] in combined_text
                or normalized_word[-2:] in normalized_text
                or normalized_word[-2:] in combined_text
            ):
                return True
            if normalized_word == "你好小智" and "你好" in combined_text and "智" in combined_text:
                return True
        return False

    def _remember_wake_fragment(self, normalized_text: str) -> str:
        now = time.monotonic()
        cutoff = now - self._wake_fragment_window_seconds
        self._wake_fragments = [
            (ts, fragment)
            for ts, fragment in self._wake_fragments
            if ts >= cutoff and fragment
        ]

        if normalized_text:
            self._wake_fragments.append((now, normalized_text))

        return "".join(fragment for _, fragment in self._wake_fragments)

    @staticmethod
    def _wake_variants(normalized_word: str):
        if normalized_word == "你好小智":
            return ("你好小", "好小智", "小智", "你好")
        if len(normalized_word) >= 4:
            return (normalized_word[:3], normalized_word[-2:])
        return ()

    @staticmethod
    def _normalize_text(text: str) -> str:
        text = (text or "").lower()
        return "".join(ch for ch in text if ch not in VoiceService.REMOVE_CHARS)

    def _set_state(self, state: str, detail: str = "") -> None:
        with self._state_lock:
            self._state = state
            self._state_detail = detail
        logger.info("Voice state: %s %s", state, detail)
        self._emit_state()

    def _emit_state(self) -> None:
        if not callable(self._state_callback):
            return
        try:
            self._state_callback(self.status_text())
        except Exception:
            logger.exception("voice state callback failed")

    def _log(self, message: str) -> None:
        logger.info(message)
        if callable(self._log_callback):
            try:
                self._log_callback(message)
            except Exception:
                logger.exception("voice log callback failed")

    @staticmethod
    def _cleanup_files(*paths: str) -> None:
        for path in paths:
            try:
                Path(path).unlink()
            except FileNotFoundError:
                pass
            except Exception:
                logger.exception("Failed to delete temp audio file: %s", path)
