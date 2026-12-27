# GL-S10 provisioning runbook

How to take a GL.iNet GL-S10 BLE gateway from the box to publishing on a TrakRF
broker, and how to re-cert the fleet when the broker's certificate chain
changes. No GL.iNet app is involved. The tool is `tools/gl-s10-provision/`
(command `gls10`); see `tools/gl-s10-provision/README.md` for how it works.

## Before you start

- **A machine on the gateway's LAN** that can reach the ESPHome Bluetooth proxy
  and serve plain HTTP to the gateway. The gateway downloads its certs from
  this machine during the run.
- **Broker credentials:** either `MQTT_USER` and `MQTT_PASS` loaded locally, or
  `kubectl` access to secret `trakrf-mosquitto-auth` in `trakrf-<env>`.
  With both environment variables set, verification observes publishing without
  reading cluster logs. Otherwise the native tool uses the cluster. The guided
  workflow collects both values before invoking it. Credentials are never printed.
- **The exact TrakRF organization slug.** The guided workflow requires it and
  supplies `--topic-base` on both passes. Native commands require that flag.
  Register the reader under the same organization and exact reads topic.
- **`uv`** installed. The first run installs Python 3.13 and the dependencies.
- **The radio is shared.** The tool takes the same flock as ble-mcp-test's
  `bin/ble-radio-lock`, and exits 75 without sending anything if another
  session holds it. Coordinate before long runs.

```sh
cd tools/gl-s10-provision
export ESPHOME_PROXY_HOST=<proxy LAN IP>   # the ESPHome Bluetooth proxy
```

A resolvable local hostname also works and avoids a stale DHCP address. The host
running the tool must resolve and reach it. Examples below use synthetic values.

## Repeatable onboarding script

`tools/gl-s10-provision/onboard.py` records a plan, masked transcript and JSON
step results in a private state directory outside the checkout. It does
not create organizations, locations, readers or assets in TrakRF.

From `tools/gl-s10-provision`, start the guided workflow:

```sh
uv run python onboard.py --stage all
```

