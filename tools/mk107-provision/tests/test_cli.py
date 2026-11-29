from mk107.cli import main

ARGS = ["provision", "--mac", "40:91:51:A6:5C:96", "--env", "preview", "--ssid", "net",
        "--topic-base", "organized-chaos"]


def test_dry_run_needs_no_radio_cluster_or_secrets(capsys, monkeypatch):
    for v in ("ESPHOME_PROXY_HOST", "WIFI_PASS"):
        monkeypatch.delenv(v, raising=False)
    assert main(ARGS + ["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "plan mqtt host mqtt.preview.gke.trakrf.id" in out
    assert "plan publish organized-chaos/409151A65C96/reads" in out
    assert out.rstrip().endswith("plan exit pairing mode")


def test_bad_mac_is_usage(capsys):
    assert main(["provision", "--mac", "nope", "--env", "preview", "--ssid", "n",
                 "--topic-base", "o", "--dry-run"]) == 2


def test_missing_proxy_is_usage(capsys, monkeypatch):
    monkeypatch.delenv("ESPHOME_PROXY_HOST", raising=False)
    assert main(ARGS) == 2
    assert "ESPHOME_PROXY_HOST" in capsys.readouterr().err


def test_missing_wifi_pass_is_usage(capsys, monkeypatch):
    monkeypatch.setenv("ESPHOME_PROXY_HOST", "proxy")
    monkeypatch.delenv("WIFI_PASS", raising=False)
    assert main(ARGS) == 2
    assert "WIFI_PASS" in capsys.readouterr().err
