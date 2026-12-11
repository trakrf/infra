"""gls10 -- provision GL-S10 BLE gateways without the GL.iNet app.

  gls10 ca        --env preview               check the broker still chains to the pinned root
  gls10 info      --mac <BLE MAC>              read-only: device info + MQTT config
  gls10 provision --mac <BLE MAC> --env preview --topic-base <org-slug> [--ssid <ssid>]   (WIFI_PASS from env)
  gls10 recert    --mac <BLE MAC> --env preview --topic-base <org-slug>

A unit with a network (Ethernet) provisions in one pass. A Wi-Fi-only unit needs
two: `provision --ssid` saves MQTT + Wi-Fi and reboots it onto Wi-Fi (exit 3);
then put it back in pairing mode and run `recert`.

Secrets never come from argv and are never printed: broker credentials are read
from the cluster, the Wi-Fi password from WIFI_PASS. Requires ESPHOME_PROXY_HOST.
Exit: 0 PASS, 1 FAIL, 2 usage, 3 pass 1 of 2 done (re-pair, then recert), 75 radio busy.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from collections.abc import Callable

from gls10 import certs, creds, plan, verify
from gls10.ble import DeviceNotFound
from gls10 import protocol as p
from gls10.certserver import CertServer, lan_ip_for
from gls10.lock import RadioBusy, radio_lock

EXIT_PASS, EXIT_FAIL, EXIT_USAGE, EXIT_NEXT_PASS, EXIT_BUSY = 0, 1, 2, 3, 75
READBACK_LABELS = {p.GET_BROKER: "broker", p.GET_CLIENT_ID: "client id", p.GET_TOPICS: "topics"}


class Fail(Exception):
    pass


async def read_config(sess, say: Callable[[str], None]) -> dict[int, list[str]]:
    info = await sess.cmd(p.DEVICE_INFO)
    if info is None or not info.ok:
        raise Fail("no device-info reply")
    d = p.DeviceInfo.parse(info)
    say(f"  device: BLE {d.ble_mac}  base {d.base_mac}  firmware {d.firmware}")
    if p.client_id(d.ble_mac) != p.client_id(sess.mac):
        raise Fail(f"unit reports BLE MAC {d.ble_mac}, expected {sess.mac}")
    got: dict[int, list[str]] = {}
    for c, label in READBACK_LABELS.items():
        r = await sess.cmd(c)
        got[c] = r.fields if r is not None and r.ok else []
        say(f"  {label}: {got[c]}")
    return got


async def write_steps(sess, steps: list[plan.Step], say: Callable[[str], None]) -> None:
    for st in steps:
        r = await sess.cmd(st.cmd, st.data, wait=st.wait)
        shown = "<secret>" if st.secret else repr(st.data.decode("utf-8", "replace"))
        if r is not None and not r.ok and st.status_advisory and r.crc_ok:
            say(f"  0x{st.cmd:02x} {st.label} {shown}: status {r.body[:1].hex() or '-'} "
                f"(not decisive; the cert downloads are)")
            continue
        if r is None or not r.ok:
            why = "no reply" if r is None else f"status {r.body[:1].hex() or '-'} crc_ok={r.crc_ok}"
            raise Fail(f"0x{st.cmd:02x} {st.label} {shown}: {why}")
        say(f"  0x{st.cmd:02x} {st.label} {shown}: OK")


async def configure(sess, steps: list[plan.Step], expected: dict[int, list[str]],
                    server, fetch_timeout: float, say: Callable[[str], None],
                    watch: Callable[[str], None] | None = None) -> float:
    """Write `steps`, check read-back, wait for the cert fetch, reboot.

    With `watch`, it is called with the reads topic the unit reports before any
    write, so verification listens where the unit actually publishes.

    Returns the epoch time the reboot was sent. Raises Fail before the reboot on
    any refused write or read-back mismatch, leaving the unit in config mode.
    """
    say("== before ==")
    before = await read_config(sess, say)
    if watch is not None:
        unit_topics = before.get(p.GET_TOPICS, [])
        if len(unit_topics) >= 2 and unit_topics[1]:
            watch(unit_topics[1])
            say(f"  verify will watch the unit's own reads topic: {unit_topics[1]}")
        else:
            say("  the unit reported no reads topic; verify watches the one from --topic-base")
    say("== write ==")
    await write_steps(sess, steps, say)
    if expected:
        say("== read back ==")
        got = await read_config(sess, say)
        bad = [READBACK_LABELS[c] for c, want in expected.items() if got.get(c) != want]
        if bad:
            raise Fail(f"read-back mismatch: {', '.join(bad)}")
    if server is None:  # Wi-Fi pass 1: nothing to fetch yet
        t0 = time.time()
        await sess.cmd(p.REBOOT, wait=3)
        say("  0x22 reboot sent")
        return t0
    say(f"== cert fetch (up to {fetch_timeout:.0f}s) ==")
    if await asyncio.to_thread(server.wait_all, fetch_timeout):
        say("  unit fetched ca.crt, client.crt, client.key")
    else:
        say(f"  not yet fetched (got {sorted(server.fetched)}); rebooting and still waiting")
    t0 = time.time()
    await sess.cmd(p.REBOOT, wait=3)  # the unit drops BLE; a missing reply is expected
    say("  0x22 reboot sent")
    return t0


def _topic_base(value: str) -> str:
    """One MQTT topic level: it becomes the first segment of the unit's topics."""
    if not value or any(c in value for c in "/+#") or any(c.isspace() for c in value):
        raise argparse.ArgumentTypeError("must be one topic level, like an org slug")
    return value


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="gls10", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="action", required=True)
    ca = sub.add_parser("ca", help="check the broker's chain leads to the root units pin")
    ca.add_argument("--env", choices=creds.ENVS, required=True)
    for name in ("info", "provision", "recert"):
        sp = sub.add_parser(name)
        sp.add_argument("--mac", required=True, help="BLE MAC (base MAC + 2)")
        sp.add_argument("--scan-seconds", type=float, default=20)
        if name == "info":
            continue
        sp.add_argument("--env", choices=creds.ENVS, required=True)
        sp.add_argument("--serve-ip", help="LAN IP to serve certs on (default: route to proxy)")
        sp.add_argument("--serve-port", type=int, default=0)
        sp.add_argument("--fetch-timeout", type=float, default=60)
        sp.add_argument("--verify-timeout", type=float, default=180)
        sp.add_argument("--topic-base", required=True, type=_topic_base,
                        help="the org slug, e.g. example-org")
        if name == "provision":
            sp.add_argument("--ssid", help="also join this Wi-Fi; password from env WIFI_PASS")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    mask = creds.Masker()

    def say(s: str) -> None:
        print(mask(s), flush=True)

    try:
        if args.action == "ca":
            _, inter = certs.bundle_for(creds.broker_host(args.env))
            say(f"{creds.broker_host(args.env)} is signed by {certs.describe(inter)}")
            say(f"which chains to the pinned {certs.describe(certs.ROOT_YE)}")
            return EXIT_PASS
        proxy = os.environ.get("ESPHOME_PROXY_HOST")
        if not proxy:
            say("ESPHOME_PROXY_HOST is not set")
            return EXIT_USAGE
        if args.action == "info":
            return asyncio.run(_info(args, proxy, say))
        return _write(args, proxy, mask, say)
    except RadioBusy as e:
        say(str(e))
        return EXIT_BUSY
    except (Fail, DeviceNotFound, certs.CertError) as e:
        say(f"FAIL: {e}")
        return EXIT_FAIL


