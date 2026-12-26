#!/usr/bin/env python3
"""Repeatable GL-S10 onboarding with a local plan, transcript and checkpoints.

Interactive discovery and setup:
  uv run python onboard.py --stage all

Supply flags for unattended stages; load credentials locally with uv --env-file.

Default stage is plan: no hardware, credentials or network needed. Configuration
mode and TrakRF registration remain explicit manual steps. No secrets are saved.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import getpass
import json
import os
from pathlib import Path
import sys

from gls10 import cli, creds, discovery, protocol
from gls10.lock import RadioBusy


class Tee:
    def __init__(self, stream, log, mask):
        self.stream, self.log, self.mask = stream, log, mask

    def write(self, value):
        safe = self.mask(value)
        self.stream.write(safe)
        self.log.write(safe)
        return len(value)

    def flush(self):
        self.stream.flush()
        self.log.flush()


def parser():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--org", type=cli.org_slug,
                    help="your organization's short identifier, e.g. example-org; prompted if omitted")
    ap.add_argument("--mac", type=protocol.colon_mac, help="gateway BLE MAC; discovered for hardware stages")
    ap.add_argument("--env", choices=creds.ENVS, help="broker environment; prompted if omitted")
    ap.add_argument("--proxy", help="your proxy's hostname/IP for this run; otherwise discover or confirm the environment")
    ap.add_argument("--ssid")
    ap.add_argument("--name")
    ap.add_argument("--stage", choices=("plan", "check", "verify", "wifi", "certs", "all"), default="plan")
    ap.add_argument("--prompt", action="store_true",
                    help="prompt locally for credentials/passwords even if exported already")
    ap.add_argument("--serve-ip", help="Mac LAN address reachable by the gateway")
    ap.add_argument("--serve-port", type=int)
    ap.add_argument("--output-dir", type=Path, help="directory for plan, transcript and checkpoints")
    return ap


def ask(prompt, validator=str):
    if not sys.stdin.isatty():
        raise ValueError(f"{prompt.rstrip(': ')} is required; supply its command-line flag")
    value = input(prompt).strip()
    if not value:
        raise ValueError("a nonempty value is required")
    return validator(value)


def choose(rows, label, value_key, prompt="Selection number: "):
    print(f"Discovered {label} candidates; select the intended device explicitly:")
    for index, row in enumerate(rows, 1):
        print(f"  {index}. {row}")
    selected = ask(prompt, int)
    if not 1 <= selected <= len(rows):
        raise ValueError("selection is outside the candidate list")
    return rows[selected - 1][value_key]


def resolve_proxy(args, evidence):
    print("Use your own ESPHome Bluetooth proxy, or one you are authorized to use.")
    print("Discovery finds reachable devices; it does not identify their owners.")
    if args.proxy:
        evidence["proxy_source"] = "argument"
    else:
        configured = os.environ.get("ESPHOME_PROXY_HOST")
        use_configured = bool(configured) and not sys.stdin.isatty()
        if configured and sys.stdin.isatty():
            reply = input(f"ESPHOME_PROXY_HOST is {configured}. Use this proxy for this run? [y/N]: ")
            use_configured = reply.strip().lower() in ("y", "yes")
        if use_configured:
            args.proxy = configured
            evidence["proxy_source"] = "environment"
        else:
            if not sys.stdin.isatty():
                raise ValueError("--proxy or ESPHOME_PROXY_HOST is required for unattended hardware stages")
            print("Searching mDNS for ESPHome native-API endpoints (Bluetooth capability is not guaranteed).")
            endpoints = [row for row in discovery.proxies() if row["port"] == 6053]
            evidence["proxy_candidates"] = endpoints
            if endpoints:
                args.proxy = choose(endpoints, "ESPHome", "host", "Your proxy's selection number: ")
                evidence["proxy_source"] = "discovery"
            else:
                args.proxy = ask("Your proxy's hostname/IP: ")
                evidence["proxy_source"] = "manual"
    print(f"Proxy for this run: {args.proxy} ({evidence['proxy_source']})")


def resolve_inputs(args):
    evidence = {}
    if not args.org:
        print('The org slug is your organization\'s short identifier, such as "example-org".')
    args.org = args.org or ask("Organization slug: ", cli.org_slug)
    args.env = args.env or ask("Environment (preview/stage/prod): ")
    if args.env not in creds.ENVS:
        raise ValueError("environment must be preview, stage or prod")
    hardware = args.stage not in ("plan", "verify")
    if hardware:
        resolve_proxy(args, evidence)
    if not args.mac:
        if hardware:
            if not sys.stdin.isatty():
                raise ValueError("--mac is required for unattended hardware stages")
            print("Put the GL-S10 in configuration mode near the selected proxy before scanning.")
            if ask('Type "ready" to scan: ').lower() != "ready":
                raise ValueError('type "ready" when the device is prepared')
            gateways = discovery.gateways(args.proxy)
            evidence["gateway_candidates"] = gateways
            if gateways:
                args.mac = choose(gateways, "GL-S10", "mac")
            else:
                print("No GL-S10 candidates found. Check pairing mode, power and range.")
        args.mac = protocol.colon_mac(args.mac or ask("Gateway BLE MAC: "))
    if args.stage in ("wifi", "all"):
        args.ssid = args.ssid or ask("Wi-Fi SSID: ")
    if not args.name:
        args.name = (ask("Reader name: ") if sys.stdin.isatty() and args.stage in ("plan", "wifi", "all")
                     else f"GL-S10 {protocol.client_id(args.mac)}")
    return evidence


def local_value(key: str, prompt: str, *, secret=False, force=False) -> str:
    if os.environ.get(key) and not force:
        return os.environ[key]
    if not sys.stdin.isatty():
        raise ValueError(f"{key} is missing; load it with uv run --env-file or run interactively")
    value = getpass.getpass(prompt) if secret else input(prompt)
    if not value:
        raise ValueError(f"{key} must not be empty")
    os.environ[key] = value
    return value


def main(argv=None):
    ap = parser()
    args = ap.parse_args(argv)
    if args.stage == "all" and not sys.stdin.isatty():
        ap.error("all requires a terminal for the physical pairing pause; use wifi then certs")
    try:
        evidence = resolve_inputs(args)
    except RadioBusy as error:
        print(str(error))
        return 75
    except (ValueError, argparse.ArgumentTypeError, EOFError, OSError) as error:
        ap.error(str(error))
    except Exception as error:
        ap.error(f"discovery failed: {error}; supply --proxy and --mac for manual selection")

    if sys.platform == "darwin" and Path("/etc/ssl/cert.pem").is_file():
        os.environ.setdefault("SSL_CERT_FILE", "/etc/ssl/cert.pem")
    if args.proxy:
        os.environ["ESPHOME_PROXY_HOST"] = args.proxy

    cid = protocol.client_id(args.mac)
    state_home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")  # XDG: empty means unset
    output = args.output_dir or state_home / "trakrf/onboarding" / args.org / cid
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    transcript = output / f"{stamp}-{args.stage}.log"
    checkpoint = output / f"{stamp}-{args.stage}-result.json"
    state = {"organization": args.org, "gateway_ble_mac": args.mac, "environment": args.env,
             "proxy": args.proxy, "stage": args.stage, "steps": [],
             "transcript": str(transcript), "discovery": evidence}
    mask = creds.Masker()
    for key in ("MQTT_PASS", "WIFI_PASS", "NOTIFY_BLE_PASSWORD"):
        mask.add(os.environ.get(key, ""))

    def save():
        checkpoint.write_text(json.dumps(state, indent=2) + "\n")

    common = ["--mac", args.mac, "--env", args.env, "--topic-base", args.org]
    if args.serve_ip:
        common += ["--serve-ip", args.serve_ip]
    if args.serve_port:
        common += ["--serve-port", str(args.serve_port)]
    plan_args = cli._parser().parse_args(["plan", *common]
                                        + (["--ssid", args.ssid] if args.ssid else [])
                                        + (["--name", args.name] if args.name else []))
    plan = cli.onboarding_plan(plan_args)
    if args.stage == "certs":
        plan["commands"] = [plan["commands"][0], cli.next_command(plan_args, "recert")]
    plan_file = output / f"{stamp}-plan.json"
    for record in (transcript, checkpoint, plan_file):
        record.touch(mode=0o600)  # --output-dir may be a directory others can read
    plan_file.write_text(json.dumps(plan, indent=2) + "\n")
    state["plan"] = str(plan_file)
    save()

    with transcript.open("w") as log:
        with contextlib.redirect_stdout(Tee(sys.stdout, log, mask)), \
                contextlib.redirect_stderr(Tee(sys.stderr, log, mask)):
            print(f"Organization: {args.org}; gateway: {args.mac}; environment: {args.env}")
            print(f"Plan: {plan_file}")
            print(f"Review record: {checkpoint}")

            def step(command):
                print("\nRunning: gls10 " + " ".join(command))
                result = cli.main(command)
                state["steps"].append({"command": ["gls10", *command], "exit_code": result})
                save()
                return result

            prompted = set()

            def credentials(wifi=False):
                fields = [("MQTT_USER", "Broker username: ", False),
                          ("MQTT_PASS", "Broker password: ", True)]
                if wifi:
                    fields += [("WIFI_PASS", "Wi-Fi password: ", True)]
                for key, prompt, secret in fields:
                    value = local_value(key, prompt, secret=secret,
                                        force=args.prompt and key not in prompted)
                    prompted.add(key)
                    if secret:
                        mask.add(value)

            try:
                if args.stage == "plan":
                    print(json.dumps(plan, indent=2))
                    return 0
                if args.stage == "verify":
                    credentials()
                    return step(["verify", *common])
                # Each hardware stage starts with read-only identity/config confirmation.
                result = step(["info", "--mac", args.mac])
                if result or args.stage == "check":
                    return result
                if args.stage in ("wifi", "all"):
                    credentials(wifi=True)
                    result = step(["provision", *common, "--ssid", args.ssid])
                    if result != cli.EXIT_NEXT_PASS:
                        return result
                    if args.stage == "wifi":
                        print("Wi-Fi pass saved. Re-enter configuration mode, then use --stage certs.")
                        return 0
                    print("Allow the gateway to join Wi-Fi before re-entering configuration mode.")
                    print("Certificate downloads need a network connection from the gateway to this computer.")
                    input("Re-enter configuration mode, then press Enter when ready: ")
                    result = step(["info", "--mac", args.mac])
                    if result:
                        return result
                credentials()
                return step(["recert", *common])
            except (ValueError, EOFError, KeyboardInterrupt) as error:
                state["stopped"] = str(error) or "interrupted"
                save()
                print(f"Stopped: {state['stopped']}")
                return 2
            except Exception as error:
                state["stopped"] = mask(str(error))
                save()
                print(f"Failed: {state['stopped']}")
                return 1


if __name__ == "__main__":
    raise SystemExit(main())
