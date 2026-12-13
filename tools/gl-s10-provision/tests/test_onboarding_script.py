import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def script():
    path = Path(__file__).resolve().parents[1] / "onboard.py"
    spec = importlib.util.spec_from_file_location("gls10_onboard_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def args(tmp_path, stage):
    return ["--org", "example-org", "--mac", "02:00:00:00:00:01", "--proxy", "ble-proxy.example.invalid",
            "--env", "preview", "--name", "Test gateway", "--ssid", "Example WiFi",
            "--stage", stage, "--output-dir", str(tmp_path)]


def test_default_plan_records_registration_without_touching_hardware(script, monkeypatch, tmp_path):
    monkeypatch.setattr(script.cli, "main", lambda *a: pytest.fail("hardware accessed"))
    assert script.main(args(tmp_path, "plan")) == 0
    plan = json.loads(next(tmp_path.glob("*-plan.json")).read_text())
    assert plan["reader"]["publish_topic"] == "example-org/020000000001/reads"
    assert len(list(tmp_path.glob("*.log"))) == 1


def test_wifi_and_resume_record_steps_and_redact_secrets(script, monkeypatch, tmp_path):
    monkeypatch.setenv("MQTT_USER", "u")
    monkeypatch.setenv("MQTT_PASS", "broker-secret")
    monkeypatch.setenv("WIFI_PASS", "wifi-secret")
    calls = []

    def run(command):
        calls.append(command)
        print("test diagnostic with broker-secret and wifi-secret")
        return 3 if command[0] == "provision" else 0

    monkeypatch.setattr(script.cli, "main", run)
    assert script.main(args(tmp_path, "wifi")) == 0
    assert [c[0] for c in calls] == ["info", "provision"]
    calls.clear()
    assert script.main(args(tmp_path, "certs")) == 0
    assert [c[0] for c in calls] == ["info", "recert"]
    for path in tmp_path.iterdir():
        content = path.read_text()
        assert "broker-secret" not in content and "wifi-secret" not in content
        assert path.stat().st_mode & 0o777 == 0o600
    planned = json.loads(next(p for p in tmp_path.glob("*-plan.json")
                              if p.name.replace("-plan.json", "-certs.log") in
                              {log.name for log in tmp_path.glob("*.log")}).read_text())["commands"]
    assert [c.split()[1] for c in planned] == ["info", "recert"]
    records = [json.loads(p.read_text()) for p in tmp_path.glob("*.json") if "-plan" not in p.name]
    assert sorted(len(r["steps"]) for r in records) == [2, 2]


def test_failed_identity_check_stops_before_provisioning(script, monkeypatch, tmp_path):
    calls = []

    def missing(command):
        calls.append(command[0])
        return 1

    monkeypatch.setattr(script.cli, "main", missing)
    assert script.main(args(tmp_path, "wifi")) == 1
    assert calls == ["info"]


def test_prompt_replaces_exported_credentials_without_recording_them(script, monkeypatch, tmp_path):
    monkeypatch.setenv("MQTT_USER", "stale-user")
    monkeypatch.setenv("MQTT_PASS", "stale-password")
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "fresh-user")
    monkeypatch.setattr(script.getpass, "getpass", lambda _: "fresh-secret")

    def verify(command):
        assert script.os.environ["MQTT_USER"] == "fresh-user"
        assert script.os.environ["MQTT_PASS"] == "fresh-secret"
        return 0

    monkeypatch.setattr(script.cli, "main", verify)
    assert script.main(args(tmp_path, "verify") + ["--prompt"]) == 0
    assert all("fresh-secret" not in p.read_text() for p in tmp_path.iterdir())