async def _info(args, proxy: str, say) -> int:
    from gls10.ble import Session

    with radio_lock("gls10-info"):
        async with Session(proxy, args.mac, args.scan_seconds) as sess:
            say(f"found {sess.mac} rssi={sess.rssi}")
            await read_config(sess, say)
    return EXIT_PASS


def _write(args, proxy: str, mask: creds.Masker, say) -> int:
    from gls10.ble import Session

    cid = p.client_id(args.mac)
    bc = creds.broker_creds(args.env)
    mask.add(bc.password)
    wifi = None
    if getattr(args, "ssid", None):
        pw = os.environ.get("WIFI_PASS")
        if not pw:
            say("--ssid needs the Wi-Fi password in env WIFI_PASS")
            return EXIT_USAGE
        mask.add(pw)
        wifi = (args.ssid, pw)

    if wifi:
        return _wifi_pass1(args, proxy, bc, cid, wifi, say)

    bundle, inter = certs.bundle_for(bc.host)
    say(f"ca.crt: {certs.describe(certs.ROOT_YE)}")
    say(f"  broker intermediate {certs.describe(inter)} chains to it")
    serve_ip = args.serve_ip or lan_ip_for(proxy)

    with CertServer(bundle, host=serve_ip, port=args.serve_port) as server:
        say(f"serving certs at {server.base_url}")
        if args.action == "provision":
            steps = plan.provision(bc.uri, cid, args.topic_base, server.base_url)
            expected = plan.expected_config(bc.uri, cid, args.topic_base)
            reads_topic = p.topics(args.topic_base, cid)[1]
        else:
            steps, expected = plan.recert(server.base_url), {}
            # Only a fallback: configure() switches to the topic the unit reports.
            reads_topic = p.topics(args.topic_base, cid)[1]

        try:
            with verify.ReadsWatcher(bc, reads_topic) as watcher:
                with radio_lock(f"gls10-{args.action}"):
                    watch = watcher.watch if args.action == "recert" else None
                    t0 = asyncio.run(_ble(Session(proxy, args.mac, args.scan_seconds), steps,
                                          expected, server, args.fetch_timeout, say, watch))
                say(f"== verify on {bc.host} (up to {args.verify_timeout:.0f}s) ==")
                result = verify.wait_for_unit(args.env, cid, int(t0), watcher,
                                              args.verify_timeout, say,
                                              log_check=not bc.from_env)
        finally:
            # Printed on failure too: whether the unit fetched anything is the
            # first question when a cert step goes wrong.
            for line in server.log:
                say(f"  http: {line}")
        fetched = server.fetched >= set(bundle)

    say("== result ==")
    say(f"  certs fetched:     {'yes' if fetched else 'NO'}")
    connect = "yes" if result.connect else "NO" if result.log_checked else "not checked"
    say(f"  broker connect:    {connect}")
    say(f"  reads after it:    {result.reads}")
    if watcher.error:
        say(f"  {watcher.error}")
    ok = fetched and result.passed
    say(f"{'PASS' if ok else 'FAIL'} {cid}")
    return EXIT_PASS if ok else EXIT_FAIL


