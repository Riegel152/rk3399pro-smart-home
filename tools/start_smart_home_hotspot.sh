#!/usr/bin/env bash
set -euo pipefail

IFACE="${IFACE:-wlan0}"
SSID="${SSID:-SmartHome}"
PASSWORD="${PASSWORD:-12345678}"
CON_NAME="${CON_NAME:-SmartHomeHotspot}"
HOTSPOT_IP="${HOTSPOT_IP:-10.42.0.1}"
PORTAL_URL="${PORTAL_URL:-http://${HOTSPOT_IP}:8000/}"
PORTAL_PID_FILE="${PORTAL_PID_FILE:-/tmp/smart_home_portal_redirect.pid}"
PORTAL_LOG_FILE="${PORTAL_LOG_FILE:-/tmp/smart_home_portal_redirect.log}"
DNSMASQ_PORTAL_CONF="${DNSMASQ_PORTAL_CONF:-/etc/NetworkManager/dnsmasq-shared.d/smart-home-captive.conf}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORTAL_SCRIPT="${PORTAL_SCRIPT:-${SCRIPT_DIR}/captive_portal_redirect.py}"
IPTABLES_BIN="${IPTABLES_BIN:-$(command -v iptables || true)}"
if [ -z "$IPTABLES_BIN" ] && [ -x /sbin/iptables ]; then
  IPTABLES_BIN="/sbin/iptables"
fi

if [ "${#PASSWORD}" -lt 8 ]; then
  echo "Hotspot password must be at least 8 characters." >&2
  exit 1
fi

if ! command -v nmcli >/dev/null 2>&1; then
  echo "nmcli is not installed; cannot create hotspot." >&2
  exit 1
fi

if ! ip link show "$IFACE" >/dev/null 2>&1; then
  echo "Wi-Fi interface not found: $IFACE" >&2
  exit 1
fi

mkdir -p "$(dirname "$DNSMASQ_PORTAL_CONF")"
cat > "$DNSMASQ_PORTAL_CONF" <<EOF
address=/#/${HOTSPOT_IP}
dhcp-option=114,${PORTAL_URL}
dhcp-option=160,${PORTAL_URL}
EOF

nmcli connection down "$CON_NAME" >/dev/null 2>&1 || true
nmcli connection delete "$CON_NAME" >/dev/null 2>&1 || true

nmcli device wifi hotspot \
  ifname "$IFACE" \
  con-name "$CON_NAME" \
  ssid "$SSID" \
  password "$PASSWORD"

if [ -f "$PORTAL_PID_FILE" ]; then
  OLD_PID="$(cat "$PORTAL_PID_FILE" 2>/dev/null || true)"
  if [ -n "$OLD_PID" ]; then
    kill "$OLD_PID" >/dev/null 2>&1 || true
  fi
  rm -f "$PORTAL_PID_FILE"
fi

PORTAL_REDIRECT_MODE="none"
if [ -n "$IPTABLES_BIN" ]; then
  "$IPTABLES_BIN" -t nat -D PREROUTING -i "$IFACE" -p tcp --dport 80 -j REDIRECT --to-ports 8000 >/dev/null 2>&1 || true
  "$IPTABLES_BIN" -t nat -A PREROUTING -i "$IFACE" -p tcp --dport 80 -j REDIRECT --to-ports 8000
  PORTAL_REDIRECT_MODE="iptables"
elif [ -f "$PORTAL_SCRIPT" ]; then
  nohup env PORTAL_URL="$PORTAL_URL" python3 "$PORTAL_SCRIPT" > "$PORTAL_LOG_FILE" 2>&1 &
  echo "$!" > "$PORTAL_PID_FILE"
  PORTAL_REDIRECT_MODE="port80-server"
fi

echo
echo "Smart home hotspot is ready."
echo "SSID: $SSID"
echo "Password: $PASSWORD"
echo "Phone URL: $PORTAL_URL"
echo "Captive portal redirect: $PORTAL_REDIRECT_MODE"