def test_interactive_discovery_requires_explicit_proxy_and_gateway_selection(script, monkeypatch, tmp_path):
    monkeypatch.delenv("ESPHOME_PROXY_HOST", raising=False)
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: True)
    answers = iter(["sample-org", "preview", "2", "ready", "2"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    endpoints = [{"host": f"proxy-{n}.example.invalid", "port": 6053} for n in (1, 2)]
    monkeypatch.setattr(script.discovery, "proxies", lambda: endpoints)

    def gateways(proxy):
        assert proxy == "proxy-2.example.invalid"
        return [{"mac": "02:00:00:00:00:01", "rssi": -30},
                {"mac": "02:00:00:00:00:02", "rssi": -60}]

    monkeypatch.setattr(script.discovery, "gateways", gateways)
    selected = []
    monkeypatch.setattr(script.cli, "main", lambda command: selected.append(command) or 0)
    assert script.main(["--stage", "check", "--output-dir", str(tmp_path)]) == 0
    assert selected == [["info", "--mac", "02:00:00:00:00:02"]]
    result = json.loads(next(tmp_path.glob("*-check-result.json")).read_text())
    assert result["organization"] == "sample-org"
    assert result["discovery"]["proxy_candidates"] == endpoints


def test_default_records_directory_is_outside_the_checkout(script, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "private-state"))
    assert script.main(args(tmp_path, "plan")[:-2]) == 0
    files = list((tmp_path / "private-state/trakrf/onboarding/example-org/020000000001").glob("*.json"))
    assert len(files) == 2


def test_empty_xdg_state_home_falls_back_to_home(script, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", "")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert script.main(args(tmp_path, "plan")[:-2]) == 0
    assert len(list((tmp_path / "home/.local/state/trakrf/onboarding").rglob("*.json"))) == 2
    assert not (tmp_path / "trakrf").exists()


def test_missing_flags_in_a_noninteractive_run_fail_before_discovery(script, monkeypatch):
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(script.discovery, "proxies", lambda: pytest.fail("network accessed"))
    with pytest.raises(SystemExit) as error:
        script.main(["--stage", "check"])
    assert error.value.code == 2


def test_guided_verify_rejects_partial_env_before_invoking_native_tool(script, monkeypatch, tmp_path):
    monkeypatch.setenv("MQTT_USER", "u")
    monkeypatch.delenv("MQTT_PASS", raising=False)
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(script.cli, "main", lambda *a: pytest.fail("native credential fallback accessed"))
    assert script.main(args(tmp_path, "verify")) == 2


def test_operator_can_decline_exported_proxy_and_select_their_own(script, monkeypatch, tmp_path):
    monkeypatch.setenv("ESPHOME_PROXY_HOST", "previous-proxy.example.invalid")
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: True)
    answers = iter(["n", "2"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    endpoints = [{"host": f"proxy-{n}.example.invalid", "port": 6053} for n in (1, 2)]
    monkeypatch.setattr(script.discovery, "proxies", lambda: endpoints)

    def check(command):
        assert script.os.environ["ESPHOME_PROXY_HOST"] == "proxy-2.example.invalid"
        return 0

    monkeypatch.setattr(script.cli, "main", check)
    argv = args(tmp_path, "check")
    index = argv.index("--proxy")
    del argv[index:index + 2]
    assert script.main(argv) == 0
    record = json.loads(next(tmp_path.glob("*-check-result.json")).read_text())
    assert record["proxy"] == "proxy-2.example.invalid"
    assert record["discovery"]["proxy_source"] == "discovery"


def test_single_discovered_proxy_still_requires_operator_selection(script, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.delenv("ESPHOME_PROXY_HOST", raising=False)
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(script.discovery, "proxies", lambda: [
        {"host": "single-proxy.example.invalid", "port": 6053},
    ])
    prompts = []
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "1")
    selected = SimpleNamespace(proxy=None)
    evidence = {}
    script.resolve_proxy(selected, evidence)
    assert prompts == ["Your proxy's selection number: "]
    assert selected.proxy == "single-proxy.example.invalid"


def test_interactive_environment_proxy_requires_confirmation(script, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("ESPHOME_PROXY_HOST", "operator-proxy.example.invalid")
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: True)
    prompts = []
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "yes")
    monkeypatch.setattr(script.discovery, "proxies", lambda: pytest.fail("unexpected discovery"))
    selected = SimpleNamespace(proxy=None)
    evidence = {}
    script.resolve_proxy(selected, evidence)
    assert selected.proxy == "operator-proxy.example.invalid"
    assert evidence["proxy_source"] == "environment"
    assert "Use this proxy for this run? [y/N]" in prompts[0]


def test_explicit_operator_proxy_takes_precedence_over_exported_proxy(script, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("ESPHOME_PROXY_HOST", "previous-proxy.example.invalid")
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("explicit proxy needs no selection prompt"))
    selected = SimpleNamespace(proxy="selected-proxy.example.invalid")
    evidence = {}
    script.resolve_proxy(selected, evidence)
    assert selected.proxy == "selected-proxy.example.invalid"
    assert evidence["proxy_source"] == "argument"
