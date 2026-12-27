# Troubleshooting & FAQ

**🇬🇧 English** | [🇪🇸 Versión en Español](troubleshooting_es.md)

---

## Downloading Diagnostics & Bus Verification

To inspect the raw cached JSON payloads from `ebusd`, or to attach them to a bug report: **Settings → Devices & Services → aroTHERM & GeniaAir (eBUS) → `⋮` → Download diagnostics**. Sensitive MQTT topic details are redacted automatically.

For shareable snapshots, the [`dump_mqtt_values`](services.md#8-arotherm_genia_ebusddump_mqtt_values) and [`record_topic_changes`](services.md#9-arotherm_genia_ebusdrecord_topic_changes) actions produce anonymized captures (serial numbers masked by default) directly from Developer Tools.

If **eBUSd TCP Diagnostics** is enabled in [runtime options](configuration.md#runtime-options-configure), the coordinator also runs zero-bus-traffic `info` and CSV `find` checks over TCP, populates physical bus latency/symbol metrics, and updates **eBUS Missing CSV Devices** whenever a scanned bus address has no matching CSV file loaded.

> **Note:** Recent `ebusd` versions (24.x / 26.x) log decoding errors internally instead of publishing `ERR:` payloads onto MQTT topics, so **eBUSd TCP Diagnostics** (`find`) is the reliable way to detect missing or incompatible CSV definitions.

## Frequently Asked Questions

<details>
<summary><b>1. Why do some entities show <code>Unknown</code> for the first 30-60 seconds after restarting Home Assistant?</b></summary>

This is by design. To protect the 2400-baud bus, the coordinator waits `5.0 s` for retained MQTT messages and then queries missing registers one by one (`0.8 s` apart). All active sensors populate within about a minute.
</details>

<details>
<summary><b>2. I switched Zone 1 to <code>Cool</code>; why does <code>Cooling Release Status (Hardware Lock 1)</code> still show Locked?</b></summary>

The integration opens the calendar dates (`01;01;26` to `01;01;99`) and sets `Z1OpModeCooling = day`, but the physical `CoolingReleaseStatus` register in the controller firmware only unlocks when BOTH the calendar window is open AND the outdoor temperature exceeds `CoolingOutsideTempThreshold` (typically `≥ 15 °C`). Below that temperature the heat pump blocks cooling in hardware to protect the compressor. Note also that active Away / Holiday mode prevents cooling activation altogether.
</details>

<details>
<summary><b>3. How do I verify that ebusd is publishing JSON to MQTT?</b></summary>

Subscribe to your broker with `mosquitto_sub` (or **Settings → Devices & Services → MQTT → Configure → Listen to a topic**):

```bash
mosquitto_sub -h <MQTT_BROKER_IP> -u <USER> -P <PASS> -t "ebusd/#" -v
```

Payloads should be JSON objects (e.g. `ebusd/hmux0/RunDataFlowTemp {"value": {"value": 34.25}}`). If you see plain numbers, add `--mqttjson` to your `ebusd` startup flags and restart `ebusd`.
</details>

<details>
<summary><b>4. Why is <code>Global System Off (Installer)</code> disabled by default?</b></summary>

Writing `yes` to `GlobalSystemOff` puts the whole installation (including DHW and, depending on firmware, frost protection routines) into installer standby. The entity is disabled by default in the entity registry to prevent accidental dashboard or voice-assistant toggles; you can enable it manually from the Climate Controller device page.
</details>

<details>
<summary><b>5. Some sensors stay <code>Unknown</code> permanently on my CTLV2 / CTLV3 controller or HMU (HW5103) unit.</b></summary>

Two common causes:

- The register is defined as read-on-demand (`r`) and nothing on the bus requests it, so `ebusd` never publishes it. Enabling [eBUSd TCP diagnostics](configuration.md) or reading it once with [`read_parameter`](services.md#11-arotherm_genia_ebusdread_parameter) (`force: true`) confirms whether the register answers.
- The hardware variant genuinely does not expose that register. Support for non-reference controller variants (`15.bass2`/`15.basv2`/`15.basv3`/`15.ctls2`/`15.ctls3`/`15.ctlv2`/`15.ctlv3`) and `08.hmu`/`08.hmu.HW5103` is based on register maps and community reports, and continues to be refined against real installations. Please open an issue with an anonymized [`dump_mqtt_values`](services.md#8-arotherm_genia_ebusddump_mqtt_values) capture so the register map can be confirmed or adjusted.
</details>

<details>
<summary><b>6. Why did control entities or Live COP become <code>Unavailable</code> after 10 minutes?</b></summary>

The coordinator enforces a `600 s` (`10-minute`, or `2 × fallback_poll_interval`) communication watchdog and power-freshness timeout. If MQTT updates from `ebusd` stop arriving (e.g. `ebusd` stopped, MQTT disconnected, or the adapter dropped off the bus), controls and live power/COP switch to `unavailable` until bus telemetry resumes, while historical energy counters keep their state.
</details>

<details>
<summary><b>7. Commands revert after a few seconds, or <code>ebusd</code> logs frequent <code>ERR: read timeout</code> / <code>ERR: SYN received</code> / <code>ERR: wrong symbol received</code> over Wi-Fi.</b></summary>

This is a classic symptom of 2.4 GHz Wi-Fi latency jitter with `ens:` (enhanced network stream) adapters:

1. **Add `--latency=50` to `ebusd`** (up to `80`–`100` on noisy Wi-Fi). `ebusd` defaults to `10 ms` for network devices, which is often too tight for wireless micro-spikes. In real installations this single flag typically drops active bus error rates from ~30 % down to <2 %. Keep `--pollinterval` at its default 5 s so `r1` sensors (like instantaneous power) stay responsive.
2. **Enable [eBUSd TCP Diagnostics](configuration.md#runtime-options-configure)** (auto-detected during setup when local/add-on `ebusd` is reachable, or configurable under **Configure**). When `ebusd` TCP port `8888` is reachable, the integration sends acknowledged `write` commands with up to 3 automatic retries on transient bus errors instead of fire-and-forget MQTT `/set`.
3. **Update the adapter firmware** and set a DHCP reservation for its IP. For near-zero jitter, switch the adapter to wired Ethernet (for example, the USR-ES1 / W5500 Ethernet module on eBUS Adapter Shield/Stick C6).
</details>

<details>
<summary><b>8. Why does <code>DHW Circulation Pump</code> (<code>StatusCirPump</code>) show <code>on</code> even though I have no physical DHW circulation pump wired?</b></summary>

`StatusCirPump` (`b5 12 00`) reports the **controller's relay command** on the bus, not electrical current draw from a physical pump. Whenever the controller's multifunction relay is set to factory default (`MultiRelaySetting = circulation`), the controller sends `on` (`100`) during active `CirculationTimer` / `CcTimer` windows — or **continuously (24/7)** if `HwcOpMode = day` (manual continuous DHW) — even when no physical pump is wired to that relay terminal.

If you want to monitor the heat pump's **primary heating/building water pump**, check `Building Circuit Pump Power` (`RunDataBuildingCPumpPower`), `Building Pump Modulation` (`BuildingPumpModulation`, disabled by default on `HMUX0`), or `Heating Circuit 1..3 Pump Status` (`Hc1..Hc3PumpStatus`).
</details>

<details>
<summary><b>9. Why do <code>VR_92</code>, <code>VR_91</code>, or <code>SOL00</code> appear without a loaded CSV in <code>ebusctl info</code>?</b></summary>

- **`VR_91` / `VR_92` (remote room units):** Upstream `ebusd-configuration` does not ship a dedicated CSV for them because their room temperature and humidity readings are relayed directly through the main controller's `Z1..Z3` registers (`15.*.csv`).
- **`ec:SOL00`:** Although upstream `ebusd-configuration` includes `ec.sol.sc.csv` (for legacy `VR 68` solar modules), this integration reads all solar telemetry through the controller's `Solar*` registers (`15.*.csv`) and does not use the `sc` circuit (`VRC 720` also exposes a virtual `ec:SOL00` sub-device with matching SW/HW).

Because none of them require an extra CSV for this integration to work, `eBUS Missing CSV Devices` keeps reporting `OK` and lists them separately under its `no_csv_needed_devices` diagnostic attribute.
</details>

<details>
<summary><b>10. Why are writes to cooling schedules (<code>CoolingTimer</code> / <code>Z2CoolingTimer</code> / <code>Z3CoolingTimer</code>) blocked?</b></summary>

Before writing any cooling schedule, the integration checks the circuit's installer cooling-enable flag (`Hc1CoolingEnabled`, `Hc2CoolingEnabled`, or `Hc3CoolingEnabled`) live on the bus. If cooling is **disabled in the installer configuration** (`off`), writes are blocked to prevent invalid bus writes on heating-only setups. This guard checks the hardware capability flag rather than the current season — if `Hc{n}CoolingEnabled` is `on`, cooling schedules can be edited year-round (including during winter).
</details>

## Reporting an Issue

When opening a [GitHub issue](https://github.com/R91g/arotherm-genia-ebusd/issues), include:

1. The **diagnostics file** (see above).
2. An anonymized **`dump_mqtt_values`** response.
3. If the problem involves bus communication or a register that misbehaves, a **`record_topic_changes`** capture taken while reproducing it.
4. Your `ebusd` version (`ebusd --version`), Home Assistant version and hardware models (outdoor unit, controller, hydraulic module).

