from __future__ import annotations

import hashlib
import difflib
import json
import math
import os
import site
import shutil
import subprocess
import struct
import sys
import threading
import wave
from pathlib import Path
from typing import Iterable, Optional

from common.logger import get_logger

try:
    import requests
except ImportError:  # pragma: no cover - cloud backend is optional
    requests = None


def _ensure_vosk_search_paths() -> None:
    """Allow root-started Jupyter apps to find Vosk installed for the nle user."""
    version_dir = "python%d.%d" % (sys.version_info.major, sys.version_info.minor)
    candidates = []

    env_path = os.environ.get("VOSK_PYTHONPATH", "")
    if env_path:
        candidates.extend(item for item in env_path.split(os.pathsep) if item)

    try:
        user_site = site.getusersitepackages()
        if user_site:
            candidates.append(user_site)
    except Exception:
        pass

    home_candidates = [Path.home(), Path("/home/nle")]
    try:
        home_candidates.extend(path for path in Path("/home").iterdir() if path.is_dir())
    except Exception:
        pass

    for home in home_candidates:
        candidates.append(str(home / ".local" / "lib" / version_dir / "site-packages"))

    for path in candidates:
        if path and path not in sys.path and Path(path).exists():
            sys.path.insert(0, path)


_ensure_vosk_search_paths()

try:
    from vosk import KaldiRecognizer, Model
except ImportError:  # pragma: no cover - the board provides this package
    KaldiRecognizer = None
    Model = None


logger = get_logger("speech_client")


