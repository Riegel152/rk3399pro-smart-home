#!/bin/bash
set -eu

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run: sudo ./install.sh"
  exit 1
fi

PKG_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="/opt/smarthome-ai"
DESKTOP_USER="${SUDO_USER:-nle}"
DESKTOP_DIR="/home/$DESKTOP_USER/Desktop"

mkdir -p "$APP_DIR"
rm -rf "$APP_DIR.new"
mkdir -p "$APP_DIR.new"
cp -a "$PKG_DIR/payload/smarthome-ai/." "$APP_DIR.new/"

mkdir -p "$APP_DIR.new/logs" "$APP_DIR.new/data" "$APP_DIR.new/assets/audio/tts_cache"

if [ -f "$APP_DIR.new/models/tts/vits-melo-tts-zh_en.tar.bz2" ] && [ ! -f "$APP_DIR.new/models/tts/vits-melo-tts-zh_en/model.onnx" ]; then
  tar -xjf "$APP_DIR.new/models/tts/vits-melo-tts-zh_en.tar.bz2" -C "$APP_DIR.new/models/tts"
fi

if [ -f "$APP_DIR.new/runtime/llm/llama-b9245-bin-ubuntu-arm64.tar.gz" ] && [ ! -x "$APP_DIR.new/runtime/llm/llama-b9245/llama-server" ]; then
  tar -xzf "$APP_DIR.new/runtime/llm/llama-b9245-bin-ubuntu-arm64.tar.gz" -C "$APP_DIR.new/runtime/llm"
fi

rm -rf "$APP_DIR"
mv "$APP_DIR.new" "$APP_DIR"
chmod +x "$APP_DIR"/packaging/board/*.sh "$APP_DIR"/packaging/board/smarthome-ai* 2>/dev/null || true
chmod +x "$APP_DIR"/tools/*.sh 2>/dev/null || true

install -m 0755 "$APP_DIR/packaging/board/smarthome-ai" /usr/local/bin/smarthome-ai
install -m 0755 "$APP_DIR/packaging/board/smarthome-ai-stop" /usr/local/bin/smarthome-ai-stop
install -m 0755 "$APP_DIR/packaging/board/smarthome-ai-log" /usr/local/bin/smarthome-ai-log

mkdir -p "$DESKTOP_DIR"
install -m 0755 "$APP_DIR/packaging/board/smarthome-ai.desktop" "$DESKTOP_DIR/智能家居控制中心.desktop"
chown "$DESKTOP_USER:$DESKTOP_USER" "$DESKTOP_DIR/智能家居控制中心.desktop" 2>/dev/null || true

cat >/etc/sudoers.d/smarthome-ai <<EOF
$DESKTOP_USER ALL=(root) NOPASSWD: $APP_DIR/packaging/board/run_smart_home_root.sh
$DESKTOP_USER ALL=(root) NOPASSWD: /usr/local/bin/smarthome-ai-stop
EOF
chmod 0440 /etc/sudoers.d/smarthome-ai

echo "SmartHome AI installed to $APP_DIR"
echo "Use desktop icon or command: smarthome-ai"
