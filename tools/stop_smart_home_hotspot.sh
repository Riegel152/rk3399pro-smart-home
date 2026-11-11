#!/usr/bin/env bash
set -euo pipefail

CON_NAME="${CON_NAME:-SmartHomeHotspot}"
RESTORE_WIFI="${RESTORE_WIFI:-SZCU-524}"
PORTAL_PID_FILE="${PORTAL_PID_FILE:-/tmp/smart_home_portal_redirect.pid}"
DNSMASQ_PORTAL_CONF="${DNSMASQ_PORTAL_CONF:-/etc/NetworkManager/dnsmasq-shared.d/smart-home-captive.conf}"
IFACE="${IFACE:-wlan0}"
IPTABLES_BIN="${IPTABLES_BIN:-$(command -v iptables || true)}"
if [ -z "$IPTABLES_BIN" ] && [ -x /sbin/iptables ]; then
  IPTABLES_BIN="/sbin/iptables"
fi

if [ -f "$PORTAL_PID_FILE" ]; then
  PORTAL_PID="$(cat "$PORTAL_PID_FILE" 2>/dev/null || true)"
  if [ -n "$PORTAL_PID" ]; then
    kill "$PORTAL_PID" >/dev/null 2>&1 || true
  fi
  rm -f "$PORTAL_PID_FILE"
fi

rm -f "$DNSMASQ_PORTAL_CONF"

if [ -n "$IPTABLES_BIN" ]; then
  while "$IPTABLES_BIN" -t nat -C PREROUTING -i "$IFACE" -p tcp --dport 80 -j REDIRECT --to-ports 8000 >/dev/null 2>&1; do
    "$IPTABLES_BIN" -t nat -D PREROUTING -i "$IFACE" -p tcp --dport 80 -j REDIRECT --to-ports 8000 >/dev/null 2>&1 || break
  done
fi

nmcli connection down "$CON_NAME" >/dev/null 2>&1 || true

if [ -n "$RESTORE_WIFI" ]; then
  nmcli connection up "$RESTORE_WIFI" >/dev/null 2>&1 || true
fi

echo "Smart home hotspot stopped."
if [ -n "$RESTORE_WIFI" ]; then
  echo "Tried to reconnect Wi-Fi: $RESTORE_WIFI"
fi
