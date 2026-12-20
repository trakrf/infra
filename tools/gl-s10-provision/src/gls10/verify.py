"""Broker-side proof that a unit came up: PASS needs both

  1. the broker logging `New client connected ... as <client id>` after the
     reboot was sent (the unit's TLS + auth worked), and
  2. at least one message on the unit's reads topic (it is publishing). For a
     recert that is the topic the unit itself reports, not one rebuilt from
     --topic-base, so a wrong --topic-base cannot turn a working unit into FAIL.

The explicit reads mode needs a fresh, non-retained GL-S10 message identifying
this unit on its exact topic. It proves publishing, not an independently logged
client connection: another authorized publisher could impersonate the payload.
"""

from __future__ import annotations

import re
import json
import secrets
import ssl
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from gls10.creds import BrokerCreds

_CONNECT = re.compile(r"^(\d+): New client connected from (\S+) as (\S+) ")


class VerificationError(Exception):
    pass


@dataclass(frozen=True)
class Connect:
    at: int
    peer: str


@dataclass(frozen=True)
class Result:
    connect: Connect | None
    reads: int
    log_checked: bool = True

    @property
    def passed(self) -> bool:
        return self.reads > 0 and (self.connect is not None or not self.log_checked)


def is_unit_read(msg, cid: str) -> bool:
    """Ignore stale retained messages, foreign devices and malformed payloads."""
    if msg.retain:
        return False
    try:
        payload = json.loads(msg.payload)
    except (ValueError, UnicodeDecodeError):
        return False
    return (isinstance(payload, dict)
            and str(payload.get("dev_ble_mac", "")).replace(":", "").upper() == cid
            # an empty batch still proves the unit publishes: no badges in range is normal
            and isinstance(payload.get("dev_list"), list))


def find_connect(log: str, cid: str, since: int) -> Connect | None:
    for line in log.splitlines():
        m = _CONNECT.match(line)
        if m and m.group(3) == cid and int(m.group(1)) >= since:
            return Connect(at=int(m.group(1)), peer=m.group(2))
    return None


def broker_log(env: str, since: int) -> str:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(since - 5))
    return subprocess.run(
        ["kubectl", "-n", f"trakrf-{env}", "logs", "deploy/trakrf-mosquitto",
         "-c", "mosquitto", f"--since-time={stamp}"],
        check=True, capture_output=True, text=True,
    ).stdout


class ReadsWatcher:
    """Subscribe to the unit's reads topic over TLS 1.2 as a distinct client id."""

    def __init__(self, creds: BrokerCreds, topic: str):
        self.topic = topic
        import paho.mqtt.client as mqtt

        self.arrivals: list[float] = []  # epoch seconds
        self.error: str | None = None
        self._lock = threading.Lock()
        self._ready = threading.Event()
        cid = topic.split("/")[-2]
        self._c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                              client_id=f"gls10-verify-{secrets.token_hex(3)}")
        self._c.username_pw_set(creds.username, creds.password)
        if creds.tls:
            self._c.tls_set(tls_version=ssl.PROTOCOL_TLSv1_2)

        def on_connect(client, _ud, _flags, rc, _props):
            if rc.is_failure:
                self.error = f"verifier could not connect: {rc}"
                self._ready.set()
            else:
                client.subscribe(self.topic, qos=0)

        def on_subscribe(_client, _ud, _mid, reasons, _props):
            if any(reason.is_failure for reason in reasons):
                self.error = "verifier subscription was refused; check broker ACLs for this org topic"
            self._ready.set()

        def on_message(_client, _ud, msg):
            if msg.topic != self.topic or not is_unit_read(msg, cid):  # self.topic: watch() may move it
                return
            with self._lock:
                self.arrivals.append(time.time())

        self._c.on_connect = on_connect
        self._c.on_subscribe = on_subscribe
        self._c.on_message = on_message
        self._host, self._port = creds.host, creds.port

    def watch(self, topic: str) -> None:
        """Switch to `topic`. Called before the reboot, so no reads are missed."""
        if topic == self.topic:
            return
        old, self.topic = self.topic, topic
        if self._c.is_connected():
            self._c.unsubscribe(old)
            self._c.subscribe(topic, qos=0)
        # Not connected yet: on_connect subscribes to self.topic.

    def reads_since(self, t: float) -> int:
        with self._lock:
            return sum(1 for a in self.arrivals if a >= t)

    def __enter__(self) -> ReadsWatcher:
        self._c.connect(self._host, self._port, keepalive=60)
        self._c.loop_start()
        if not self._ready.wait(15) or self.error:
            self._c.disconnect()
            self._c.loop_stop()
            raise VerificationError(self.error or "verifier timed out waiting for the topic subscription")
        return self

    def __exit__(self, *exc) -> None:
        self._c.disconnect()
        self._c.loop_stop()


def wait_for_unit(env: str, cid: str, since: int, watcher: ReadsWatcher, timeout: float,
                  say: Callable[[str], None], poll: float = 5.0,
                  log_check: bool = True) -> Result:
    """Poll until the unit has connected since `since` and published after connecting.

    With `log_check=False`, poll until it has published since `since`.
    """
    deadline = time.monotonic() + timeout
    if not log_check:
        say("  broker log not checked: going by reads only")
        while True:
            reads = watcher.reads_since(since)
            if reads or time.monotonic() >= deadline or watcher.error:
                return Result(connect=None, reads=reads, log_checked=False)
            time.sleep(poll)
    connect: Connect | None = None
    while True:
        if connect is None:
            connect = find_connect(broker_log(env, since), cid, since)
            if connect:
                say(f"  broker: {cid} connected from {connect.peer} "
                    f"(+{connect.at - since}s after reboot)")
        # Log stamps are whole seconds; allow one second of skew.
        reads = watcher.reads_since(connect.at - 1) if connect else 0
        if (connect and reads) or time.monotonic() >= deadline or watcher.error:
            return Result(connect=connect, reads=reads)
        time.sleep(poll)