def _wifi_pass1(args, proxy: str, bc: creds.BrokerCreds, cid: str,
                wifi: tuple[str, str], say) -> int:
    from gls10.ble import Session

    steps = plan.wifi_join(bc.uri, cid, args.topic_base, wifi)
    expected = plan.expected_config(bc.uri, cid, args.topic_base)
    with radio_lock("gls10-provision-wifi"):
        asyncio.run(_ble(Session(proxy, args.mac, args.scan_seconds), steps, expected,
                         None, 0, say))
    say("== pass 1 of 2 done ==")
    say(f"  MQTT settings and Wi-Fi {wifi[0]!r} saved; the unit is rebooting to join Wi-Fi.")
    say("  It cannot fetch certs until it is on the network. Put it back in pairing mode")
    say("  (hold Reset while powering on), then run:")
    say(f"    gls10 recert --mac {p.colon_mac(args.mac)} --env {args.env} "
        f"--topic-base {args.topic_base}")
    return EXIT_NEXT_PASS


async def _ble(sess, steps, expected, server, fetch_timeout, say, watch=None) -> float:
    async with sess:
        say(f"found {sess.mac} rssi={sess.rssi}")
        return await configure(sess, steps, expected, server, fetch_timeout, say, watch)


if __name__ == "__main__":
    sys.exit(main())
