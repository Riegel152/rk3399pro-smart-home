#!/bin/bash
set -eu

APP_DIR="/opt/smarthome-ai"
DISPLAY_VALUE="${1:-${DISPLAY:-:0}}"
XAUTH_VALUE="${2:-/home/nle/.Xauthority}"

export DISPLAY="$DISPLAY_VALUE"
export XAUTHORITY="$XAUTH_VALUE"
export SMART_HOME_CONFIG="$APP_DIR/config/config.board.yaml"
export PYTHONIOENCODING="utf-8"
export QT_X11_NO_MITSHM="1"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp/runtime-root}"

mkdir -p "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR" 2>/dev/null || true

cd "$APP_DIR"
exec /usr/bin/python3 run.py
