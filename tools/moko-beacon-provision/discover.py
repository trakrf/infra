#!/usr/bin/env python3
"""Find candidate Notify/Moko badges through the proxy without connecting to tags.

From this tool's directory: uv run python discover.py --proxy ble-proxy.example.invalid
Candidates must be confirmed with moko-beacon read before applying a profile.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path

from aioesphomeapi import APIConnectionError

from gls10.lock import RadioBusy, radio_lock
from gls10 import discovery


def candidates(discovered, names):
    rows = []
    for device, advert in discovered:
        name = advert.local_name or device.name or ""
        info = any(uuid.lower().startswith("0000feab-") and data[:1] == b"\x40"
                   for uuid, data in advert.service_data.items())
        if name.casefold() in names or info:
            rows.append({"mac": device.address.upper(), "name": name,
                         "rssi": advert.rssi,
                         "evidence": "Moko device-info frame" if info else "advertised name"})
    return sorted(rows, key=lambda row: row["rssi"], reverse=True)


async def scan(proxy, seconds, names):
    return candidates(await discovery.scan_ble(proxy, seconds), names)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proxy", default=os.environ.get("ESPHOME_PROXY_HOST"))
    parser.add_argument("--seconds", type=float, default=20)
    parser.add_argument("--name", action="append", default=["Notify", "TrakRF"])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not args.proxy:
        parser.error("--proxy or ESPHOME_PROXY_HOST is required")
    if not 1 <= args.seconds <= 60:
        parser.error("--seconds must be between 1 and 60")
    try:
        with radio_lock("badge-discovery"):
            found = asyncio.run(scan(args.proxy, args.seconds, {n.casefold() for n in args.name}))
    except RadioBusy as error:
        print(str(error))
        return 75
    except APIConnectionError as error:
        print(f"FAIL: cannot scan through proxy {args.proxy}: {error}")
        return 1
    report = {"proxy": args.proxy, "scan_seconds": args.seconds, "candidates": found,
              "next_step": "Confirm the badge MAC with moko-beacon read; discovery does not prove model or ownership."}
    text = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(text)
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
