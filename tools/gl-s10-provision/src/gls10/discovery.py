"""Discover ESPHome endpoints and advertising gateways without device writes."""

from __future__ import annotations

import asyncio
import inspect
import threading
import time


def proxies(seconds: float = 3) -> list[dict]:
    """Browse ESPHome native-API endpoints; selection still requires confirmation.

    mDNS does not reliably advertise Bluetooth capabilities. These are candidate
    endpoints, not a promise that every ESPHome device is a Bluetooth proxy.
    """
    from zeroconf import IPVersion, ServiceBrowser, ServiceListener, Zeroconf

    found = {}
    lock = threading.Lock()

    class Listener(ServiceListener):
        def add_service(self, zc, service_type, name):
            info = zc.get_service_info(service_type, name, timeout=1000)
            if info is None:
                return
            host = (info.server or "").rstrip(".")
            if not host:
                return
            with lock:
                found[name] = {"name": name.removesuffix("._esphomelib._tcp.local."),
                               "host": host, "port": info.port,
                               "addresses": info.parsed_addresses(IPVersion.V4Only)}

        def update_service(self, zc, service_type, name):
            self.add_service(zc, service_type, name)

        def remove_service(self, zc, service_type, name):
            with lock:
                found.pop(name, None)

    with Zeroconf(ip_version=IPVersion.V4Only) as zc:
        browser = ServiceBrowser(zc, "_esphomelib._tcp.local.", Listener())
        try:
            time.sleep(seconds)
            with lock:
                return sorted(found.values(), key=lambda item: item["host"])
        finally:
            browser.cancel()


async def scan_ble(proxy: str, seconds: float = 20) -> list:
    """Collect advertisements through a proxy; caller must hold the radio lock."""
    from aioesphomeapi import APIClient
    from bleak_esphome import connect_scanner
    from habluetooth import BluetoothManager, set_manager

    manager = BluetoothManager()
    set_manager(manager)
    result = manager.async_setup()
    if inspect.isawaitable(result):
        await result
    api = APIClient(address=proxy, port=6053, password="", noise_psk=None,
                    client_info="provisioning-discovery")
    cleanup = []
    try:
        await api.connect(login=True)
        connection = connect_scanner(api, await api.device_info(), available=True)
        cleanup.append(connection.scanner.async_setup())
        cleanup.append(manager.async_register_scanner(connection.scanner))
        await asyncio.sleep(seconds)
        return list(connection.scanner.discovered_devices_and_advertisement_data.values())
    finally:
        for callback in reversed(cleanup):
            callback()
        await api.disconnect()


def gateway_candidates(advertisements: list) -> list[dict]:
    found = []
    for device, advert in advertisements:
        name = advert.local_name or device.name or ""
        if name.upper().startswith("GL-S10"):
            found.append({"mac": device.address.upper(), "name": name, "rssi": advert.rssi})
    return sorted(found, key=lambda item: item["rssi"], reverse=True)


def gateways(proxy: str, seconds: float = 20) -> list[dict]:
    from gls10.lock import radio_lock

    with radio_lock("gateway-discovery"):
        return gateway_candidates(asyncio.run(scan_ble(proxy, seconds)))
