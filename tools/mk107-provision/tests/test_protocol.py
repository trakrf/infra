import pytest

from mk107 import protocol as p


def test_unlock_matches_factory_frame():
    # ED 01 01 08 "Moko4321": the frame that unlocked a v1.0.4 unit on 2026-11-29.
    assert p.unlock("Moko4321").hex().upper() == "ED0101084D6F6B6F34333231"


def test_port_is_u16_big_endian():
    assert p.short(p.KEY_PORT, (8883).to_bytes(2, "big")).hex().upper() == "ED01060222B3"


def test_exit_config():
    assert p.EXIT_CONFIG.hex() == "ed01010101"


def test_short_rejects_over_255():
    with pytest.raises(ValueError):
        p.short(p.KEY_HOST, b"x" * 256)


def test_long_single_chunk():
    assert p.long_chunks(p.LONG_USERNAME, "trakrf-mqtt") == [
        bytes([0xEE, 0x01, 0x01, 0x01, 0x00, 11]) + b"trakrf-mqtt"]


def test_long_splits_at_238_with_first_flag_and_countdown():
    chunks = p.long_chunks(p.LONG_PASSWORD, "a" * 238 + "b" * 10)
    assert [c[:6] for c in chunks] == [bytes([0xEE, 0x01, 0x02, 1, 1, 238]),
                                       bytes([0xEE, 0x01, 0x02, 0, 0, 10])]
    assert b"".join(c[6:] for c in chunks) == b"a" * 238 + b"b" * 10


@pytest.mark.parametrize("reply,ok", [
    ("ed01050101", True),    # accepted (seen live)
    ("ed01050100", False),   # rejected
    ("ed01060101", False),   # ack for another key
    ("ed0105", False),       # truncated
])
def test_acked(reply, ok):
    assert p.acked(p.text(p.KEY_HOST, "h"), bytes.fromhex(reply)) is ok


def test_long_ack_seen_live():
    frame = p.long_chunks(p.LONG_USERNAME, "u")[0]
    assert p.acked(frame, bytes.fromhex("ee01010101"))


@pytest.mark.parametrize("mac", ["40:91:51:a6:5c:96", "409151A65C96", "40-91-51-A6-5C-96"])
def test_norm_mac(mac):
    assert p.norm_mac(mac) == "409151A65C96"
    assert p.colon_mac(mac) == "40:91:51:A6:5C:96"


def test_norm_mac_rejects_garbage():
    with pytest.raises(ValueError):
        p.norm_mac("mk107-5c96")


def test_plan_order_topics_and_ends_with_connect_mode():
    steps = p.plan(mac="40:91:51:A6:5C:96", ssid="net", wifi_password="wp", host="mqtt.x",
                   port=8883, username="u", password="pw", topic_base="organized-chaos")
    keys = [s.frames[0][2] for s in steps]
    assert keys == [0x02, 0x03, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x01, 0x02, 0x04]
    assert [s.frames[0][0] for s in steps].count(0xEE) == 2
    frames = b"".join(f for s in steps for f in s.frames)
    assert b"organized-chaos/409151A65C96/reads" in frames
    assert b"organized-chaos/409151A65C96/cmd" in frames
    assert b"mk107-409151A65C96" in frames
    assert steps[-1].frames[0] == bytes.fromhex("ed01040101")


def test_plan_step_names_never_carry_secrets():
    steps = p.plan(mac="409151A65C96", ssid="net", wifi_password="WIFISECRET", host="h",
                   port=8883, username="USERSECRET", password="PASSSECRET", topic_base="o")
    names = " ".join(s.name for s in steps)
    for secret in ("WIFISECRET", "USERSECRET", "PASSSECRET"):
        assert secret not in names
