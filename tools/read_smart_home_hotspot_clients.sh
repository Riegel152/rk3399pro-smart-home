#!/usr/bin/env bash
set -euo pipefail

LEASE_FILE="${LEASE_FILE:-/var/lib/NetworkManager/dnsmasq-wlan0.leases}"
IFACE="${IFACE:-wlan0}"

if [ ! -r "$LEASE_FILE" ]; then
  exit 0
fi

now="$(date +%s)"

while read -r expires mac ip hostname client_id rest; do
  if [ -z "${expires:-}" ] || [ -z "${ip:-}" ]; then
    continue
  fi

  case "$expires" in
    *[!0-9]*) expires=0 ;;
  esac
  if [ "$expires" -gt 0 ] && [ "$expires" -lt "$now" ]; then
    continue
  fi

  ping -c 1 -W 1 -I "$IFACE" "$ip" >/dev/null 2>&1 || true
  neigh="$(ip neigh show "$ip" dev "$IFACE" 2>/dev/null || true)"
  if echo "$neigh" | grep -q "lladdr" && ! echo "$neigh" | grep -Eq "FAILED|INCOMPLETE"; then
    printf '%s %s %s %s %s\n' "$expires" "$mac" "$ip" "${hostname:-*}" "${client_id:-*}"
  fi
done < "$LEASE_FILE"
