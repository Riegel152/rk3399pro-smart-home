from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

import yaml


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_FILE = BASE_DIR / "config" / "config.yaml"
CONFIG_ENV_VAR = "SMART_HOME_CONFIG"


@dataclass
class AppConfig:
    name: str
    debug: bool


@dataclass
class CameraConfig:
    index: int
    width: int
    height: int


@dataclass
class SerialConfig:
    enabled: bool
    port: str
    baudrate: int
    timeout: float


@dataclass
class VoiceConfig:
    enabled: bool = True
    mode: str = "offline_dual"

    capture_device: str = "default"
    playback_device: str = "default"
    sample_rate: int = 16000
    channels: int = 1

    manual_trigger_first: bool = True
    wake_enabled: bool = True
    wake_words: List[str] = field(default_factory=lambda: ["你好小智"])
    wake_record_seconds: int = 2
    command_record_seconds: int = 4
    listen_timeout_seconds: int = 30

    asr_backend: str = "vosk"
    vosk_model_path: str = ""
    asr_min_confidence: float = 0.0
    asr_base_url: str = ""
    asr_api_key: str = ""
    sherpa_onnx_asr_model_dir: str = "/home/nle/offline_asr/models/sherpa-onnx-streaming-paraformer-bilingual-zh-en"
    sherpa_onnx_asr_model_type: str = "online_paraformer"
    sherpa_onnx_asr_encoder: str = ""
    sherpa_onnx_asr_decoder: str = ""
    sherpa_onnx_asr_joiner: str = ""
    sherpa_onnx_asr_tokens: str = ""
    sherpa_onnx_asr_num_threads: int = 4
    sherpa_onnx_asr_provider: str = "cpu"
    sherpa_onnx_asr_feature_dim: int = 80

    llm_enabled: bool = False
    llm_base_url: str = "http://127.0.0.1:8080"
    llm_model: str = "qwen2.5-0.5b-instruct"
    llm_timeout_seconds: float = 20.0
    llm_max_tokens: int = 80
    llm_temperature: float = 0.2
    llm_auto_start: bool = True
    llm_start_script: str = "/home/nle/offline_llm/start_llm.sh"

    tts_backend: str = "espeak-ng"
    tts_voice: str = "zh"
    tts_speed: int = 150
    tts_base_url: str = ""
    tts_api_key: str = ""
    sherpa_onnx_model_dir: str = "/home/nle/offline_tts/models/vits-melo-tts-zh_en"
    sherpa_onnx_model: str = ""
    sherpa_onnx_num_threads: int = 4
    sherpa_onnx_speed: float = 1.0
    sherpa_onnx_speaker_id: int = 0
    sherpa_onnx_cache_dir: str = "assets/audio/tts_cache"

    input_wav: str = "assets/audio/input.wav"
    wake_wav: str = "assets/audio/wake.wav"
    mono_wav: str = "assets/audio/input_mono.wav"
    reply_wav: str = "assets/audio/reply.wav"


@dataclass
class FaceConfig:
    sdk_enabled: bool
    similarity_threshold: float
    sdk_library_path: str


@dataclass
class SensorConfig:
    mock: bool
    low_light_threshold: int
    high_temp_threshold: float
    temperature_port: str = ""
    temperature_baudrate: int = 9600
    temperature_timeout: float = 0.2
    temperature_protocol: str = "pending"
    temperature_frame_header: str = ""
    temperature_frame_length: int = 0
    temperature_value_offset: int = 0
    temperature_value_length: int = 2
    temperature_value_scale: float = 0.1
    temperature_value_signed: bool = False
    temperature_value_endian: str = "big"
    temperature_checksum: str = "none"


@dataclass
class DatabaseConfig:
    path: str


@dataclass
class FingerprintConfig:
    enabled: bool
    port: str
    baudrate: int
    start_id: int
    end_id: int


@dataclass
class RemoteConfig:
    enabled: bool = True
    host: str = "0.0.0.0"
    port: int = 8000
    auth_token: str = "nle"
    allow_cors: bool = False


@dataclass
class HotspotConfig:
    enabled: bool = True
    auto_start: bool = True
    interface: str = "wlan0"
    ssid: str = "SmartHome"
    password: str = "12345678"
    connection_name: str = "SmartHomeHotspot"
    ip: str = "10.42.0.1"
    start_script: str = "/usr/local/bin/start_smart_home_hotspot"
    start_timeout_seconds: float = 20.0


@dataclass
class Settings:
    app: AppConfig
    camera: CameraConfig
    serial: SerialConfig
    voice: VoiceConfig
    face: FaceConfig
    sensor: SensorConfig
    database: DatabaseConfig
    fingerprint: FingerprintConfig
    remote: RemoteConfig
    hotspot: HotspotConfig


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError("Config file not found: %s" % path)
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_settings() -> Settings:
    configured = os.environ.get(CONFIG_ENV_VAR, "").strip()
    if configured:
        config_path = Path(configured).expanduser()
    else:
        config_path = DEFAULT_CONFIG_FILE
    if not config_path.is_absolute():
        config_path = BASE_DIR / config_path
    raw = _load_yaml(config_path)
    return Settings(
        app=AppConfig(**raw["app"]),
        camera=CameraConfig(**raw["camera"]),
        serial=SerialConfig(**raw["serial"]),
        voice=VoiceConfig(**raw.get("voice", {})),
        face=FaceConfig(**raw["face"]),
        sensor=SensorConfig(**raw["sensor"]),
        database=DatabaseConfig(**raw["database"]),
        fingerprint=FingerprintConfig(**raw["fingerprint"]),
        remote=RemoteConfig(**raw.get("remote", {})),
        hotspot=HotspotConfig(**raw.get("hotspot", {})),
    )
