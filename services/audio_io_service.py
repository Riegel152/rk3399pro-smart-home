from __future__ import annotations

import audioop
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Dict, List, Tuple

from common.logger import get_logger


logger = get_logger("audio_io_service")


class AudioIOService:
    def __init__(
        self,
        capture_device: str,
        playback_device: str,
        sample_rate: int = 16000,
        channels: int = 2,
    ) -> None:
        self.capture_device = capture_device
        self.playback_device = playback_device
        self.sample_rate = sample_rate
        self.channels = channels
        self._record_lock = threading.Lock()
        self._record_process = None
        self._play_lock = threading.Lock()
        self._play_process = None
        self._volume_lock = threading.Lock()
        self._volume_percent = 100
        self._preview_lock = threading.Lock()

    def get_volume_percent(self) -> int:
        with self._volume_lock:
            return self._volume_percent

    def set_volume_percent(self, value: int) -> int:
        value = max(0, min(100, int(value)))
        with self._volume_lock:
            changed = value != self._volume_percent
            self._volume_percent = value
        if changed:
            self._apply_system_volume(value)
        logger.info("Playback volume set to %s%%", value)
        return value

    def play_volume_preview(self) -> None:
        if not self._preview_lock.acquire(False):
            return

        fd, tmp_path = tempfile.mkstemp(prefix="smart_home_volume_preview_", suffix=".wav")
        os.close(fd)
        try:
            self._write_volume_preview_wav(tmp_path)
            self.play_wav(tmp_path)
        finally:
            self._delete_file(tmp_path)
            self._preview_lock.release()

    def record_wav(self, out_path: str, seconds: int = 3) -> str:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)

        cmd = [
            "arecord",
            "-D", self.capture_device,
            "-f", "S16_LE",
            "-r", str(self.sample_rate),
            "-c", str(self.channels),
            "-d", str(seconds),
            out_path,
        ]
        process = subprocess.Popen(cmd)
        with self._record_lock:
            self._record_process = process
        try:
            return_code = process.wait()
        finally:
            with self._record_lock:
                if self._record_process is process:
                    self._record_process = None

        if return_code != 0:
            raise subprocess.CalledProcessError(return_code, cmd)

        stats = self.wav_stats(out_path)
        logger.info(
            "Recorded %s from %s: duration=%.2fs rms=%s peak=%s",
            out_path,
            self.capture_device,
            stats.get("duration", 0.0),
            stats.get("rms", 0),
            stats.get("peak", 0),
        )
        return out_path

    def stop_recording(self) -> None:
        with self._record_lock:
            process = self._record_process

        if process is None or process.poll() is not None:
            return

        try:
            process.terminate()
            process.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=1.0)
        except Exception:
            logger.exception("Failed to stop active arecord process")

    def stop_playback(self) -> None:
        with self._play_lock:
            process = self._play_process

        if process is None or process.poll() is not None:
            return

        try:
            process.terminate()
            process.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=1.0)
        except Exception:
            logger.exception("Failed to stop active playback process")

    def stereo_to_mono_16k(self, src_path: str, dst_path: str) -> str:
        Path(dst_path).parent.mkdir(parents=True, exist_ok=True)

        with wave.open(src_path, "rb") as wf:
            nchannels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            frames = wf.readframes(nframes)

        mono = self._mix_to_mono(frames, sampwidth, nchannels)

        if framerate != 16000:
            mono, _ = audioop.ratecv(mono, sampwidth, 1, framerate, 16000, None)

        with wave.open(dst_path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(sampwidth)
            wf.setframerate(16000)
            wf.writeframes(mono)

        return dst_path

    @staticmethod
    def _mix_to_mono(frames: bytes, sampwidth: int, nchannels: int) -> bytes:
        if nchannels <= 1:
            return frames
        if nchannels == 2:
            return audioop.tomono(frames, sampwidth, 0.5, 0.5)

        frame_size = nchannels * sampwidth
        channels = []
        for channel_index in range(nchannels):
            channel = bytearray()
            start = channel_index * sampwidth
            for pos in range(start, len(frames), frame_size):
                channel.extend(frames[pos : pos + sampwidth])
            channels.append(bytes(channel))

        factor = 1.0 / float(nchannels)
        mixed = audioop.mul(channels[0], sampwidth, factor)
        for channel in channels[1:]:
            mixed = audioop.add(mixed, audioop.mul(channel, sampwidth, factor), sampwidth)
        return mixed

    @staticmethod
    def wav_stats(wav_path: str) -> Dict[str, float]:
        with wave.open(wav_path, "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            sampwidth = wf.getsampwidth()
            rms = audioop.rms(frames, sampwidth) if frames else 0
            peak = audioop.max(frames, sampwidth) if frames else 0
            duration = float(wf.getnframes()) / wf.getframerate() if wf.getframerate() else 0.0
            return {
                "duration": duration,
                "rms": rms,
                "peak": peak,
                "channels": wf.getnchannels(),
                "rate": wf.getframerate(),
            }

    def play_wav(self, wav_path: str) -> None:
        errors: List[str] = []
        playback_path, delete_after_play = self._prepare_playback_wav(wav_path)
        try:
            for cmd in self._playback_commands(playback_path):
                label = " ".join(cmd)
                for attempt in range(1, 4):
                    process = subprocess.Popen(
                        cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    )
                    with self._play_lock:
                        self._play_process = process
                    try:
                        stdout, stderr_bytes = process.communicate()
                    finally:
                        with self._play_lock:
                            if self._play_process is process:
                                self._play_process = None

                    stderr = (stderr_bytes or b"").decode("utf-8", "replace").strip()
                    if process.returncode == 0:
                        logger.info("Played %s with %s", wav_path, label)
                        return

                    errors.append("%s -> %s" % (label, stderr or process.returncode))
                    if process.returncode < 0:
                        raise subprocess.CalledProcessError(process.returncode, cmd, stdout, stderr_bytes)

                    if "busy" in stderr.lower() and attempt < 3:
                        time.sleep(0.4)
                        continue
                    break
        finally:
            if delete_after_play:
                self._delete_file(playback_path)

        raise RuntimeError("Audio playback failed: %s" % " | ".join(errors))

    @staticmethod
    def _delete_file(path: str) -> None:
        try:
            Path(path).unlink()
        except FileNotFoundError:
            return

    def _prepare_playback_wav(self, wav_path: str) -> Tuple[str, bool]:
        volume_percent = self.get_volume_percent()
        if volume_percent >= 100:
            return wav_path, False

        with wave.open(wav_path, "rb") as wf:
            params = wf.getparams()
            frames = wf.readframes(wf.getnframes())

        factor = max(0.0, min(1.0, volume_percent / 100.0))
        adjusted_frames = audioop.mul(frames, params.sampwidth, factor)

        fd, tmp_path = tempfile.mkstemp(prefix="smart_home_volume_", suffix=".wav")
        os.close(fd)
        with wave.open(tmp_path, "wb") as wf:
            wf.setparams(params)
            wf.writeframes(adjusted_frames)
        return tmp_path, True

    def _apply_system_volume(self, value: int) -> None:
        percent = "%d%%" % max(0, min(100, int(value)))
        commands: List[List[str]] = []

        pactl = shutil.which("pactl")
        if pactl:
            if getattr(os, "geteuid", lambda: -1)() == 0 and Path("/run/user/1000/pulse/native").exists():
                commands.append([
                    "sudo",
                    "-u",
                    "nle",
                    "env",
                    "XDG_RUNTIME_DIR=/run/user/1000",
                    "PULSE_SERVER=unix:/run/user/1000/pulse/native",
                    pactl,
                    "set-sink-volume",
                    "@DEFAULT_SINK@",
                    percent,
                ])
            else:
                commands.append([pactl, "set-sink-volume", "@DEFAULT_SINK@", percent])

        amixer = shutil.which("amixer")
        if amixer:
            for control in ("Master", "PCM", "Speaker"):
                commands.append([amixer, "-q", "sset", control, percent])

        for cmd in commands:
            try:
                result = subprocess.run(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    timeout=1.0,
                )
            except Exception:
                continue
            if result.returncode == 0:
                return

    @staticmethod
    def _write_volume_preview_wav(wav_path: str) -> None:
        sample_rate = 16000
        duration_seconds = 0.16
        frequency = 880.0
        sample_count = int(sample_rate * duration_seconds)
        frames = bytearray()

        for index in range(sample_count):
            t = index / float(sample_rate)
            fade = min(1.0, index / 180.0, (sample_count - index) / 240.0)
            sample = int(32767 * 0.42 * fade * math.sin(2.0 * math.pi * frequency * t))
            frames.extend(sample.to_bytes(2, byteorder="little", signed=True))

        with wave.open(wav_path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(bytes(frames))

    def _playback_commands(self, wav_path: str) -> List[List[str]]:
        commands = [["aplay", "-q", "-D", self.playback_device, wav_path]]
        if self.playback_device != "default":
            commands.append(["aplay", "-q", "-D", "default", wav_path])

        paplay = shutil.which("paplay")
        if paplay:
            if getattr(os, "geteuid", lambda: -1)() == 0 and Path("/run/user/1000/pulse/native").exists():
                commands.append(
                    [
                        "sudo",
                        "-u",
                        "nle",
                        "env",
                        "XDG_RUNTIME_DIR=/run/user/1000",
                        "PULSE_SERVER=unix:/run/user/1000/pulse/native",
                        paplay,
                        wav_path,
                    ]
                )
            else:
                commands.append([paplay, wav_path])
        return commands
