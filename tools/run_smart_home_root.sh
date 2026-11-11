#!/bin/bash
set -u

PROJECT_DIR="/home/nle/notebook/基于RK3399pro的智能家居 - 副本1"

export DISPLAY="${1:-${DISPLAY:-:0}}"
export XAUTHORITY="${2:-/home/nle/.Xauthority}"
export PYTHONIOENCODING="utf-8"
export QT_X11_NO_MITSHM="1"
export XDG_RUNTIME_DIR="/tmp/runtime-root"

mkdir -p "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"

cd "$PROJECT_DIR" || exit 1
exec /usr/bin/python3 run.py
