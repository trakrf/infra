from gls10 import verify
from types import SimpleNamespace
import json
import pytest

LOG = """\
1795014474: Client 0CB8151E683A already connected, closing old connection.
1795014474: New client connected from 203.0.113.7:60544 as 0CB8151E683A (p2, c1, k120, u'trakrf-mqtt').
1795014500: New client connected from 10.0.0.9:1 as gls10-verify-ab12 (p2, c1, k60, u'trakrf-mqtt').
1795014593: New client connected from 203.0.113.7:52804 as 0CB8151E683A (p2, c1, k120, u'trakrf-mqtt').
not a log line
"""


def test_finds_the_first_connect_at_or_after_t0():
    c = verify.find_connect(LOG, "0CB8151E683A", since=1795014475)
    assert c == verify.Connect(at=1795014593, peer="203.0.113.7:52804")


def test_connect_before_t0_does_not_count():
    assert verify.find_connect(LOG, "0CB8151E683A", since=1795014600) is None


def test_other_client_ids_do_not_count():
    assert verify.find_connect(LOG, "C4DEE229A176", since=0) is None


class FakeWatcher:
    error = None

    def __init__(self, arrivals):
        self.arrivals = arrivals

    def reads_since(self, t):
        return sum(1 for a in self.arrivals if a >= t)


def test_wait_passes_on_connect_then_reads(monkeypatch):
    monkeypatch.setattr(verify, "broker_log", lambda env, since: LOG)
    r = verify.wait_for_unit("preview", "0CB8151E683A", 1795014475,
                             FakeWatcher([1795014600.0]), timeout=0, say=lambda s: None, poll=0)
    assert r.passed and r.connect.at == 1795014593


def test_reads_before_the_connect_do_not_count(monkeypatch):
    monkeypatch.setattr(verify, "broker_log", lambda env, since: LOG)
    r = verify.wait_for_unit("preview", "0CB8151E683A", 1795014475,
                             FakeWatcher([1795014480.0]), timeout=0, say=lambda s: None, poll=0)
    assert not r.passed and r.reads == 0


def test_result_requires_both_connect_and_reads():
    c = verify.Connect(at=1, peer="x")
    assert verify.Result(connect=c, reads=1).passed
    assert not verify.Result(connect=None, reads=3).passed
    assert not verify.Result(connect=c, reads=0).passed


def test_reads_mode_verifies_publishing_without_inventing_a_connect(monkeypatch):
    monkeypatch.setattr(verify, "broker_log", lambda *a: pytest.fail("kubectl called"))
    result = verify.wait_for_unit("preview", "020000000001", 10.5, FakeWatcher([10.6]),
                                  timeout=0, say=lambda _: None, log_check=False)
    assert result.passed and result.connect is None and not result.log_checked


def test_reads_from_before_the_reboot_do_not_pass():
    result = verify.wait_for_unit("preview", "020000000001", 10.5, FakeWatcher([10.4]),
                                  timeout=0, say=lambda _: None, log_check=False)
    assert not result.passed


@pytest.mark.parametrize("payload,retained,expected", [
    ({"dev_ble_mac": "02:00:00:00:00:01", "dev_list": [{"mac": "ABC"}]}, False, True),
    ({"dev_ble_mac": "020000000001", "dev_list": [{"mac": "ABC"}]}, True, False),
    ({"dev_ble_mac": "OTHER", "dev_list": [{"mac": "ABC"}]}, False, False),
    ({"dev_ble_mac": "020000000001", "dev_list": []}, False, True),
    ({"dev_ble_mac": "020000000001"}, False, False),
    ([], False, False),
])
def test_only_fresh_matching_scan_messages_count(payload, retained, expected):
    msg = SimpleNamespace(payload=json.dumps(payload).encode(), retain=retained)
    assert verify.is_unit_read(msg, "020000000001") is expected


def test_watcher_rejects_wrong_topic_and_accepts_matching_message():
    from gls10.creds import BrokerCreds

    topic = "example-org/020000000001/reads"
    watcher = verify.ReadsWatcher(BrokerCreds("u", "p", "h"), topic)
    msg = SimpleNamespace(topic="another-org/020000000001/reads", retain=False,
                          payload=b'{"dev_ble_mac":"020000000001","dev_list":[{"mac":"ABC"}]}')
    watcher._c.on_message(None, None, msg)
    assert watcher.reads_since(0) == 0
    msg.topic = topic
    watcher._c.on_message(None, None, msg)
    assert watcher.reads_since(0) == 1


def test_watcher_counts_reads_on_the_topic_it_switched_to():
    from gls10.creds import BrokerCreds

    watcher = verify.ReadsWatcher(BrokerCreds("u", "p", "h"), "example-org/020000000001/reads")
    watcher.watch("trakrf.id/020000000001/reads")
    msg = SimpleNamespace(topic="trakrf.id/020000000001/reads", retain=False,
                          payload=b'{"dev_ble_mac":"020000000001","dev_list":[]}')
    watcher._c.on_message(None, None, msg)
    assert watcher.reads_since(0) == 1

def _no_log(env, since):
    raise AssertionError("broker log was read")


def test_without_the_log_reads_after_the_reboot_pass(monkeypatch):
    monkeypatch.setattr(verify, "broker_log", _no_log)
    r = verify.wait_for_unit("preview", "0CB8151E683A", 1795014475, FakeWatcher([1795014480.0]),
                             timeout=0, say=lambda s: None, poll=0, log_check=False)
    assert r.passed and r.connect is None and not r.log_checked


def test_without_the_log_reads_before_the_reboot_do_not_count(monkeypatch):
    monkeypatch.setattr(verify, "broker_log", _no_log)
    r = verify.wait_for_unit("preview", "0CB8151E683A", 1795014475, FakeWatcher([1795014470.0]),
                             timeout=0, say=lambda s: None, poll=0, log_check=False)
    assert not r.passed


class _FakeMqtt:
    def __init__(self, connected):
        self.connected, self.calls = connected, []

    def is_connected(self):
        return self.connected

    def subscribe(self, topic, qos=0):
        self.calls.append(("sub", topic))

    def unsubscribe(self, topic):
        self.calls.append(("unsub", topic))


def _watcher(topic, connected):
    w = verify.ReadsWatcher.__new__(verify.ReadsWatcher)
    w.topic, w._c = topic, _FakeMqtt(connected)
    return w


def test_watch_moves_a_live_subscription_to_the_new_topic():
    w = _watcher("trakrf.id/X/reads", connected=True)
    w.watch("org/X/reads")
    assert w.topic == "org/X/reads"
    assert w._c.calls == [("unsub", "trakrf.id/X/reads"), ("sub", "org/X/reads")]


def test_watch_before_connect_only_changes_what_on_connect_subscribes():
    w = _watcher("trakrf.id/X/reads", connected=False)
    w.watch("org/X/reads")
    assert w.topic == "org/X/reads" and w._c.calls == []


def test_watch_the_same_topic_is_a_no_op():
    w = _watcher("org/X/reads", connected=True)
    w.watch("org/X/reads")
    assert w._c.calls == []
