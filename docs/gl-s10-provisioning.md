# GL-S10 provisioning runbook

How to take a GL.iNet GL-S10 BLE gateway from the box to publishing on a TrakRF
broker, and how to re-cert the fleet when the broker's certificate chain
changes. No GL.iNet app is involved. The tool is `tools/gl-s10-provision/`
(command `gls10`); see `tools/gl-s10-provision/README.md` for how it works.

## Before you start

- **A machine on the gateway's LAN** that can reach the ESPHome Bluetooth proxy
  and serve plain HTTP to the gateway. The gateway downloads its certs from
  this machine during the run.
- **`kubectl` pointed at the GKE cluster** (`just gcp-auth`, see `docs/ops.md`).
  The broker credentials are read from secret `trakrf-mosquitto-auth` in
  `trakrf-<env>`; they are never printed. With no cluster access, set
  `MQTT_USER` and `MQTT_PASS` instead. The run then cannot read the broker log,
  so it passes on reads alone and prints `broker connect: not checked`.
- **`uv`** installed. The first run installs Python 3.13 and the dependencies.
- **The radio is shared.** The tool takes the same flock as ble-mcp-test's
  `bin/ble-radio-lock`, and exits 75 without sending anything if another
  session holds it. Coordinate before long runs.

```sh
cd tools/gl-s10-provision
export ESPHOME_PROXY_HOST=<proxy LAN IP>   # the ESPHome Bluetooth proxy
```

## Find the BLE MAC

The unit has a base MAC printed on the label. It is also the Wi-Fi MAC. The
other MACs are fixed offsets from it:

| Interface | MAC        | Example (`C4:DE:E2:29:A1:74` base) |
|-----------|------------|------------------------------------|
| Wi-Fi     | base       | `C4:DE:E2:29:A1:74`                |
| BLE       | base + 2   | `C4:DE:E2:29:A1:76`                |
| Ethernet  | base + 3   | `C4:DE:E2:29:A1:77`                |

The BLE MAC is what `--mac` takes. It is also the unit's MQTT client id, and the
middle segment of its topics: `<org-slug>/C4DEE229A176/{cmds,reads,resps}`.

`--topic-base` is the org's slug and is required on `provision` and `recert`.
The app only accepts a scan-device topic that starts with the org slug, so a
unit written with any other prefix publishes reads that go nowhere.

Device payloads carry a `dev_wifi_sta_mac` field that stays the Wi-Fi MAC even
when the unit is on Ethernet. Identify a unit by `dev_ble_mac` or the client id,
never by `dev_wifi_sta_mac`.

## Pairing mode

Hold **Reset** while powering the unit on. It advertises as `GL-S10` and accepts
configuration over BLE. It ignores the new settings until it reboots out of
config mode. The tool's last step does that (`0x22`), so a run ends with the
unit back in normal operation.

A unit that is not in pairing mode is not advertising, and the tool fails with
`is not advertising -- is it in pairing mode?`.

## Provision a new unit

Read-only first, to confirm the right unit and a healthy link:

```sh
uv run gls10 info --mac C4:DE:E2:29:A1:76
```

Then provision it. How depends on whether the unit already has a network.

### Ethernet: one pass

```sh
uv run gls10 provision --mac C4:DE:E2:29:A1:76 --env preview --topic-base example-org
```

The run does the following, in order, and stops before the reboot if any write
is refused or reads back wrong:

1. Device info and current config (read-only).
2. Broker URI (`0x07`), client id (`0x27`), topics (`0x0a`).
3. Cert URL (`0x1a`): the unit downloads `ca.crt`, `client.crt` and `client.key`
   from a temporary HTTP server on this machine, within seconds and while still
   in config mode.
4. Read-back of broker, client id and topics against what was written.
5. Wait for the three cert downloads (`--fetch-timeout`, default 60 s), then
   reboot (`0x22`). If the downloads have not happened by the timeout, the tool
   reboots anyway, keeps serving, and reports `certs fetched: NO`.
6. Verify on the broker (`--verify-timeout`, default 180 s): the broker logs the
   client id connecting after the reboot, *and* a message arrives on its
   `reads` topic after that connect.

It prints `PASS <client id>` and exits 0, or `FAIL` and exits 1.

### Wi-Fi only: two passes

