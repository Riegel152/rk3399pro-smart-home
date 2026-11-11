from __future__ import annotations

import argparse
import io
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = PROJECT_ROOT.parent.parent
DIST_DIR = PROJECT_ROOT / "dist"
BUILD_DIR = DIST_DIR / "build"

APP_VERSION = "V2.0.12"
PACKAGE_VERSION = APP_VERSION.lstrip("Vv")
BOARD_NAME = "SmartHomeAI-RK3399Pro-%s" % APP_VERSION
WINDOWS_NAME = "SmartHomeAI-Windows-Demo-%s" % APP_VERSION
DEB_NAME = "smarthome-ai_%s_arm64.deb" % PACKAGE_VERSION


EXCLUDED_DIRS = {
    "__pycache__",
    ".git",
    "logs",
    "dist",
    "tts_cache",
}
EXCLUDED_PREFIXES = {
    "backup_voice_",
}
EXCLUDED_SUFFIXES = {
    ".pyc",
    ".pyo",
}
EXCLUDED_NAMES = {
    "face.db",
}


def rel(path: Path) -> Path:
    return path.relative_to(PROJECT_ROOT)


def should_exclude(path: Path) -> bool:
    relative = rel(path)
    parts = relative.parts
    name = path.name

    if any(part in EXCLUDED_DIRS for part in parts):
        return True
    if any(name.startswith(prefix) for prefix in EXCLUDED_PREFIXES):
        return True
    if path.suffix in EXCLUDED_SUFFIXES:
        return True
    if name in EXCLUDED_NAMES:
        return True
    if len(parts) >= 2 and parts[0] == "data" and path.suffix == ".db":
        return True
    if len(parts) >= 3 and parts[0] == "assets" and parts[1] == "audio" and path.suffix == ".wav":
        return True
    if name.startswith("ui_preview_") and path.suffix.lower() in (".png", ".jpg", ".jpeg"):
        return True
    if ".bak" in name:
        return True
    return False


def reset_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(str(path))
    path.mkdir(parents=True, exist_ok=True)


def copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(str(src), str(dst))


def copy_tree_filtered(src_root: Path, dst_root: Path) -> None:
    for src in src_root.rglob("*"):
        if src.is_dir():
            continue
        if should_exclude(src):
            continue
        dst = dst_root / rel(src)
        copy_file(src, dst)


def copy_tree_all(src_root: Path, dst_root: Path) -> None:
    if not src_root.exists():
        return
    for src in src_root.rglob("*"):
        if src.is_dir():
            continue
        dst = dst_root / src.relative_to(src_root)
        copy_file(src, dst)


def chmod_executable(path: Path) -> None:
    if not path.exists():
        return
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def copy_models(app_dir: Path) -> list[str]:
    warnings: list[str] = []

    asr_name = "sherpa-onnx-streaming-paraformer-bilingual-zh-en"
    asr_candidates = [
        PROJECT_ROOT / "models" / "asr" / asr_name,
        WORKSPACE_ROOT / "tmp_sherpa_asr" / asr_name,
        Path("/home/nle/offline_asr/models") / asr_name,
    ]
    asr_src = next((p for p in asr_candidates if p.exists()), None)
    if asr_src:
        copy_tree_all(asr_src, app_dir / "models" / "asr" / asr_name)
    else:
        warnings.append("ASR model not found: %s" % asr_name)

    tts_name = "vits-melo-tts-zh_en"
    tts_candidates = [
        PROJECT_ROOT / "models" / "tts" / tts_name,
        WORKSPACE_ROOT / "tmp_sherpa_model" / tts_name,
        Path("/home/nle/offline_tts/models") / tts_name,
    ]
    tts_src = next((p for p in tts_candidates if p.exists()), None)
    if tts_src:
        copy_tree_all(tts_src, app_dir / "models" / "tts" / tts_name)
    else:
        tts_archive = WORKSPACE_ROOT / "tmp_sherpa_model" / ("%s.tar.bz2" % tts_name)
        if tts_archive.exists():
            copy_file(tts_archive, app_dir / "models" / "tts" / tts_archive.name)
        else:
            warnings.append("TTS model not found: %s" % tts_name)

    qwen_name = "qwen2.5-0.5b-instruct-q4_0.gguf"
    qwen_candidates = [
        PROJECT_ROOT / "models" / "llm" / qwen_name,
        WORKSPACE_ROOT / qwen_name,
        Path("/home/nle/offline_llm/models") / qwen_name,
    ]
    qwen_src = next((p for p in qwen_candidates if p.exists()), None)
    if qwen_src:
        copy_file(qwen_src, app_dir / "models" / "llm" / qwen_name)
    else:
        warnings.append("LLM model not found: %s" % qwen_name)

    llama_archive = WORKSPACE_ROOT / "llama-b9245-bin-ubuntu-arm64.tar.gz"
    if llama_archive.exists():
        copy_file(llama_archive, app_dir / "runtime" / "llm" / llama_archive.name)
    else:
        warnings.append("ARM64 llama.cpp runtime archive not found")

    return warnings


