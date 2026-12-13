import importlib.util
from pathlib import Path
from types import SimpleNamespace


def test_discovery_lists_only_candidates_and_orders_by_signal():
    path = Path(__file__).resolve().parents[1] / "discover.py"
    spec = importlib.util.spec_from_file_location("badge_discovery", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def advert(mac, name, rssi, data=None):
        return (SimpleNamespace(address=mac, name=name),
                SimpleNamespace(local_name=name, rssi=rssi, service_data=data or {}))

    rows = module.candidates([
        advert("AA0000000001", "Notify", -70),
        advert("AA0000000002", "Renamed badge", -50, {"0000feab-0000": b"\x40\x00"}),
        advert("AA0000000003", "Unrelated phone", -30),
        advert("AA0000000004", "Other", -20, {"0000feab-0000": b"\x20"}),
    ], {"notify", "trakrf"})
    assert [row["mac"] for row in rows] == ["AA0000000002", "AA0000000001"]
    assert rows[0]["evidence"] == "Moko device-info frame"