class SpeechClient:
    def __init__(
        self,
        asr_backend: str = "vosk",
        vosk_model_path: str = "",
        asr_min_confidence: float = 0.0,
        asr_base_url: str = "",
        asr_api_key: str = "",
        sherpa_onnx_asr_model_dir: str = "/home/nle/offline_asr/models/sherpa-onnx-streaming-paraformer-bilingual-zh-en",
        sherpa_onnx_asr_model_type: str = "online_paraformer",
        sherpa_onnx_asr_encoder: str = "",
        sherpa_onnx_asr_decoder: str = "",
        sherpa_onnx_asr_joiner: str = "",
        sherpa_onnx_asr_tokens: str = "",
        sherpa_onnx_asr_num_threads: int = 4,
        sherpa_onnx_asr_provider: str = "cpu",
        sherpa_onnx_asr_feature_dim: int = 80,
        tts_backend: str = "espeak-ng",
        tts_voice: str = "zh",
        tts_speed: int = 150,
        tts_base_url: str = "",
        tts_api_key: str = "",
        sherpa_onnx_model_dir: str = "/home/nle/offline_tts/models/vits-melo-tts-zh_en",
        sherpa_onnx_model: str = "",
        sherpa_onnx_num_threads: int = 4,
        sherpa_onnx_speed: float = 1.0,
        sherpa_onnx_speaker_id: int = 0,
        sherpa_onnx_cache_dir: str = "assets/audio/tts_cache",
    ) -> None:
        self.asr_backend = (asr_backend or "vosk").strip().lower()
        self.vosk_model_path = (vosk_model_path or "").strip()
        self.asr_min_confidence = float(asr_min_confidence or 0.0)
        self.asr_base_url = (asr_base_url or "").strip()
        self.asr_api_key = (asr_api_key or "").strip()
        self.sherpa_onnx_asr_model_dir = (sherpa_onnx_asr_model_dir or "").strip()
        self.sherpa_onnx_asr_model_type = (sherpa_onnx_asr_model_type or "online_paraformer").strip().lower()
        self.sherpa_onnx_asr_encoder = (sherpa_onnx_asr_encoder or "").strip()
        self.sherpa_onnx_asr_decoder = (sherpa_onnx_asr_decoder or "").strip()
        self.sherpa_onnx_asr_joiner = (sherpa_onnx_asr_joiner or "").strip()
        self.sherpa_onnx_asr_tokens = (sherpa_onnx_asr_tokens or "").strip()
        self.sherpa_onnx_asr_num_threads = int(sherpa_onnx_asr_num_threads or 4)
        self.sherpa_onnx_asr_provider = (sherpa_onnx_asr_provider or "cpu").strip()
        self.sherpa_onnx_asr_feature_dim = int(sherpa_onnx_asr_feature_dim or 80)

        self.tts_backend = (tts_backend or "espeak-ng").strip().lower()
        self.tts_voice = (tts_voice or "").strip()
        self.tts_speed = int(tts_speed or 150)
        self.tts_base_url = (tts_base_url or "").strip()
        self.tts_api_key = (tts_api_key or "").strip()
        self.sherpa_onnx_model_dir = (sherpa_onnx_model_dir or "").strip()
        self.sherpa_onnx_model = (sherpa_onnx_model or "").strip()
        self.sherpa_onnx_num_threads = int(sherpa_onnx_num_threads or 4)
        self.sherpa_onnx_speed = float(sherpa_onnx_speed or 1.0)
        self.sherpa_onnx_speaker_id = int(sherpa_onnx_speaker_id or 0)
        self.sherpa_onnx_cache_dir = (sherpa_onnx_cache_dir or "assets/audio/tts_cache").strip()

        self._vosk_model = None
        self._sherpa_asr = None
        self._sherpa_asr_lock = threading.Lock()
        self._sherpa_tts = None

    def warm_up_asr_async(self) -> None:
        if self.asr_backend not in ("sherpa-onnx", "sherpa_onnx", "sherpa"):
            return

        def _worker() -> None:
            try:
                self._load_sherpa_onnx_asr()
                logger.info("sherpa-onnx ASR warmup finished")
            except Exception as exc:
                logger.warning("sherpa-onnx ASR warmup failed: %s", exc)

        threading.Thread(target=_worker, name="SherpaAsrWarmup", daemon=True).start()

    def transcribe(self, wav_path: str, grammar: Optional[Iterable[str]] = None) -> str:
        if self.asr_backend == "vosk":
            return self._transcribe_vosk(wav_path, grammar=grammar)
        if self.asr_backend in ("sherpa-onnx", "sherpa_onnx", "sherpa"):
            try:
                text = self._transcribe_sherpa_onnx(wav_path)
                return self._apply_grammar_bias(text, grammar)
            except Exception as exc:
                logger.warning("sherpa-onnx ASR failed, retrying Vosk: %s", exc)
                return self._transcribe_vosk(wav_path, grammar=grammar)
        if self.asr_backend == "cloud":
            return self._transcribe_cloud(wav_path)
        if self.asr_backend in ("", "disabled", "none"):
            logger.warning("ASR backend is disabled; no mock text will be returned")
            return ""
        raise ValueError("Unsupported ASR backend: %s" % self.asr_backend)

    def synthesize(self, text: str, out_path: str) -> str:
        text = (text or "").strip()
        if not text:
            return ""

        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        if self.tts_backend in ("tone", "prompt-tone", "beep"):
            return self._synthesize_prompt_tone(text, out_path)
        if self.tts_backend in ("sherpa-onnx", "sherpa_onnx", "sherpa"):
            try:
                return self._synthesize_sherpa_onnx(text, out_path)
            except Exception as exc:
                logger.warning("sherpa-onnx TTS failed, retrying espeak-ng: %s", exc)
                return self._synthesize_espeak(text, out_path)
        if self.tts_backend in ("espeak-ng", "espeak", "local"):
            return self._synthesize_espeak(text, out_path)
        if self.tts_backend == "cloud":
            return self._synthesize_cloud(text, out_path)
        if self.tts_backend in ("", "disabled", "none"):
            logger.info("TTS backend is disabled; reply text only: %s", text)
            return ""
        raise ValueError("Unsupported TTS backend: %s" % self.tts_backend)

    def _load_vosk_model(self):
        if self._vosk_model is not None:
            return self._vosk_model

        if Model is None or KaldiRecognizer is None:
            raise ImportError("vosk is not installed; install it before using local ASR")
        if not self.vosk_model_path:
            raise ValueError("vosk_model_path is empty")
        if not Path(self.vosk_model_path).exists():
            raise FileNotFoundError("Vosk model not found: %s" % self.vosk_model_path)

        logger.info("Loading Vosk model: %s", self.vosk_model_path)
        self._vosk_model = Model(self.vosk_model_path)
        return self._vosk_model

    def _transcribe_vosk(self, wav_path: str, grammar: Optional[Iterable[str]] = None) -> str:
        model = self._load_vosk_model()
        with wave.open(wav_path, "rb") as wf:
            if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
                raise ValueError("Vosk needs mono 16-bit PCM WAV: %s" % wav_path)

            grammar_json = self._grammar_json(grammar)
            if grammar_json:
                recognizer = KaldiRecognizer(model, wf.getframerate(), grammar_json)
            else:
                recognizer = KaldiRecognizer(model, wf.getframerate())
            recognizer.SetWords(True)

            while True:
                data = wf.readframes(4000)
                if not data:
                    break
                recognizer.AcceptWaveform(data)

        result = json.loads(recognizer.FinalResult() or "{}")
        text = self._extract_text(result)
        logger.info("Vosk result: %s", result)
        return text

    @staticmethod
    def _grammar_json(grammar: Optional[Iterable[str]]) -> str:
        if not grammar:
            return ""
        phrases = []
        for item in grammar:
            phrase = str(item or "").strip()
            if phrase and phrase not in phrases:
                phrases.append(SpeechClient._prepare_grammar_phrase(phrase))
        if not phrases:
            return ""
        return json.dumps(phrases, ensure_ascii=False)

    @staticmethod
    def _prepare_grammar_phrase(phrase: str) -> str:
        if " " in phrase:
            return phrase
        if any("\u4e00" <= ch <= "\u9fff" for ch in phrase):
            return " ".join(phrase)
        return phrase

    def _extract_text(self, result: dict) -> str:
        text = str(result.get("text") or "").strip()
        if not text:
            return ""

        items = result.get("result") or []
        confidences = [
            float(item.get("conf", 0.0))
            for item in items
            if isinstance(item, dict) and "conf" in item
        ]
        if confidences:
            avg_confidence = sum(confidences) / len(confidences)
            if avg_confidence < self.asr_min_confidence:
                logger.info(
                    "ASR confidence %.2f below threshold %.2f",
                    avg_confidence,
                    self.asr_min_confidence,
                )
                return ""
        return text

    def _transcribe_cloud(self, wav_path: str) -> str:
        if not self.asr_base_url:
            raise ValueError("Cloud ASR is enabled but asr_base_url is empty")
        if requests is None:
            raise ImportError("requests is not installed")

        with open(wav_path, "rb") as f:
            headers = {}
            if self.asr_api_key:
                headers["Authorization"] = "Bearer %s" % self.asr_api_key
            resp = requests.post(
                self.asr_base_url,
                files={"file": f},
                headers=headers,
                timeout=20,
            )
        resp.raise_for_status()
        data = resp.json()
        return str(data.get("text") or "").strip()

    def _transcribe_sherpa_onnx(self, wav_path: str) -> str:
        recognizer = self._load_sherpa_onnx_asr()
        sample_rate, samples = self._read_wav_float32(wav_path)

        stream = recognizer.create_stream()
        stream.accept_waveform(sample_rate, samples)
        stream.input_finished()
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)

        text = str(recognizer.get_result(stream) or "").strip()
        logger.info("sherpa-onnx ASR result: %s", text)
        return text

    @classmethod
    def _apply_grammar_bias(cls, text: str, grammar: Optional[Iterable[str]]) -> str:
        text = (text or "").strip()
        if not text or not grammar:
            return text

        normalized_text = cls._normalize_for_match(text)
        if not normalized_text:
            return text

        best_phrase = ""
        best_score = 0.0
        for item in grammar:
            phrase = str(item or "").strip()
            normalized_phrase = cls._normalize_for_match(phrase)
            if not normalized_phrase:
                continue

            if normalized_text == normalized_phrase:
                return phrase
            if len(normalized_text) >= 3 and normalized_text in normalized_phrase:
                return phrase
            if len(normalized_phrase) >= 3 and normalized_phrase in normalized_text:
                return phrase

            score = difflib.SequenceMatcher(None, normalized_text, normalized_phrase).ratio()
            if score > best_score:
                best_score = score
                best_phrase = phrase

        if best_phrase and best_score >= 0.74:
            logger.info("ASR grammar bias: %s -> %s (score=%.2f)", text, best_phrase, best_score)
            return best_phrase
        return text

    @staticmethod
    def _normalize_for_match(text: str) -> str:
        remove_chars = " \t\r\n,，。.!！?？;；:：、\"'“”‘’（）()[]{}<>《》【】/\\|_-+=~`·"
        return "".join(ch for ch in (text or "").lower() if ch not in remove_chars)

    def _load_sherpa_onnx_asr(self):
        if self._sherpa_asr is not None:
            return self._sherpa_asr

        with self._sherpa_asr_lock:
            if self._sherpa_asr is not None:
                return self._sherpa_asr

            try:
                import sherpa_onnx
            except ImportError as exc:
                raise ImportError("sherpa_onnx is not installed") from exc

            model_type = self.sherpa_onnx_asr_model_type
            if model_type not in ("online_paraformer", "paraformer"):
                raise ValueError("Unsupported sherpa-onnx ASR model type: %s" % model_type)

            model_dir = Path(self.sherpa_onnx_asr_model_dir)
            tokens = self._resolve_model_file(
                self.sherpa_onnx_asr_tokens,
                model_dir,
                ("tokens.txt",),
                "sherpa-onnx ASR tokens",
            )
            encoder = self._resolve_model_file(
                self.sherpa_onnx_asr_encoder,
                model_dir,
                ("encoder.int8.onnx", "encoder.onnx"),
                "sherpa-onnx ASR encoder",
            )
            decoder = self._resolve_model_file(
                self.sherpa_onnx_asr_decoder,
                model_dir,
                ("decoder.int8.onnx", "decoder.onnx"),
                "sherpa-onnx ASR decoder",
            )

            logger.info("Loading sherpa-onnx ASR model: %s", model_dir)
            self._sherpa_asr = sherpa_onnx.OnlineRecognizer.from_paraformer(
                tokens=str(tokens),
                encoder=str(encoder),
                decoder=str(decoder),
                num_threads=self.sherpa_onnx_asr_num_threads,
                sample_rate=16000,
                feature_dim=self.sherpa_onnx_asr_feature_dim,
                decoding_method="greedy_search",
                provider=self.sherpa_onnx_asr_provider,
            )
            return self._sherpa_asr

    @staticmethod
    def _resolve_model_file(configured: str, model_dir: Path, names, label: str) -> Path:
        if configured:
            path = Path(configured)
            if path.exists():
                return path
            raise FileNotFoundError("%s file not found: %s" % (label, path))

        for name in names:
            path = model_dir / name
            if path.exists():
                return path
        raise FileNotFoundError("%s file not found in %s" % (label, model_dir))

    @staticmethod
    def _read_wav_float32(wav_path: str):
        try:
            import numpy as np
        except ImportError as exc:
            raise ImportError("numpy is required for sherpa-onnx ASR") from exc

        with wave.open(wav_path, "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            sample_rate = wf.getframerate()
            frames = wf.readframes(wf.getnframes())

        if channels != 1 or sampwidth != 2:
            raise ValueError("sherpa-onnx ASR needs mono 16-bit PCM WAV: %s" % wav_path)
        samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        return sample_rate, samples

    def _synthesize_espeak(self, text: str, out_path: str) -> str:
        bin_name = self._find_espeak()
        if not bin_name:
            logger.warning("espeak-ng/espeak not found; reply text only: %s", text)
            return ""

        cmd = [bin_name, "-w", out_path, "-s", str(self.tts_speed)]
        if self.tts_voice:
            cmd.extend(["-v", self.tts_voice])
        cmd.append(text)

        try:
            subprocess.run(cmd, check=True)
            return out_path
        except subprocess.CalledProcessError as exc:
            if self.tts_voice:
                logger.warning("TTS voice %s failed, retrying default voice: %s", self.tts_voice, exc)
                subprocess.run([bin_name, "-w", out_path, "-s", str(self.tts_speed), text], check=True)
                return out_path
            raise

    def _synthesize_sherpa_onnx(self, text: str, out_path: str) -> str:
        cache_path = self._sherpa_cache_path(text)
        if cache_path.exists():
            shutil.copyfile(str(cache_path), out_path)
            logger.info("sherpa-onnx TTS cache hit: %s", cache_path)
            return out_path

        tts = self._load_sherpa_onnx_tts()
        audio = tts.generate(
            text,
            sid=self.sherpa_onnx_speaker_id,
            speed=self.sherpa_onnx_speed,
        )

        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = cache_path.with_suffix(".tmp.wav")
        self._write_float_wav(str(tmp_path), audio.samples, audio.sample_rate)
        tmp_path.replace(cache_path)
        shutil.copyfile(str(cache_path), out_path)
        logger.info("sherpa-onnx TTS generated: %s", cache_path)
        return out_path

    def _load_sherpa_onnx_tts(self):
        if self._sherpa_tts is not None:
            return self._sherpa_tts

        try:
            import sherpa_onnx
        except ImportError as exc:
            raise ImportError("sherpa_onnx is not installed") from exc

        model_dir = Path(self.sherpa_onnx_model_dir)
        model_path = Path(self.sherpa_onnx_model) if self.sherpa_onnx_model else model_dir / "model.onnx"
        lexicon_path = model_dir / "lexicon.txt"
        tokens_path = model_dir / "tokens.txt"
        dict_dir = model_dir / "dict"
        rule_fsts = [
            model_dir / "phone.fst",
            model_dir / "date.fst",
            model_dir / "number.fst",
        ]

        for path in (model_path, lexicon_path, tokens_path):
            if not path.exists():
                raise FileNotFoundError("sherpa-onnx TTS file not found: %s" % path)
        if not dict_dir.exists():
            raise FileNotFoundError("sherpa-onnx TTS dict dir not found: %s" % dict_dir)

        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                    model=str(model_path),
                    lexicon=str(lexicon_path),
                    tokens=str(tokens_path),
                    dict_dir=str(dict_dir),
                ),
                num_threads=self.sherpa_onnx_num_threads,
                debug=False,
                provider="cpu",
            ),
            rule_fsts=",".join(str(path) for path in rule_fsts if path.exists()),
            max_num_sentences=1,
            silence_scale=0.2,
        )
        if not config.validate():
            raise ValueError("sherpa-onnx TTS config is invalid")

        logger.info("Loading sherpa-onnx TTS model: %s", model_path)
        self._sherpa_tts = sherpa_onnx.OfflineTts(config)
        return self._sherpa_tts

    def _sherpa_cache_path(self, text: str) -> Path:
        key = "|".join(
            (
                "sherpa-onnx",
                self.sherpa_onnx_model or self.sherpa_onnx_model_dir,
                str(self.sherpa_onnx_speaker_id),
                str(self.sherpa_onnx_speed),
                text,
            )
        )
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()
        return Path(self.sherpa_onnx_cache_dir) / ("%s.wav" % digest)

    @staticmethod
    def _write_float_wav(out_path: str, samples, sample_rate: int) -> None:
        frames = bytearray()
        for sample in samples:
            value = float(sample)
            if value > 1.0:
                value = 1.0
            elif value < -1.0:
                value = -1.0
            frames.extend(struct.pack("<h", int(value * 32767.0)))

        with wave.open(out_path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(int(sample_rate))
            wf.writeframes(bytes(frames))

    def _synthesize_prompt_tone(self, text: str, out_path: str) -> str:
        pattern = self._tone_pattern_for_text(text)
        self._write_tone_wav(out_path, pattern)
        logger.info("Generated prompt tone for reply text: %s", text)
        return out_path

    @staticmethod
    def _tone_pattern_for_text(text: str):
        normalized = "".join(ch for ch in (text or "") if not ch.isspace())

        if any(item in normalized for item in ("没听清", "没有听清", "没有理解", "抱歉", "失败", "异常")):
            return [
                (260.0, 0.18),
                (0.0, 0.08),
                (220.0, 0.24),
            ]

        if any(item in normalized for item in ("我在", "请说指令", "唤醒")):
            return [
                (660.0, 0.10),
                (0.0, 0.04),
                (880.0, 0.14),
            ]

        if any(item in normalized for item in ("欢迎", "回家")):
            return [
                (523.25, 0.10),
                (659.25, 0.10),
                (783.99, 0.18),
            ]

        return [
            (880.0, 0.08),
            (0.0, 0.03),
            (1174.66, 0.12),
        ]

    @staticmethod
    def _write_tone_wav(out_path: str, pattern) -> None:
        sample_rate = 16000
        amplitude = 9000
        fade_samples = int(sample_rate * 0.01)
        frames = []

        for frequency, duration in pattern:
            total = max(1, int(sample_rate * duration))
            for index in range(total):
                if frequency <= 0:
                    value = 0
                else:
                    envelope = 1.0
                    if fade_samples > 0:
                        if index < fade_samples:
                            envelope = index / float(fade_samples)
                        elif total - index < fade_samples:
                            envelope = (total - index) / float(fade_samples)
                    value = int(amplitude * envelope * math.sin(2.0 * math.pi * frequency * index / sample_rate))
                frames.append(struct.pack("<h", value))

        with wave.open(out_path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(b"".join(frames))

    @staticmethod
    def _find_espeak() -> Optional[str]:
        for bin_name in ("espeak-ng", "espeak"):
            path = shutil.which(bin_name)
            if path:
                return path
        return None

    def _synthesize_cloud(self, text: str, out_path: str) -> str:
        if not self.tts_base_url:
            raise ValueError("Cloud TTS is enabled but tts_base_url is empty")
        if requests is None:
            raise ImportError("requests is not installed")

        headers = {"Content-Type": "application/json"}
        if self.tts_api_key:
            headers["Authorization"] = "Bearer %s" % self.tts_api_key

        resp = requests.post(
            self.tts_base_url,
            json={"text": text},
            headers=headers,
            timeout=20,
        )
        resp.raise_for_status()
        with open(out_path, "wb") as f:
            f.write(resp.content)
        return out_path


CloudSpeechClient = SpeechClient
