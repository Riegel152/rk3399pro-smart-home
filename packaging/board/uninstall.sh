#!/bin/bash
set -eu

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run: sudo ./uninstall.sh"
  exit 1
fi

/usr/local/bin/smarthome-ai-stop 2>/dev/null || true
rm -f /usr/local/bin/smarthome-ai /usr/local/bin/smarthome-ai-stop /usr/local/bin/smarthome-ai-log
rm -f /etc/sudoers.d/smarthome-ai
rm -f /home/nle/Desktop/智能家居控制中心.desktop
rm -rf /opt/smarthome-ai
echo "SmartHome AI uninstalled."
