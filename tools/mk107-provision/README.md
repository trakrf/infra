# mk107 — legacy MOKO MK107 Pro gateway provisioning

Sets up older MK107 Pro BLE gateways (firmware v1.0.x) over BLE, through an
ESPHome Bluetooth proxy, without MOKO's app. MOKO's current apps cannot find
these units at all (see Protocol below).

```sh
uv run mk107 --help
uv run pytest            # unit tests; no radio, cluster or network needed
```

## Procedure

Run from the main checkout, so `.env.local` supplies `WIFI_PASS`. The proxy
address lives in ble-mcp-test's `.env.local`; pass it in rather than copying it.

1. Long-press the unit until the LED changes. That puts it in BLE pairing mode.
2. Find it. The BLE MAC is the Wi-Fi MAC, and it is not printed on the unit:

   ```sh
   ESPHOME_PROXY_HOST=<proxy LAN IP> direnv exec ../.. uv run mk107 scan
   ```

3. Check the plan, then provision. `--ssid` must be a 2.4 GHz network.

   ```sh
   uv run mk107 provision --mac <MAC> --env preview --ssid <ssid> --topic-base <org-slug> --dry-run
   ESPHOME_PROXY_HOST=<proxy LAN IP> direnv exec ../.. \
     uv run mk107 provision --mac <MAC> --env preview --ssid <ssid> --topic-base <org-slug>
   ```

4. Watch the LED. Fast blue means it is searching for Wi-Fi; solid blue means it is connected.
   The broker log shows `New client connected ... as mk107-<MAC>`.
5. Point the unit's scan device at `<org-slug>/<MAC>/reads`. The backend subscribes
   only to registered topics, and picks up a change within 5 minutes.

Any step that is not acknowledged stops the run before the exit command, so the
unit stays in pairing mode. Fix the cause and rerun. If a unit ends up in a bad
state, factory-reset it with a long press and start again.

## What it writes

| Setting | Value |
|---|---|
| Wi-Fi | `--ssid`, password from `WIFI_PASS` |
| Broker | `mqtt.<env>.gke.trakrf.id:8883`, TLS against the firmware's built-in CAs (Let's Encrypt works) |
| Credentials | `trakrf-mosquitto-auth` in `trakrf-<env>`, read with kubectl at run time |
| Client id | `mk107-<MAC>`, distinct per unit because the broker evicts duplicates |
| Topics | publish `<org-slug>/<MAC>/reads`, subscribe `<org-slug>/<MAC>/cmd` |
| MQTT | clean session, keepalive 60 s, QoS 0 |

The BLE password defaults to MOKO's factory `Moko4321`. Set `MK107_BLE_PASSWORD`
if a unit has been given another one.

## Protocol

These units advertise service data `0000AA03` = `0x02`. MOKO's current apps
(MK107Pro-32D, Remote Gateway) filter on `0000AA0B`, so they never list them.
The matching protocol is in MOKO's `MKScannerPro_Android` at commit `4a865d7~1`,
the last one before the app became a shell around prebuilt AARs
(`mokosupport/.../entity/ParamsKeyEnum.java`, `ParamsLongKeyEnum.java`,
`task/ParamsTask.java`).

| Characteristic | Use |
|---|---|
| `AA00` | unlock: `ED 01 01 <len> <password>`, reply `ED 01 01 01 01` |
| `AA03` | params: write `ED 01 <key> <len> <value>`, ack `ED 01 <key> 01 01` |

Long values go as `EE 01 <key> <first> <remaining> <len> <data>`, in chunks of
up to 238 bytes. `first` is `01` on the first chunk and `remaining` counts down.

| Key | Short param | | Key | Long param |
|---|---|---|---|---|
| `01` | exit pairing mode (value `01`) | | `01` | MQTT username |
| `02` / `03` | Wi-Fi SSID / password | | `02` | MQTT password |
| `04` | connect mode: 0 TCP, 1 TLS, 2 TLS + CA file, 3 mutual TLS | | `03` | CA certificate |
| `05` / `06` | host / port (u16 BE) | | `04` / `05` | client cert / key |
| `07` / `08` / `09` | clean session / keepalive / QoS | | | |
| `0A` / `0B` | client id / device id | | | |
| `0C` / `0D` | subscribe / publish topic | | | |

The unit publishes `msg_id` 3004 scan reports and 3003 heartbeats. The platform's
`moko_mk107` parser reads them.
