"""MK107 Pro legacy-firmware BLE configuration protocol (pure; no I/O).

Source: MOKO's MKScannerPro_Android at commit 4a865d7~1, the last one before the
app became a shell around prebuilt AARs (mokosupport/.../entity/ParamsKeyEnum.java,
ParamsLongKeyEnum.java, task/ParamsTask.java). Checked on a v1.0.4 unit.

These units advertise service data 0000AA03 = 0x02. MOKO's current apps
(MK107Pro-32D, Remote Gateway) filter on 0000AA0B and never list them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_U = "0000{}-0000-1000-8000-00805f9b34fb"
CHAR_PASSWORD = _U.format("aa00")
CHAR_PARAMS = _U.format("aa03")
ADV_SERVICE = _U.format("aa03")
ADV_TYPE = 0x02
DEFAULT_PASSWORD = "Moko4321"  # factory default, printed in MOKO's manual

# Short params: ED 01 <key> <len> <value>, acked ED 01 <key> 01 01.
KEY_EXIT_CONFIG = 0x01  # value 01: leave pairing mode and join Wi-Fi
KEY_WIFI_SSID = 0x02
KEY_WIFI_PASSWORD = 0x03
KEY_CONNECT_MODE = 0x04  # 0 TCP, 1 TLS (CA-signed server), 2 TLS (CA file), 3 mutual TLS
KEY_HOST = 0x05
KEY_PORT = 0x06
KEY_CLEAN_SESSION = 0x07
KEY_KEEPALIVE = 0x08
KEY_QOS = 0x09
KEY_CLIENT_ID = 0x0A
KEY_DEVICE_ID = 0x0B
KEY_SUB_TOPIC = 0x0C
KEY_PUB_TOPIC = 0x0D
# Long params: EE 01 <key> <first> <remaining> <len> <data>, <= 238 bytes a chunk.
LONG_USERNAME = 0x01
LONG_PASSWORD = 0x02
LONG_MAX = 238

CONNECT_TLS = 1


def short(key: int, value: bytes) -> bytes:
    if len(value) > 255:
        raise ValueError(f"param 0x{key:02X}: {len(value)} bytes is over 255")
    return bytes([0xED, 0x01, key, len(value)]) + value


def text(key: int, value: str) -> bytes:
    return short(key, value.encode())


def long_chunks(key: int, value: str) -> list[bytes]:
    data = value.encode()
    parts = [data[i:i + LONG_MAX] for i in range(0, len(data), LONG_MAX)] or [b""]
    return [bytes([0xEE, 0x01, key, 1 if i == 0 else 0, len(parts) - 1 - i, len(p)]) + p
            for i, p in enumerate(parts)]


def unlock(password: str) -> bytes:
    return short(0x01, password.encode())


def acked(frame: bytes, reply: bytes) -> bool:
    """A write is accepted when the reply echoes header, write flag and key, then 01 01."""
    return len(reply) >= 5 and reply[:3] == frame[:3] and reply[3:5] == b"\x01\x01"


@dataclass(frozen=True)
class Step:
    name: str
    frames: list[bytes]


_MAC = re.compile(r"^[0-9A-F]{12}$")


def norm_mac(mac: str) -> str:
    """'40:91:51:a6:5c:96' or '409151A65C96' -> '409151A65C96'."""
    m = re.sub(r"[:\-]", "", mac).upper()
    if not _MAC.match(m):
        raise ValueError(f"not a MAC: {mac!r}")
    return m


def colon_mac(mac: str) -> str:
    m = norm_mac(mac)
    return ":".join(m[i:i + 2] for i in range(0, 12, 2))


def topics(topic_base: str, mac: str) -> tuple[str, str]:
    m = norm_mac(mac)
    return f"{topic_base}/{m}/reads", f"{topic_base}/{m}/cmd"


def plan(*, mac: str, ssid: str, wifi_password: str, host: str, port: int,
         username: str, password: str, topic_base: str) -> list[Step]:
    """Every write, in the order MOKO's app sends them; exit-config is sent separately."""
    m = norm_mac(mac)
    pub, sub = topics(topic_base, m)
    one = lambda name, frame: Step(name, [frame])  # noqa: E731
    return [
        one(f"wifi ssid {ssid}", text(KEY_WIFI_SSID, ssid)),
        one("wifi password", text(KEY_WIFI_PASSWORD, wifi_password)),
        one(f"mqtt host {host}", text(KEY_HOST, host)),
        one(f"mqtt port {port}", short(KEY_PORT, port.to_bytes(2, "big"))),
        one("clean session 1", short(KEY_CLEAN_SESSION, b"\x01")),
        one("keepalive 60", short(KEY_KEEPALIVE, bytes([60]))),
        one("qos 0", short(KEY_QOS, b"\x00")),
        # Distinct per unit: the broker evicts a duplicate client id.
        one(f"client id mk107-{m}", text(KEY_CLIENT_ID, f"mk107-{m}")),
        one(f"device id {m}", text(KEY_DEVICE_ID, m)),
        one(f"subscribe {sub}", text(KEY_SUB_TOPIC, sub)),
        one(f"publish {pub}", text(KEY_PUB_TOPIC, pub)),
        Step("mqtt username", long_chunks(LONG_USERNAME, username)),
        Step("mqtt password", long_chunks(LONG_PASSWORD, password)),
        one("connect mode 1 (TLS, CA-signed server)", short(KEY_CONNECT_MODE, bytes([CONNECT_TLS]))),
    ]


EXIT_CONFIG = short(KEY_EXIT_CONFIG, b"\x01")
