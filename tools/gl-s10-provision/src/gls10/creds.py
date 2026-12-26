"""Broker credentials, read at run time and never displayed.

From MQTT_USER / MQTT_PASS when both are set (an operator with no cluster
access), otherwise from the cluster secret.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field

ENVS = ("preview", "stage", "prod")
SECRET = "trakrf-mosquitto-auth"
PORT = 8883


def broker_host(env: str) -> str:
    if env not in ENVS:
        raise ValueError(f"env must be one of {ENVS}, not {env!r}")
    return f"mqtt.{env}.gke.trakrf.id"


@dataclass(frozen=True)
class BrokerCreds:
    username: str
    password: str = field(repr=False)
    host: str
    from_env: bool = False  # no cluster access: verify cannot read the broker log
    port: int = PORT
    tls: bool = True  # False only for a demo box's own plaintext broker

    @property
    def uri(self) -> str:
        return f"{self._scheme}://{self.username}:{self.password}@{self.host}:{self.port}"

    def __str__(self) -> str:
        return f"{self._scheme}://{self.username}:<MASKED>@{self.host}:{self.port}"

    @property
    def _scheme(self) -> str:
        return "mqtts" if self.tls else "mqtt"


def edge_creds(broker: str) -> BrokerCreds:
    """A demo box's broker, HOST[:PORT] (default 1883, plaintext); login from env only."""
    host, _, port = broker.partition(":")
    user, pw = os.environ.get("MQTT_USER"), os.environ.get("MQTT_PASS")
    if not (user and pw):
        raise ValueError("a demo-box broker needs MQTT_USER and MQTT_PASS in the environment")
    return BrokerCreds(user, pw, host, from_env=True, port=int(port or 1883), tls=False)


def _kubectl(argv: list[str]) -> str:
    return subprocess.run(argv, check=True, capture_output=True, text=True).stdout


def broker_creds(env: str, runner: Callable[[list[str]], str] = _kubectl) -> BrokerCreds:
    host = broker_host(env)
    user, pw = os.environ.get("MQTT_USER"), os.environ.get("MQTT_PASS")
    if user and pw:
        return BrokerCreds(user, pw, host, from_env=True)
    raw = runner(["kubectl", "-n", f"trakrf-{env}", "get", "secret", SECRET, "-o", "json"])
    data = json.loads(raw)["data"]
    dec = lambda k: base64.b64decode(data[k]).decode()  # noqa: E731
    return BrokerCreds(dec("username"), dec("password"), host)


class Masker:
    """Replace every registered secret in a string. Applied to all device output."""

    def __init__(self) -> None:
        self._secrets: list[str] = []

    def add(self, secret: str) -> None:
        if secret:
            self._secrets.append(secret)
            self._secrets.sort(key=len, reverse=True)

    def __call__(self, text: str) -> str:
        for s in self._secrets:
            text = text.replace(s, "<MASKED>")
        # A broker URI read back from a unit may carry a password we never loaded.
        return _URI_PASSWORD.sub(r"\1<MASKED>@", text)


_URI_PASSWORD = re.compile(r"(://[^:/@\s]*:)[^@\s]+@")
