"""mk107 -- provision legacy MOKO MK107 Pro BLE gateways without MOKO's app.

  mk107 scan                                     list legacy MK107 Pros in pairing mode
  mk107 provision --mac <MAC> --env preview --ssid <ssid> --topic-base <org-slug>

`provision` writes Wi-Fi, the env's broker (TLS 8883, credentials read from the
cluster) and the topic <org-slug>/<MAC>/reads, then takes the unit out of pairing
mode so it joins Wi-Fi (LED fast blue = searching, solid blue = connected).
Long-press the unit first to put it in pairing mode. --dry-run prints the plan
and touches neither radio nor cluster.

Secrets never come from argv and are never printed: Wi-Fi password from WIFI_PASS,
the unit's BLE password from MK107_BLE_PASSWORD (default: MOKO's factory one).
Requires ESPHOME_PROXY_HOST.
Exit: 0 PASS, 1 FAIL, 2 usage, 75 radio busy.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from gls10.creds import ENVS, PORT, broker_host
from gls10.lock import RadioBusy, radio_lock
from mk107 import protocol as p


class Usage(Exception):
    pass


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="mk107", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sc = sub.add_parser("scan", help="list legacy MK107 Pros in pairing mode")
    sc.add_argument("--seconds", type=float, default=15)
    pv = sub.add_parser("provision", help="write Wi-Fi + broker + topic, then exit pairing mode")
    pv.add_argument("--mac", required=True)
    pv.add_argument("--env", choices=ENVS, required=True)
    pv.add_argument("--ssid", required=True, help="2.4 GHz network (the ESP32 has no 5 GHz)")
    pv.add_argument("--topic-base", required=True, help="the org slug, e.g. organized-chaos")
    pv.add_argument("--dry-run", action="store_true")
    return ap


def _env(name: str, default: str | None = None) -> str:
    v = os.environ.get(name, default)
    if not v:
        raise Usage(f"{name} is not set")
    return v


async def _provision(proxy: str, args, steps: list[p.Step], password: str) -> int:
    from mk107.ble import Session

    async with Session(proxy, args.mac) as s:
        frame = p.unlock(password)
        if not p.acked(frame, await s.tx(p.CHAR_PASSWORD, frame) or b""):
            print("FAIL unlock: wrong BLE password (MK107_BLE_PASSWORD)")
            return 1
        print("OK   unlocked")
        for st in steps:
            for frame in st.frames:
                if not p.acked(frame, await s.tx(p.CHAR_PARAMS, frame) or b""):
                    print(f"FAIL {st.name}: not acknowledged; nothing applied until exit, "
                          "so long-press and rerun")
                    return 1
            print(f"OK   {st.name}")
        await s.tx(p.CHAR_PARAMS, p.EXIT_CONFIG)
        print("OK   exit pairing mode: the unit now joins Wi-Fi and the broker")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        proxy = None if getattr(args, "dry_run", False) else _env("ESPHOME_PROXY_HOST")
        if args.cmd == "scan":
            from mk107.ble import scan
            with radio_lock("mk107-scan"):
                found = asyncio.run(scan(proxy, args.seconds))
            for mac, name, rssi in found:
                print(f"{p.norm_mac(mac)}  {rssi:4} dBm  {name}")
            print(f"{len(found)} legacy MK107 Pro in pairing mode")
            return 0

        mac = p.norm_mac(args.mac)
        if args.dry_run:
            user, pw, wifi, ble_pw = "<username>", "<password>", "<WIFI_PASS>", "<ble password>"
        else:
            from gls10.creds import broker_creds
            wifi = _env("WIFI_PASS")
            ble_pw = _env("MK107_BLE_PASSWORD", p.DEFAULT_PASSWORD)
            c = broker_creds(args.env)
            user, pw = c.username, c.password
        steps = p.plan(mac=mac, ssid=args.ssid, wifi_password=wifi, host=broker_host(args.env),
                       port=PORT, username=user, password=pw, topic_base=args.topic_base)
        pub, _ = p.topics(args.topic_base, mac)
        if args.dry_run:
            for st in steps:
                print(f"plan {st.name}")
            print("plan exit pairing mode")
            return 0
        with radio_lock("mk107-provision"):
            rc = asyncio.run(_provision(proxy, args, steps, ble_pw))
        if rc == 0:
            print(f"\nNext: the scan device's publish_topic must be {pub}\n"
                  "or the backend never subscribes to it.")
        return rc
    except (Usage, ValueError) as e:
        print(f"usage: {e}", file=sys.stderr)
        return 2
    except RadioBusy as e:
        print(f"radio busy: {e}", file=sys.stderr)
        return 75
    except Exception as e:  # DeviceNotFound, BLE and cluster errors: say what, exit FAIL
        print(f"FAIL {type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