This flow is for Wi-Fi units. For a unit on Ethernet, use `gls10 provision`
([one pass](#ethernet-one-pass)); `--stage certs` alone does not write its broker
settings.

It asks for the organization slug and target environment, discovers ESPHome
native-API endpoints with mDNS, and requires you to select the intended proxy.
Use your own proxy, or one you are authorized to use. Each operator chooses a
proxy for the current run; there is no shared hostname/IP or owner-based default.
Discovery cannot identify a device's owner. Even a single discovered endpoint
requires selection. `--proxy` explicitly selects a host for that run. If only
`ESPHOME_PROXY_HOST` is set, an interactive run asks before using it; declining
starts discovery. Unattended runs may use that operator-supplied environment
variable. The selected host and its source are recorded privately, and the
script does not save a proxy preference to a shared config or environment file.
Give each proxy a unique hostname when preparing it so multiple team devices do
not answer to the same mDNS name. A hostname is a label, not proof of ownership.
These endpoints are candidates: mDNS alone does not prove Bluetooth capability.
It scans for advertising GL-S10s and requires an explicit device selection, then
asks for the Wi-Fi SSID and reader name. Secrets use local hidden prompts.
The SSID is case-sensitive, and GL-S10 Wi-Fi requires a 2.4 GHz network.
If mDNS is blocked or the proxy is on another subnet, enter its hostname/IP.
The current transport supports native API port 6053 without API encryption;
an encrypted/password-protected proxy requires transport support before use.

For a network-free plan, supply the inputs with flags (the address below is a
synthetic example; replace the values with your own):

```sh
uv run python onboard.py --org example-org --env preview --mac 02:00:00:00:00:12 \
  --proxy ble-proxy.example.invalid --ssid 'Example WiFi' --name 'Entry gateway'
```

The script asks locally for missing broker credentials and a hidden Wi-Fi
password. Add `--prompt` to override stale exported credentials with local
prompts. It reads the gateway first, checks broker authentication and topic
subscription before writing, saves Wi-Fi/MQTT, and pauses for you to re-enter
configuration mode before installing certificates and checking publishing.

To load existing secrets instead, use `uv run --env-file /path/to/.env.local
python onboard.py ...`. Do not assume another project's MQTT login is accepted by
preview, stage or prod. A broker rejection stops the Wi-Fi pass before configuration is
written. A subscriber login also needs read access to the org's reads topic.

Records default to `$XDG_STATE_HOME/trakrf/onboarding/`, or
`~/.local/state/trakrf/onboarding/` when the variable is unset. The per-device
directory is created with mode 0700. Records contain site/device identifiers and
must stay private; do not add them to a public repository.

Use `--stage check` for read-only gateway info; `--stage wifi` for pass 1 only;
`--stage certs` to resume pass 2 without repeating Wi-Fi; or `--stage verify` to
observe publishing without connecting to the proxy. `--output-dir` overrides the
local artifact directory. The default stage is `plan`.

The plan's `reader` object gives the fields for Settings → Readers. Assign the
gateway's antenna-1 scan point to its physical location. Badge asset tags use the
badge BLE MAC, not the gateway MAC. Confirm reception in Live Reads.

## Find the BLE MAC

**Read the label's interface name first.** If it says **BLE MAC**, use that
address directly; do not add 2. Other labels may identify the base/Wi-Fi MAC.
For the units tested by this tool, BLE is base + 2:

| Interface | MAC        | Example (`02:00:00:00:00:10` base) |
|-----------|------------|------------------------------------|
| Wi-Fi     | base       | `02:00:00:00:00:10`                |
| BLE       | base + 2   | `02:00:00:00:00:12`                |

The BLE MAC is what `--mac` takes. It is also the unit's MQTT client id, and the
middle segment of its topics: `example-org/020000000012/{cmds,reads,resps}`.
Run `info` to confirm the reported BLE/base addresses before writing. Do not
derive the BLE address from an Ethernet label without confirming the hardware.

`--topic-base` is the org's slug and is required on `plan`, `verify`, `provision` and
`recert`.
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
uv run gls10 info --mac 02:00:00:00:00:12
```

Then provision it. How depends on whether the unit already has a network.

### Ethernet: one pass

```sh
uv run gls10 provision --mac 02:00:00:00:00:12 --env preview --topic-base example-org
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
6. Verify (`--verify-timeout`, default 180 s): with cluster credentials, require
   the client-id connection log and a matching scan message after that connect.
   With environment credentials, require a matching scan message after reboot
   and explicitly report that the broker connection log was not checked.

It prints `PASS <client id>` and exits 0, or `FAIL` and exits 1.

### Wi-Fi only: two passes

In config mode a unit saves a Wi-Fi network but does not join it. It joins only
after it reboots out of config mode. Until then it has no network, so it cannot
download its certs. An out-of-box Wi-Fi unit therefore needs two passes.

**Pass 1** saves MQTT and Wi-Fi, then reboots the unit onto Wi-Fi. The password
is read from `WIFI_PASS`, never from the command line:

```sh
uv run --env-file /path/to/.env.local gls10 provision --mac 02:00:00:00:00:22 \
  --env preview --ssid myssid --topic-base example-org
```

This writes broker, client id, topics and Wi-Fi (`0x01`), reads them back and
reboots. It exits 3 and prints the command for pass 2. There is nothing to
verify on the broker yet, because the unit has no certs.

**Pass 2:** put the unit back in pairing mode. It stays on Wi-Fi while in
pairing mode. Then run the cert step:

```sh
uv run --env-file /path/to/.env.local gls10 recert --mac 02:00:00:00:00:22 \
  --env preview --topic-base example-org
```

This is the same as `recert` below: cert URL, downloads, reboot and broker
verify. It ends in `PASS`.

### Demo box: its own broker, one pass

A demo box (a ThinkPad kit) runs its own plaintext Mosquitto at
`192.168.8.10:1883` on its hotspot, with a password local to that box. `edge`
points a unit there in one pass: broker, client id, topics and, with `--ssid`,
the box's Wi-Fi. There are no certs to fetch. The login comes from
`MQTT_USER`/`MQTT_PASS` only, never the cluster:

```sh
MQTT_USER=trakrf-mqtt MQTT_PASS=... WIFI_PASS=... \
  uv run gls10 edge --mac 02:00:00:00:00:31 --broker 192.168.8.10:1883 \
  --topic-base example-org --ssid TrakRF
```

The Wi-Fi is saved, not joined, so a unit on Ethernet keeps using Ethernet and
joins the box's hotspot when it boots without a cable. Verify subscribes to
the box's broker before anything is written, so a wrong password or an
unreachable box fails without touching the unit. It then waits for reads after
the reboot.

Away from the box, `--no-verify` writes and reads back only. To verify on a
bench LAN instead, give a host there the box's address and route
`192.168.8.0/24` to it from the LAN router for the duration.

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
uv run gls10 recert --mac 02:00:00:00:00:12 --env preview --topic-base example-org
```

`recert` writes only the cert URL, then reboots and verifies, exactly as above.
The unit must be in pairing mode for it, the same as for provisioning.

A unit provisioned before the tool pinned the root still holds the
intermediate it was given (today `CN=YE2`). It works until a renewal moves to
another intermediate. Re-cert it once to move it onto the root.

## Troubleshooting

- **`Not authorized`:** the broker rejected the verifier login; no Wi-Fi settings
  were written. Obtain a valid login for the selected environment and enter it
  locally. A refusal to subscribe needs an ACL granting access to this org topic.
- **Read-only publishing check, no cluster:**
  `uv run --env-file /path/to/.env.local gls10 verify --mac 02:00:00:00:00:12 --env preview --topic-base example-org`.
  This needs no BLE/proxy access and changes no gateway settings. Retained
  messages, other device MACs, malformed payloads and unrelated topics do not
  count. An empty scan batch counts: it proves the unit publishes even with no
  badges in range. Reads prove publishing, not an independently logged client connection;
  another authorized publisher could imitate the payload.
- **Exit 75, `radio busy`:** another session holds the radio. The message names
  the holder. Nothing was sent.
- **Certs never fetched:** the unit could not reach `http://<this machine>:<port>/`.
  Check it is on the same LAN and nothing blocks inbound HTTP. Pick the
  interface explicitly with `--serve-ip` and the port with `--serve-port`.
  If the transcript contains no HTTP requests at all, confirm that the gateway
  actually joined Wi-Fi before blaming the certificate contents. A successful
  Wi-Fi settings write only confirms the settings were saved. SSID/password,
  2.4 GHz availability, signal strength and client isolation can prevent the
  subsequent download. After fixing connectivity, re-enter configuration mode
  and resume with `onboard.py --stage certs` rather than repeating provisioning.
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
