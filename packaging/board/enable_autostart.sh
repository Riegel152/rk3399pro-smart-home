#!/bin/bash
set -eu

AUTOSTART_DIR="/home/nle/.config/autostart"
mkdir -p "$AUTOSTART_DIR"
cp /opt/smarthome-ai/packaging/board/smarthome-ai.desktop "$AUTOSTART_DIR/smarthome-ai.desktop"
chown -R nle:nle "$AUTOSTART_DIR"
echo "SmartHome AI autostart enabled."
