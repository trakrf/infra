"""BLE through the ESPHome proxy. Same stack and setup as moko.ble / gls10.ble.

Nothing here runs unless the caller holds the radio lock (gls10.lock).
"""

from __future__ import annotations

import asyncio

from mk107 import protocol as p


async def _scanner(proxy_host: str):
    from aioesphomeapi import APIClient
    from bleak_esphome import connect_scanner
    from habluetooth import BluetoothManager, set_manager

    mgr = BluetoothManager()
    set_manager(mgr)
    r = mgr.async_setup()
    if r is not None and hasattr(r, "__await__"):
        await r
    api = APIClient(address=proxy_host, port=6053, password="", noise_psk=None, client_info="mk107")
    await api.connect(login=True)
    cd = connect_scanner(api, await api.device_info(), available=True)
    cd.scanner.async_setup()
    mgr.async_register_scanner(cd.scanner)
    return api, cd


def _is_mk107(adv) -> bool:
    return adv.service_data.get(p.ADV_SERVICE) == bytes([p.ADV_TYPE])


async def scan(proxy_host: str, seconds: float) -> list[tuple[str, str, int]]:
    """(MAC, name, RSSI) of every legacy MK107 Pro in pairing mode."""
    api, cd = await _scanner(proxy_host)
    try:
        await asyncio.sleep(seconds)
        return sorted(((d.address.upper(), adv.local_name or "", adv.rssi)
                       for d, adv in cd.scanner.discovered_devices_and_advertisement_data.values()
                       if _is_mk107(adv)), key=lambda t: -t[2])
    finally:
        await api.disconnect()


class DeviceNotFound(Exception):
    pass


class Session:
    def __init__(self, proxy_host: str, mac: str, scan_seconds: float = 40.0):
        self.proxy_host = proxy_host
        self.mac = p.colon_mac(mac)
        self.scan_seconds = scan_seconds
        self._q: asyncio.Queue[tuple[str, bytes]] = asyncio.Queue()

    async def __aenter__(self) -> Session:
        from bleak_esphome.backend.client import ESPHomeClient

        self._api, cd = await _scanner(self.proxy_host)
        try:
            dev = None
            for _ in range(int(self.scan_seconds / 0.25)):
                for d, _adv in cd.scanner.discovered_devices_and_advertisement_data.values():
                    if d.address.upper() == self.mac:
                        dev = d
                if dev:
                    break
                await asyncio.sleep(0.25)
            if dev is None:
                raise DeviceNotFound(f"{self.mac} is not advertising (long-press it into pairing "
                                     "mode, or bring it closer to the proxy)")
            self._ble = ESPHomeClient(dev, client_data=cd, timeout=30)
            await self._ble.connect(pair=False)
            for uuid in (p.CHAR_PASSWORD, p.CHAR_PARAMS):
                await self._ble.start_notify(self._char(uuid),
                                             lambda d, u=uuid: self._q.put_nowait((u, bytes(d))))
        except BaseException:
            await self._api.disconnect()
            raise
        return self

    def _char(self, uuid: str):
        return self._ble.services.get_characteristic(uuid)

    async def tx(self, uuid: str, frame: bytes, wait: float = 3.0) -> bytes | None:
        """Write one frame; return the first reply on the same characteristic, or None."""
        while not self._q.empty():
            self._q.get_nowait()
        await self._ble.write_gatt_char(self._char(uuid), frame, response=True)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait
        while (left := deadline - loop.time()) > 0:
            try:
                u, data = await asyncio.wait_for(self._q.get(), left)
            except TimeoutError:
                break
            if u == uuid:
                return data
        return None

    async def __aexit__(self, *_exc) -> None:
        try:
            await self._ble.disconnect()
        finally:
            await self._api.disconnect()
