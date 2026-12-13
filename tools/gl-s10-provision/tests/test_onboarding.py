import json
import shlex
from contextlib import nullcontext

import pytest

from gls10 import cli, creds

MAC = "02:00:00:00:00:01"


def test_plan_needs_no_proxy_credentials_or_network(monkeypatch, capsys):
    monkeypatch.delenv("ESPHOME_PROXY_HOST", raising=False)
    monkeypatch.setattr(creds, "broker_creds", lambda *a, **kw: pytest.fail("credentials accessed"))
    assert cli.main(["plan", "--mac", MAC, "--env", "preview", "--topic-base", "example-org",
                     "--ssid", "Wi-Fi with spaces", "--name", "Reception"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["reader"] == {
        "name": "Reception", "type": "gl_s10", "transport": "mqtt",
        "publish_topic": "example-org/020000000001/reads", "model": "GL-S10", "is_active": True,
    }
    provision = cli._parser().parse_args(shlex.split(plan["commands"][1])[1:])
    recert = cli._parser().parse_args(shlex.split(plan["commands"][2])[1:])
    assert provision.ssid == "Wi-Fi with spaces"
    assert recert.topic_base == provision.topic_base == "example-org"


@pytest.mark.parametrize("action", ["plan", "verify"])
def test_missing_org_is_refused_before_any_network(action):
    with pytest.raises(SystemExit) as error:
        cli.main([action, "--mac", MAC, "--env", "preview"])
    assert error.value.code == 2


@pytest.mark.parametrize("slug", ["example-org/", "#", "+", "example-org/other", "Example Org"])
def test_mqtt_wildcards_and_topic_paths_are_not_organization_slugs(slug):
    with pytest.raises(SystemExit) as error:
        cli.main(["plan", "--mac", MAC, "--env", "preview", "--topic-base", slug])
    assert error.value.code == 2


def test_env_credentials_drive_wifi_pass_without_kubectl(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ESPHOME_PROXY_HOST", "proxy.example")
    monkeypatch.setenv("MQTT_USER", "onboarding-user")
    monkeypatch.setenv("MQTT_PASS", "broker-secret")
    monkeypatch.setenv("WIFI_PASS", "wifi-secret")
    monkeypatch.setenv("BLE_MCP_RADIO_LOCK", str(tmp_path / "radio.lock"))
    written = []

    async def fake_ble(sess, steps, expected, server, fetch_timeout, say):
        written.extend(steps)
        assert expected[cli.p.GET_TOPICS][1] == "example-org/020000000001/reads"
        return 0.0

    monkeypatch.setattr(cli, "_ble", fake_ble)
    monkeypatch.setattr(cli.verify, "ReadsWatcher", lambda *a: nullcontext())
    code = cli.main(["provision", "--mac", MAC, "--env", "preview", "--topic-base", "example-org",
                     "--ssid", "home"])
    output = capsys.readouterr().out
    assert code == cli.EXIT_NEXT_PASS
    assert "credentials: environment; verification: reads" in output
    assert b"onboarding-user:broker-secret" in written[0].data
    assert "broker-secret" not in output and "wifi-secret" not in output


def test_bad_broker_login_aborts_wifi_pass_before_any_ble_write(monkeypatch, capsys):
    monkeypatch.setenv("ESPHOME_PROXY_HOST", "proxy.example")
    monkeypatch.setenv("MQTT_USER", "u")
    monkeypatch.setenv("MQTT_PASS", "bad-secret")
    monkeypatch.setenv("WIFI_PASS", "wifi-secret")

    def rejected(*args):
        raise cli.verify.VerificationError("verifier could not connect: Not authorized")

    monkeypatch.setattr(cli.verify, "ReadsWatcher", rejected)
    monkeypatch.setattr(cli, "_wifi_pass1", lambda *a: pytest.fail("wrote rejected login"))
    code = cli.main(["provision", "--mac", MAC, "--env", "preview", "--topic-base", "example-org",
                     "--ssid", "home"])
    output = capsys.readouterr().out
    assert code == cli.EXIT_FAIL
    assert "Not authorized" in output and "bad-secret" not in output


@pytest.mark.parametrize("request_seen", [False, True])
def test_missing_cert_downloads_fail_with_network_diagnostics_and_scoped_retry(
        monkeypatch, capsys, request_seen):
    from types import SimpleNamespace

    monkeypatch.setenv("ESPHOME_PROXY_HOST", "proxy.example.invalid")
    monkeypatch.setenv("MQTT_USER", "u")
    monkeypatch.setenv("MQTT_PASS", "broker-secret")
    server = SimpleNamespace(base_url="http://192.0.2.10:8080/token/",
                             fetched={"ca.crt"} if request_seen else set(),
                             log=["GET ca.crt -> 200"] if request_seen else [])
    monkeypatch.setattr(cli.certs, "bundle_for", lambda host: (
        {"ca.crt": b"CA", "client.crt": b"CRT", "client.key": b"KEY"}, object()))
    monkeypatch.setattr(cli.certs, "describe", lambda cert: "test intermediate")
    monkeypatch.setattr(cli, "lan_ip_for", lambda proxy: "192.0.2.10")
    monkeypatch.setattr(cli, "CertServer", lambda *a, **kw: nullcontext(server))
    monkeypatch.setattr(cli.verify, "ReadsWatcher", lambda *a: nullcontext(SimpleNamespace(error=None, watch=lambda topic: None)))
    monkeypatch.setattr(cli.verify, "wait_for_unit", lambda *a, **kw: cli.verify.Result(
        connect=None, reads=0, log_checked=False))

    async def configured(*args):
        return 0.0

    monkeypatch.setattr(cli, "_ble", configured)
    code = cli.main(["recert", "--mac", MAC, "--env", "preview", "--topic-base", "example-org"])
    output = capsys.readouterr().out
    assert code == cli.EXIT_FAIL
    assert ("No HTTP requests reached" in output) is not request_seen
    assert f"gls10 recert --mac {MAC} --env preview --topic-base example-org" in output
    assert "broker-secret" not in output
