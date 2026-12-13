from types import SimpleNamespace

from gls10 import discovery


def test_gateway_discovery_excludes_other_ble_devices_and_does_not_choose_one():
    def advert(mac, name, rssi):
        return (SimpleNamespace(address=mac, name=name),
                SimpleNamespace(local_name=name, rssi=rssi))

    rows = discovery.gateway_candidates([
        advert("02:00:00:00:00:01", "GL-S10", -80),
        advert("02:00:00:00:00:02", "GL-S10", -40),
        advert("02:00:00:00:00:03", "Other device", -20),
    ])
    assert [row["mac"] for row in rows] == ["02:00:00:00:00:02", "02:00:00:00:00:01"]
