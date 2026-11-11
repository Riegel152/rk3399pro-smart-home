#!/bin/bash
set -u

ROOT_RUNNER="/home/nle/smart_home_launcher/run_smart_home_root.sh"

if ps -eo args= | grep -E 'python3 .*run\.py' | grep -v grep >/dev/null 2>&1; then
    echo "智能家居程序已经在运行。"
    sleep 3
    exit 0
fi

if command -v xhost >/dev/null 2>&1; then
    xhost +SI:localuser:root >/dev/null 2>&1 || true
fi

echo "正在启动智能家居程序..."
sudo -n "$ROOT_RUNNER" "${DISPLAY:-:0}" "${XAUTHORITY:-/home/nle/.Xauthority}"
status=$?

if [ "$status" -ne 0 ]; then
    echo
    echo "启动失败，退出码：$status"
    echo "请检查 /home/nle/notebook/基于RK3399pro的智能家居 - 副本1/logs/smart_home.log"
    sleep 10
fi

exit "$status"