In config mode a unit saves a Wi-Fi network but does not join it. It joins only
after it reboots out of config mode. Until then it has no network, so it cannot
download its certs. An out-of-box Wi-Fi unit therefore needs two passes.

**Pass 1** saves MQTT and Wi-Fi, then reboots the unit onto Wi-Fi. The password
is read from `WIFI_PASS`, never from the command line:

```sh
WIFI_PASS='...' uv run gls10 provision --mac 0C:B8:15:8F:35:92 --env preview --topic-base example-org --ssid myssid
```

This writes broker, client id, topics and Wi-Fi (`0x01`), reads them back and
reboots. It exits 3 and prints the command for pass 2. There is nothing to
verify on the broker yet, because the unit has no certs.

**Pass 2:** put the unit back in pairing mode. It stays on Wi-Fi while in
pairing mode. Then run the cert step:

```sh
uv run gls10 recert --mac 0C:B8:15:8F:35:92 --env preview --topic-base example-org
```

This is the same as `recert` below: cert URL, downloads, reboot and broker
verify. It ends in `PASS`.

## Re-cert after a root change

The unit pins **Let's Encrypt's Root YE**, not the intermediate that signs the
broker's leaf. Every current ECDSA intermediate (YE1, YE2, YE3) chains to Root
YE, which is valid to 2045, so a routine renewal onto a different intermediate
needs nothing.

A re-cert is needed only if the broker's chain stops leading to Root YE: a
switch to an RSA key (which chains to Root YR), or Let's Encrypt retiring the
root. Check after a renewal, or whenever units drop off together:

```sh
uv run gls10 ca --env preview
```

It names the broker's intermediate and confirms it chains to the pinned root,
or fails with `units pinned to it will not connect`. In that case the root
pinned in `certs.py` must change first, and then each unit is re-certed:

```sh
uv run gls10 recert --mac C4:DE:E2:29:A1:76 --env preview --topic-base example-org
```

`recert` writes only the cert URL, then reboots and verifies, exactly as above.
The unit must be in pairing mode for it, the same as for provisioning.

A unit provisioned before the tool pinned the root still holds the
intermediate it was given (today `CN=YE2`). It works until a renewal moves to
another intermediate. Re-cert it once to move it onto the root.

## Troubleshooting

- **Exit 75, `radio busy`:** another session holds the radio. The message names
  the holder. Nothing was sent.
- **Certs never fetched:** the unit could not reach `http://<this machine>:<port>/`.
  Check it is on the same LAN and nothing blocks inbound HTTP. Pick the
  interface explicitly with `--serve-ip` and the port with `--serve-port`.
- **`0x1a cert URL ...: status 01`:** on its own, nothing. Some units answer
  `0x1a` with 01 and still download all three files, so the tool goes by the
  downloads (the `http:` lines), not the status. If the downloads never come
  and it is a Wi-Fi unit, it is probably not on the network: pass 1 has not run,
  or it did not join. Check the SSID and password, then run pass 1 again. A
  freshly power-cycled unit can also need a few seconds to rejoin Wi-Fi before
  it can fetch.
- **"Execution failed" on a cert update, or the unit loses the new cert after
  a reboot:** reflash the firmware first. One unit showed "execution failed" in
  the GL.iNet app on every cert update, yet still fetched all three files and
  connected, until a power cycle put it back on its old CA (`tlsv1 alert
  unknown ca` in the broker log). A factory reset did not help. An OTA reflash
  of the same firmware (3.0.3), then Wi-Fi, broker and cert again, did.
- **Fetched, but no broker connect:** check the chain (`gls10 ca`) and
  the broker logs:
  `kubectl -n trakrf-preview logs deploy/trakrf-mosquitto -c mosquitto | grep <client id>`.
- **Connected, no reads:** the unit publishes only when it hears BLE
  advertisements, so check for nearby beacons.

## Never sent

`0x0c`/`0x0d` and `0x23`. `0x0c` writes an uplink-priority setting whose
meaning is unknown, and `0x0d` is its read. `0x23` is the GL.iNet app's
**factory reset**: it wipes the broker, topics and Wi-Fi, and it is one id away
from `0x22` reboot. The codec refuses to build any of them.

To factory-reset a unit, use the reset button in the GL.iNet app for now.