def prepare_app_payload(app_dir: Path) -> list[str]:
    reset_dir(app_dir)
    copy_tree_filtered(PROJECT_ROOT, app_dir)
    warnings = copy_models(app_dir)

    for script in app_dir.rglob("*.sh"):
        chmod_executable(script)
    for script in [
        app_dir / "packaging" / "board" / "smarthome-ai",
        app_dir / "packaging" / "board" / "smarthome-ai-stop",
        app_dir / "packaging" / "board" / "smarthome-ai-log",
    ]:
        chmod_executable(script)

    return warnings


def write_manifest(path: Path, warnings: list[str], package_kind: str) -> None:
    lines = [
        "SmartHome AI package",
        "kind: %s" % package_kind,
        "version: %s" % APP_VERSION,
        "generated_at: %s" % time.strftime("%Y-%m-%d %H:%M:%S"),
        "",
        "warnings:",
    ]
    lines.extend("  - %s" % item for item in (warnings or ["none"]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def make_tar_gz(src_dir: Path, out_path: Path) -> Path:
    if out_path.exists():
        out_path.unlink()
    with tarfile.open(str(out_path), "w:gz") as tf:
        tf.add(str(src_dir), arcname=src_dir.name)
    return out_path


def build_board_tar() -> Path:
    package_dir = BUILD_DIR / BOARD_NAME
    payload_dir = package_dir / "payload" / "smarthome-ai"
    reset_dir(package_dir)
    warnings = prepare_app_payload(payload_dir)

    for name in ("install.sh", "uninstall.sh"):
        src = payload_dir / "packaging" / "board" / name
        dst = package_dir / name
        copy_file(src, dst)
        chmod_executable(dst)

    (package_dir / "README_INSTALL.txt").write_text(
        "Install on RK3399Pro:\n\n  sudo ./install.sh\n\n"
        "Start from desktop icon or command:\n\n  smarthome-ai\n\n",
        encoding="utf-8",
    )
    write_manifest(package_dir / "PACKAGE_MANIFEST.txt", warnings, "board-tar")

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    return make_tar_gz(package_dir, DIST_DIR / ("%s.tar.gz" % BOARD_NAME))


def tar_bytes_from_dir(root: Path, arc_prefix: str = ".") -> bytes:
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as tf:
        for path in sorted(root.rglob("*")):
            arcname = Path(arc_prefix) / path.relative_to(root)
            info = tf.gettarinfo(str(path), arcname=str(arcname).replace("\\", "/"))
            if path.is_file():
                with path.open("rb") as f:
                    tf.addfile(info, f)
            else:
                tf.addfile(info)
    return stream.getvalue()


def ar_member(name: str, data: bytes) -> bytes:
    encoded = name.encode("ascii")
    if len(encoded) > 15:
        raise ValueError("ar member name too long: %s" % name)
    header = (
        encoded.ljust(16, b" ")
        + str(int(time.time())).encode("ascii").ljust(12, b" ")
        + b"0     "
        + b"0     "
        + b"100644  "
        + str(len(data)).encode("ascii").ljust(10, b" ")
        + b"`\n"
    )
    if len(data) % 2:
        data += b"\n"
    return header + data


def write_deb(control_dir: Path, data_dir: Path, out_path: Path) -> Path:
    control_tar = tar_bytes_from_dir(control_dir)
    data_tar = tar_bytes_from_dir(data_dir)
    content = (
        b"!<arch>\n"
        + ar_member("debian-binary", b"2.0\n")
        + ar_member("control.tar.gz", control_tar)
        + ar_member("data.tar.gz", data_tar)
    )
    out_path.write_bytes(content)
    return out_path


def build_deb() -> Path:
    deb_build = BUILD_DIR / "deb"
    data_root = deb_build / "data"
    control_root = deb_build / "control"
    app_root = data_root / "opt" / "smarthome-ai"
    reset_dir(deb_build)
    warnings = prepare_app_payload(app_root)

    bin_dir = data_root / "usr" / "local" / "bin"
    for name in ("smarthome-ai", "smarthome-ai-stop", "smarthome-ai-log"):
        src = app_root / "packaging" / "board" / name
        dst = bin_dir / name
        copy_file(src, dst)
        chmod_executable(dst)

    app_desktop = data_root / "usr" / "share" / "applications" / "smarthome-ai.desktop"
    copy_file(app_root / "packaging" / "board" / "smarthome-ai.desktop", app_desktop)

    control_root.mkdir(parents=True, exist_ok=True)
    (control_root / "control").write_text(
        "\n".join(
            [
                "Package: smarthome-ai",
                "Version: %s" % PACKAGE_VERSION,
                "Section: utils",
                "Priority: optional",
                "Architecture: arm64",
                "Maintainer: SmartHome AI <nle@example.local>",
                "Depends: python3, python3-pyqt5, python3-yaml, python3-serial, ffmpeg",
                "Description: RK3399Pro edge AI smart home control system",
                " SmartHome AI provides PyQt UI, PWA remote control, voice services,",
                " face/fingerprint authentication, sensor reading and serial device control.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    postinst = """#!/bin/sh
set -e
APP_DIR="/opt/smarthome-ai"
DESKTOP_USER="nle"
chmod +x "$APP_DIR"/packaging/board/*.sh "$APP_DIR"/packaging/board/smarthome-ai* "$APP_DIR"/tools/*.sh 2>/dev/null || true
mkdir -p "$APP_DIR/logs" "$APP_DIR/data" "$APP_DIR/assets/audio/tts_cache"
if [ -f "$APP_DIR/models/tts/vits-melo-tts-zh_en.tar.bz2" ] && [ ! -f "$APP_DIR/models/tts/vits-melo-tts-zh_en/model.onnx" ]; then
  tar -xjf "$APP_DIR/models/tts/vits-melo-tts-zh_en.tar.bz2" -C "$APP_DIR/models/tts"
fi
if [ -f "$APP_DIR/runtime/llm/llama-b9245-bin-ubuntu-arm64.tar.gz" ] && [ ! -x "$APP_DIR/runtime/llm/llama-b9245/llama-server" ]; then
  tar -xzf "$APP_DIR/runtime/llm/llama-b9245-bin-ubuntu-arm64.tar.gz" -C "$APP_DIR/runtime/llm"
fi
mkdir -p /home/$DESKTOP_USER/Desktop
cp "$APP_DIR/packaging/board/smarthome-ai.desktop" "/home/$DESKTOP_USER/Desktop/智能家居控制中心.desktop" || true
chown "$DESKTOP_USER:$DESKTOP_USER" "/home/$DESKTOP_USER/Desktop/智能家居控制中心.desktop" 2>/dev/null || true
cat >/etc/sudoers.d/smarthome-ai <<EOF
$DESKTOP_USER ALL=(root) NOPASSWD: $APP_DIR/packaging/board/run_smart_home_root.sh
$DESKTOP_USER ALL=(root) NOPASSWD: /usr/local/bin/smarthome-ai-stop
EOF
chmod 0440 /etc/sudoers.d/smarthome-ai
exit 0
"""
    prerm = """#!/bin/sh
set -e
/usr/local/bin/smarthome-ai-stop 2>/dev/null || true
rm -f /home/nle/Desktop/智能家居控制中心.desktop
rm -f /etc/sudoers.d/smarthome-ai
exit 0
"""
    for name, content in (("postinst", postinst), ("prerm", prerm)):
        path = control_root / name
        path.write_text(content, encoding="utf-8")
        chmod_executable(path)

    write_manifest(app_root / "PACKAGE_MANIFEST.txt", warnings, "deb")
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    return write_deb(control_root, data_root, DIST_DIR / DEB_NAME)


def try_build_pyinstaller(app_dir: Path, package_dir: Path) -> tuple[bool, str]:
    try:
        import PyInstaller.__main__  # type: ignore
    except Exception as exc:
        return False, "PyInstaller is not available: %s" % exc

    try:
        import PyQt5  # noqa: F401
    except Exception as exc:
        return False, "PyQt5 is not available for Windows exe build: %s" % exc

    build_path = BUILD_DIR / "pyinstaller-work"
    spec_path = BUILD_DIR / "pyinstaller-spec"
    dist_path = BUILD_DIR / "pyinstaller-dist"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onedir",
        "--name",
        "SmartHomeAI",
        "--distpath",
        str(dist_path),
        "--workpath",
        str(build_path),
        "--specpath",
        str(spec_path),
        "--add-data",
        "%s;config" % (app_dir / "config"),
        "--add-data",
        "%s;assets" % (app_dir / "assets"),
        "--add-data",
        "%s;web" % (app_dir / "web"),
        "--add-data",
        "%s;models" % (app_dir / "models"),
        "--add-data",
        "%s;runtime" % (app_dir / "runtime"),
        "run.py",
    ]
    proc = subprocess.run(cmd, cwd=str(app_dir), text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    exe_dir = dist_path / "SmartHomeAI"
    if proc.returncode != 0 or not (exe_dir / "SmartHomeAI.exe").exists():
        return False, proc.stdout[-2000:]
    reset_dir(package_dir / "SmartHomeAI")
    copy_tree_all(exe_dir, package_dir / "SmartHomeAI")
    return True, "SmartHomeAI.exe built"


def zip_dir(src_dir: Path, out_path: Path) -> Path:
    if out_path.exists():
        out_path.unlink()
    with zipfile.ZipFile(str(out_path), "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in src_dir.rglob("*"):
            if path.is_dir():
                continue
            zf.write(str(path), str(path.relative_to(src_dir)).replace("\\", "/"))
    return out_path


def build_windows() -> Path:
    package_dir = BUILD_DIR / WINDOWS_NAME
    app_dir = BUILD_DIR / ("%s-source" % WINDOWS_NAME)
    reset_dir(package_dir)
    reset_dir(app_dir)
    warnings = prepare_app_payload(app_dir)

    copy_file(app_dir / "packaging" / "windows" / "README.txt", package_dir / "README.txt")
    (package_dir / "Start_SmartHomeAI.bat").write_text(
        "@echo off\r\ncd /d \"%~dp0\\SmartHomeAI\"\r\nSmartHomeAI.exe\r\n",
        encoding="utf-8",
    )

    ok, message = try_build_pyinstaller(app_dir, package_dir)
    if not ok:
        copy_tree_all(app_dir, package_dir / "SmartHomeAI")
        copy_file(app_dir / "packaging" / "windows" / "run_windows_demo.bat", package_dir / "run_windows_demo.bat")
        warnings.append("Windows exe was not built: %s" % message)
        (package_dir / "WINDOWS_EXE_NOT_BUILT.txt").write_text(
            "SmartHomeAI.exe was not built on this machine.\n\n"
            "Reason:\n%s\n\n"
            "Fallback:\n  run_windows_demo.bat\n" % message,
            encoding="utf-8",
        )

    write_manifest(package_dir / "PACKAGE_MANIFEST.txt", warnings, "windows")
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    return zip_dir(package_dir, DIST_DIR / ("%s.zip" % WINDOWS_NAME))


def main() -> None:
    parser = argparse.ArgumentParser(description="Build SmartHome AI software packages")
    parser.add_argument("--target", choices=["board-tar", "deb", "windows", "all"], default="all")
    args = parser.parse_args()

    outputs = []
    if args.target in ("board-tar", "all"):
        outputs.append(build_board_tar())
    if args.target in ("deb", "all"):
        outputs.append(build_deb())
    if args.target in ("windows", "all"):
        outputs.append(build_windows())

    print("Built packages:")
    for path in outputs:
        print(" - %s" % path)


if __name__ == "__main__":
    main()
