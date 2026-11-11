from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication

from common.logger import get_logger
from config.settings import load_settings
from data.repository import Repository
from drivers.ai_sdk_wrapper import AISDKWrapper
from drivers.serial_driver import SerialDriver
from services.audio_io_service import AudioIOService
from services.auth_service import AuthService
from services.command_router import CommandRouter
from services.device_service import DeviceService
from services.face_service import FaceService
from services.fingerprint_service import FingerprintService
from services.hotspot_service import HotspotService
from services.llm_client import LLMClient
from services.remote_control_service import RemoteControlService
from services.sensor_service import SensorService
from services.speech_client import SpeechClient
from services.voice_service import VoiceService
from ui.home_page import HomePage


logger = get_logger("main")


def _cleanup_project_processes(project_root: Path) -> None:
    if os.name != "posix":
        return

    pids = _find_project_processes(project_root)
    if not pids:
        return

    logger.info("正在清理项目残留进程：%s", pids)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except Exception:
            logger.exception("发送 SIGTERM 失败：pid=%s", pid)

    time.sleep(0.4)
    for pid in pids:
        if not _pid_exists(pid):
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except Exception:
            logger.exception("发送 SIGKILL 失败：pid=%s", pid)


def _find_project_processes(project_root: Path):
    current_pid = os.getpid()
    try:
        output = subprocess.check_output(
            ["ps", "-eo", "pid=,args="],
            universal_newlines=True,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        logger.exception("读取进程列表失败")
        return []

    pids = []
    for line in output.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        try:
            pid = int(parts[0])
        except ValueError:
            continue
        args = parts[1]
        if pid == current_pid:
            continue
        if _is_project_process(pid, args, project_root):
            pids.append(pid)
    return pids


def _is_project_process(pid: int, args: str, project_root: Path) -> bool:
    normalized_args = args.replace("\\", "/")
    lower_args = normalized_args.lower()
    cwd_in_project = _process_cwd_in_project(pid, project_root)
    project_path = str(project_root).replace("\\", "/")

    if "run.py" in lower_args and ("python" in lower_args or cwd_in_project or project_path in normalized_args):
        return True

    first = lower_args.split(None, 1)[0]
    command_name = Path(first).name
    if command_name in ("arecord", "aplay", "paplay") and ("assets/audio" in lower_args or cwd_in_project):
        return True

    if "offline_llm" in lower_args and ("llama-server" in lower_args or "start_llm.sh" in lower_args):
        return True

    return False


def _process_cwd_in_project(pid: int, project_root: Path) -> bool:
    try:
        cwd = Path(os.readlink("/proc/%s/cwd" % pid)).resolve()
        return cwd == project_root.resolve()
    except Exception:
        return False


def _pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def main() -> None:
    project_root = Path(__file__).resolve().parent.parent
    settings = load_settings()
    logger.info("配置加载成功")

    repository = Repository(settings.database.path)

    serial_driver = SerialDriver(
        port=settings.serial.port,
        baudrate=settings.serial.baudrate,
        timeout=settings.serial.timeout,
        enabled=settings.serial.enabled,
    )
    serial_driver.connect()

    ai_sdk = AISDKWrapper(
        sdk_enabled=settings.face.sdk_enabled,
        sdk_library_path=settings.face.sdk_library_path,
    )

    device_service = DeviceService(repository, serial_driver)
    sensor_service = SensorService(
        mock=settings.sensor.mock,
        port=settings.serial.port,
        baudrate=settings.serial.baudrate,
        timeout=settings.serial.timeout,
        serial_driver=serial_driver,
        temperature_port=settings.sensor.temperature_port,
        temperature_baudrate=settings.sensor.temperature_baudrate,
        temperature_timeout=settings.sensor.temperature_timeout,
        temperature_protocol=settings.sensor.temperature_protocol,
        temperature_frame_header=settings.sensor.temperature_frame_header,
        temperature_frame_length=settings.sensor.temperature_frame_length,
        temperature_value_offset=settings.sensor.temperature_value_offset,
        temperature_value_length=settings.sensor.temperature_value_length,
        temperature_value_scale=settings.sensor.temperature_value_scale,
        temperature_value_signed=settings.sensor.temperature_value_signed,
        temperature_value_endian=settings.sensor.temperature_value_endian,
        temperature_checksum=settings.sensor.temperature_checksum,
    )

    audio_io = AudioIOService(
        capture_device=settings.voice.capture_device,
        playback_device=settings.voice.playback_device,
        sample_rate=settings.voice.sample_rate,
        channels=settings.voice.channels,
    )

    speech_client = SpeechClient(
        asr_backend=settings.voice.asr_backend,
        vosk_model_path=settings.voice.vosk_model_path,
        asr_min_confidence=settings.voice.asr_min_confidence,
        asr_base_url=settings.voice.asr_base_url,
        asr_api_key=settings.voice.asr_api_key,
        sherpa_onnx_asr_model_dir=settings.voice.sherpa_onnx_asr_model_dir,
        sherpa_onnx_asr_model_type=settings.voice.sherpa_onnx_asr_model_type,
        sherpa_onnx_asr_encoder=settings.voice.sherpa_onnx_asr_encoder,
        sherpa_onnx_asr_decoder=settings.voice.sherpa_onnx_asr_decoder,
        sherpa_onnx_asr_joiner=settings.voice.sherpa_onnx_asr_joiner,
        sherpa_onnx_asr_tokens=settings.voice.sherpa_onnx_asr_tokens,
        sherpa_onnx_asr_num_threads=settings.voice.sherpa_onnx_asr_num_threads,
        sherpa_onnx_asr_provider=settings.voice.sherpa_onnx_asr_provider,
        sherpa_onnx_asr_feature_dim=settings.voice.sherpa_onnx_asr_feature_dim,
        tts_backend=settings.voice.tts_backend,
        tts_voice=settings.voice.tts_voice,
        tts_speed=settings.voice.tts_speed,
        tts_base_url=settings.voice.tts_base_url,
        tts_api_key=settings.voice.tts_api_key,
        sherpa_onnx_model_dir=settings.voice.sherpa_onnx_model_dir,
        sherpa_onnx_model=settings.voice.sherpa_onnx_model,
        sherpa_onnx_num_threads=settings.voice.sherpa_onnx_num_threads,
        sherpa_onnx_speed=settings.voice.sherpa_onnx_speed,
        sherpa_onnx_speaker_id=settings.voice.sherpa_onnx_speaker_id,
        sherpa_onnx_cache_dir=settings.voice.sherpa_onnx_cache_dir,
    )
    speech_client.warm_up_asr_async()

    llm_client = LLMClient(
        enabled=settings.voice.llm_enabled,
        base_url=settings.voice.llm_base_url,
        model=settings.voice.llm_model,
        timeout_seconds=settings.voice.llm_timeout_seconds,
        max_tokens=settings.voice.llm_max_tokens,
        temperature=settings.voice.llm_temperature,
        auto_start=settings.voice.llm_auto_start,
        start_script=settings.voice.llm_start_script,
    )

    command_router = CommandRouter(device_service=device_service, llm_client=llm_client)
    hotspot_service = HotspotService(
        interface=settings.hotspot.interface,
        ssid=settings.hotspot.ssid,
        password=settings.hotspot.password,
        connection_name=settings.hotspot.connection_name,
        hotspot_ip=settings.hotspot.ip,
        start_script=settings.hotspot.start_script,
        start_timeout_seconds=settings.hotspot.start_timeout_seconds,
    )
    if settings.hotspot.enabled and settings.hotspot.auto_start:
        hotspot_service.start_async()

    voice_service = VoiceService(
        enabled=settings.voice.enabled,
        audio_io=audio_io,
        speech_client=speech_client,
        command_router=command_router,
        wake_enabled=settings.voice.wake_enabled,
        wake_words=settings.voice.wake_words,
        wake_record_seconds=settings.voice.wake_record_seconds,
        command_record_seconds=settings.voice.command_record_seconds,
        listen_timeout_seconds=settings.voice.listen_timeout_seconds,
        input_wav=settings.voice.input_wav,
        wake_wav=settings.voice.wake_wav,
        mono_wav=settings.voice.mono_wav,
        reply_wav=settings.voice.reply_wav,
        manual_trigger_first=settings.voice.manual_trigger_first,
    )

    face_service = FaceService(repository, ai_sdk, settings.face.similarity_threshold)
    auth_service = AuthService(
        repository=repository,
        face_service=face_service,
        device_service=device_service,
        voice_service=voice_service,
    )
    fingerprint_service = FingerprintService(
        repository=repository,
        enabled=settings.fingerprint.enabled,
        port=settings.fingerprint.port,
        baudrate=settings.fingerprint.baudrate,
        start_id=settings.fingerprint.start_id,
        end_id=settings.fingerprint.end_id,
    )

    app = QApplication(sys.argv)
    page = HomePage(
        device_service=device_service,
        sensor_service=sensor_service,
        auth_service=auth_service,
        fingerprint_service=fingerprint_service,
        face_service=face_service,
        voice_service=voice_service,
        hotspot_service=hotspot_service,
    )

    ui_executor = getattr(page, "run_on_ui_thread", None)
    command_router.set_home_page(page, ui_executor=ui_executor)

    remote_service = RemoteControlService(
        enabled=settings.remote.enabled,
        host=settings.remote.host,
        port=settings.remote.port,
        auth_token=settings.remote.auth_token,
        allow_cors=settings.remote.allow_cors,
        project_root=project_root,
        device_service=device_service,
        sensor_service=sensor_service,
        voice_service=voice_service,
        llm_client=llm_client,
        hotspot_service=hotspot_service,
        home_page=page,
        ui_executor=ui_executor,
    )

    status_signal = getattr(page, "voice_status_signal", None)
    log_signal = getattr(page, "voice_log_signal", None)
    voice_service.set_event_hooks(
        state_callback=getattr(status_signal, "emit", None),
        log_callback=getattr(log_signal, "emit", None),
    )

    app.aboutToQuit.connect(voice_service.stop)
    app.aboutToQuit.connect(remote_service.stop)

    shutting_down = {"value": False}

    def request_shutdown(signum=None, frame=None) -> None:
        if shutting_down["value"]:
            logger.warning("重复收到退出信号，直接结束 Qt 事件循环")
            app.exit(130)
            return

        shutting_down["value"] = True
        logger.info("收到退出信号，正在关闭语音服务")
        try:
            voice_service.stop()
        except Exception:
            logger.exception("关闭语音服务失败")
        app.quit()

    def request_shutdown_from_voice() -> None:
        logger.info("收到语音关闭程序指令")
        if callable(ui_executor):
            ui_executor(lambda: request_shutdown(signal.SIGTERM, None))
        else:
            request_shutdown(signal.SIGTERM, None)

    command_router.set_shutdown_callback(request_shutdown_from_voice)

    signal.signal(signal.SIGINT, request_shutdown)
    signal.signal(signal.SIGTERM, request_shutdown)
    signal_timer = QTimer()
    signal_timer.timeout.connect(lambda: None)
    signal_timer.start(200)

    page.show()
    remote_service.start()
    voice_service.start()

    exit_code = 0
    try:
        exit_code = app.exec_()
    except KeyboardInterrupt:
        request_shutdown(signal.SIGINT, None)
        exit_code = 130
    finally:
        signal_timer.stop()
        remote_service.stop()
        voice_service.stop()
        serial_driver.disconnect()
        _cleanup_project_processes(project_root)

    sys.exit(exit_code)
