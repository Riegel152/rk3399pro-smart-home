#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from pathlib import Path


DEFAULT_PORTS = [
    "/dev/ttyS0",
    "/dev/ttyS1",
    "/dev/ttyS2",
    "/dev/ttyUSB0",
    "/dev/ttyUSB1",
]


def ascii_preview(data: bytes) -> str:
    chars = []
    for byte in data:
        if 32 <= byte <= 126:
            chars.append(chr(byte))
        else:
            chars.append(".")
    return "".join(chars)


def hex_preview(data: bytes) -> str:
    return " ".join("{:02x}".format(byte) for byte in bytearray(data))


def probe_port(port: str, baudrate: int, timeout: float, duration: float, out, mxb0001_query: bool) -> None:
    try:
        import serial
    except Exception as exc:  # pragma: no cover
        print("# ERROR pyserial_required={}".format(exc), file=out)
        return

    started = dt.datetime.now().isoformat(timespec="seconds")
    print("# START port={} baudrate={} timeout={} at={}".format(port, baudrate, timeout, started), file=out)
    try:
        ser = serial.Serial(port, baudrate, timeout=timeout)
    except Exception as exc:
        print("# ERROR port={} open_failed={}".format(port, exc), file=out)
        return

    last_rx = None
    count = 0
    try:
        ser.reset_input_buffer()
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            if mxb0001_query:
                ser.reset_input_buffer()
                ser.write(bytes.fromhex("5A 01 00 5B"))
                data = ser.read(9)
            else:
                data = ser.read(128)
            if not data:
                if mxb0001_query:
                    time.sleep(0.5)
                continue

            now = time.monotonic()
            delta_ms = 0 if last_rx is None else int((now - last_rx) * 1000)
            last_rx = now
            count += 1
            ts = dt.datetime.now().isoformat(timespec="milliseconds")
            print(
                "{} port={} delta_ms={} len={} hex={} ascii={}".format(
                    ts,
                    port,
                    delta_ms,
                    len(data),
                    hex_preview(data),
                    ascii_preview(data),
                ),
                file=out,
            )
            if mxb0001_query and len(data) == 9 and data[:2] == b"\xA5\x81":
                checksum_ok = (sum(data[:-1]) & 0xFF) == data[-1]
                temp = int.from_bytes(data[6:8], "big") / 10.0 + 0.2
                print(
                    "{} port={} mxb0001_temp={:.1f} checksum_ok={}".format(
                        ts,
                        port,
                        temp,
                        checksum_ok,
                    ),
                    file=out,
                )
            out.flush()
            if mxb0001_query:
                time.sleep(0.5)
    finally:
        ser.close()

    print("# END port={} chunks={}".format(port, count), file=out)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read-only UART probe for the MXB0001/NLE-AI800 temperature module."
    )
    parser.add_argument("--ports", nargs="*", default=DEFAULT_PORTS, help="Serial ports to probe")
    parser.add_argument("--baudrate", type=int, default=9600, help="UART baudrate")
    parser.add_argument("--timeout", type=float, default=0.2, help="Serial read timeout in seconds")
    parser.add_argument("--duration", type=float, default=30.0, help="Seconds to capture per port")
    parser.add_argument("--output", default="", help="Optional output log file")
    parser.add_argument(
        "--mxb0001-query",
        action="store_true",
        help="Actively query the MXB0001 module with 5A 01 00 5B before each read",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8") as out:
            for port in args.ports:
                probe_port(port, args.baudrate, args.timeout, args.duration, out, args.mxb0001_query)
        print("Saved UART probe log to {}".format(output_path))
        return 0

    for port in args.ports:
        probe_port(port, args.baudrate, args.timeout, args.duration, sys.stdout, args.mxb0001_query)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
