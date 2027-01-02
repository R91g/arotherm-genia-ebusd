# Changelog

All notable changes to **aroTHERM & GeniaAir (eBUS)** (`arotherm_genia_ebusd`) will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Fixed
- **Zone Climate `hvac_action` Showing `heating` While Circuit Is Idle (#42):** Unified `SaunierGeniaZoneClimate.hvac_action` across Zones 1–3 to decide active heating from each circuit's own `Hc{n}PumpStatus` (and `Hc{n}ActualFlowTempDesired`, now also subscribed) instead of `Z{n}HeatingState` (which can stay `on` while a circuit is idle) or system-wide `SystemOperatingState` / `HMUStatusCode` alone (which caused Zone 1 to report `heating` when only another zone was being served), while preserving buffer-tank heating, pump-exercise filtering, defrost (`preheating`), cooling, and missing-telemetry fallbacks — credit to [@SakkeWeb](https://github.com/SakkeWeb) ([#42](https://github.com/R91g/arotherm-genia-ebusd/issues/42)).
- **Water Pressure Fallback to `08/RunDataWaterPressure` & `76.vwzio` Hydraulic Registers (#41):** Added `(CIRCUIT_HMUX0, "RunDataWaterPressure")` (already `r;u` in `08.hmux0.csv` and `08.hmu*.csv`, verified live on `HMUX0` / `VWZIO`) to startup hydration and hourly outdoor slow fallback polling, and extended `_get_system_water_pressure()` plus `water_pressure` / `system_health_alert` subscriptions to fall back to `76/RunDataWaterPressure`, `76/SecondaryCircuitStatus.pressure`, and `76/StationState.pressure` when `15/WaterPressure` is not reported by the controller — credit to [@ChristianForstner](https://github.com/ChristianForstner) ([#41](https://github.com/R91g/arotherm-genia-ebusd/issues/41)).

---

## [1.6.0-rc.3] - 2027-01-01

> [!IMPORTANT]
> **Release Candidate 3 for `v1.6.0` — Hotfix over `v1.6.0-rc.2` (no CSV changes since `rc.2`):** Updating via HACS / Home Assistant Marketplace does **not** install or overwrite local `ebusd` CSV files. If you already installed the `v1.6.0-rc.2` CSVs, **no CSV update is needed**.

If upgrading from `v1.5.x` or `<= v1.6.0-rc.1`, install or update all 24 CSVs pinned to this release candidate:

```sh
curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.6.0-rc.3/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.6.0-rc.3 --reload
```

### Fixed
- **Hydration Retry Timer Running on Executor Thread (`RuntimeError: loop is not the running loop`):** Replaced the plain `lambda` passed to `async_call_later()` for the +25 s bounded hydration retry in `coordinator.py` with a `@callback`-decorated handler so Home Assistant always executes it on the asyncio event loop instead of offloading it to a worker thread (eliminating `RuntimeError: loop ... is not the running loop` and `Task was destroyed but it is pending!` in HA Core logs on startup/restart).

---

## [1.6.0-rc.2] - 2026-12-30

> [!IMPORTANT]
> **Release Candidate 2 for `v1.6.0` — CSV update note (24 CSVs total):** Updating via HACS / Home Assistant Marketplace does **not** install or overwrite local `ebusd` CSV files.
> - If you already installed the `v1.6.0-rc.1` CSVs, only **`vaillant/76.vwzio.HW0504.csv`** changed (`RunDataBackupHeaterPower` upgraded from passive `u` to `r;u`), plus **`scripts/install_ebusd_csvs.sh`** (removed the deprecated `SUPERVISOR_TOKEN` TCP call).
> - If upgrading from `v1.5.x` or `<= v1.6.0-beta.3`, updating all 24 CSVs is required to clear outdated-CSV Repairs. Always pass `-v v1.6.0-rc.2` during the RC phase (omitting `-v` resolves GitHub's latest stable tag `v1.5.3`).

Install or update all 24 CSVs pinned to this release candidate:

```sh
curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.6.0-rc.2/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.6.0-rc.2 --reload
```

> [!WARNING]
> **Migration notices:**
> 1. **`Circuit 1 Pump Status` (`Hc1PumpStatus`) migrated from `sensor` to `binary_sensor` (#38):** `sensor.*_hc1_pump_status` (`0`/`1`) is now `binary_sensor.*_hc1_pump_status` (`off`/`on`, `device_class: running`), matching `hc2_pump_status` and `hc3_pump_status`. The legacy `sensor` registry entry is removed automatically on startup; update any automations, templates, or dashboards referencing the old `sensor`.
> 2. **If upgrading from `v1.5.x` or `<= v1.6.0-beta.2` — `HMUStatusCode` literals (`S.285`/`S.289`):** `compressor_outlet_temp_too_high` → `compressor_outlet_temp_too_low` and `current_limt_active` → `current_limit_active`.

### Changed
- **Migration Notice — `Circuit 1 Pump Status` (`Hc1PumpStatus`) Migrated From `sensor` to `binary_sensor` (#38):** Migrated `hc1_pump_status` (`bass3/Hc1PumpStatus`) from a numeric `0`/`1` `sensor` to a `BinarySensorDeviceClass.RUNNING` `binary_sensor` (`binary_sensor.*_hc1_pump_status`, matching `hc2_pump_status` and `hc3_pump_status` with localized Running / Not running states, dynamic `mdi:pump` / `mdi:pump-off` icons, and timeline history). The legacy `sensor` registry entry (`bass3_hc1pumpstatus_value`) is automatically cleaned up on startup; update any automations, templates, or dashboards referencing the old `sensor.*_hc1_pump_status` (`0`/`1`) to `binary_sensor.*_hc1_pump_status` (`off`/`on`) — credit to [@MXH-1098](https://github.com/MXH-1098) ([#38](https://github.com/R91g/arotherm-genia-ebusd/issues/38)).
- **Auto-Enable Dual-Fan (`Fan 2`), §14a EnWG (`LpcPowerLimit`) & Hydraulic Backup-Heater Sensors (`RunDataHeaterFlowTemp`, `RunDataBackupHeaterPower`):**
  - `fan2_speed`, `stats_fan2_hours`, and `stats_fan2_starts` moved out of hourly `FALLBACK_SLOW_OUTDOOR_COMMON_MESSAGES` into on-demand `OPTIONAL_OUTDOOR_LIVE_MESSAGES` / `OPTIONAL_OUTDOOR_SLOW_MESSAGES` (retaining their startup hydration check), saving 3 unnecessary hourly eBUS polls on single-fan units while automatically enabling all 3 entities (one-shot) on dual-fan heat pumps as soon as any Fan 2 speed/hours/starts reading `> 0` arrives live.
  - `lpc_power_limit` (`§14a EnWG`) now auto-enables one-shot when a live active power limit (`0 < W < 655350 W`) arrives on hydraulic or outdoor circuits (ignoring the `655350 W` inactive sentinel).
  - `vwzio_heater_flow_temp` now defaults to disabled (`entity_registry_enabled_default=False`) and moves from hourly `FALLBACK_SLOW_VWZIO_MESSAGES` to on-demand `OPTIONAL_VWZIO_LIVE_MESSAGES` (retaining its single startup hydration check) so hydraulic modules without a physical immersion heater probe (`HPIM 7`, `VWZ AI`) stay clean instead of showing permanent `unknown`, while `VWZ MEH` / `uniTOWER` units with a real probe auto-enable both `vwzio_heater_flow_temp` and `backup_heater_power` automatically (one-shot, respecting manual user disables). `backup_heater_power` also independently auto-enables when live power `>= 100 W` is observed (filtering `0 W` idle and `HW=0504` `5 W` hydraulic board standby draw).

### Fixed
- **Bounded Single-Pass Hydration Retry for Transient `SYN`/Timeout Failures (#29):** After the staggered initial or post-restart hydration queue finishes, schedule one bounded retry pass (+25 s) strictly for attempted registers that are still unanswered and not marked unsupported (`ERR: element not found`), recovering transient bus-collision losses on busy setups with cloud gateways while adding zero extra traffic when all registers respond on the first pass — credit to [@TobiaszJ](https://github.com/TobiaszJ) ([#29](https://github.com/R91g/arotherm-genia-ebusd/issues/29)).
- **VRC 720 `climate` Entity Showing `COOL` in Winter With Automatic Changeover Enabled (#41):** Updated `ControllerProfile.is_cooling_active()` and `coordinator.is_cooling_active()` (plus `climate.py` subscriptions to `OutsideTempAvg`, `CoolingOutsideTempThreshold`, and `Hc{n}SummerTempLimit`) so VRC 720 setups with both `Z{n}OpMode` and `Z{n}OpModeCooling` in `auto`/`night` and `CoolingReleaseStatus = on` year-round check live `SystemOperatingState` / `broadcast/CoolingStatus`, latched cooling season, and outdoor temperature vs `CoolingOutsideTempThreshold` / `Hc{n}SummerTempLimit` instead of treating `CoolingReleaseStatus = on` alone as active cooling during winter heating/DHW/standby — credit to [@ChristianForstner](https://github.com/ChristianForstner) ([#41](https://github.com/R91g/arotherm-genia-ebusd/issues/41)).
- **Removed Deprecated `SUPERVISOR_TOKEN` TCP Call From CSV Installer Script (#41):** Removed `discover_supervisor_ebusd_hosts()` (`http://supervisor/addons` with `$SUPERVISOR_TOKEN`) from `scripts/install_ebusd_csvs.sh` so Home Assistant 2026.12+ Option C `shell_command` runs cleanly without Supervisor security deprecation warnings, relying on `/app_configs` / `/addon_configs` add-on discovery (`*_ebusd` / `*_ebusd_*`), known eBUSd add-on hostnames, and `--host` — credit to [@ChristianForstner](https://github.com/ChristianForstner) ([#41](https://github.com/R91g/arotherm-genia-ebusd/issues/41)).
- **Hydraulic `vwzio_secondary_circuit_status` Showing `cooling` During Winter Heating (#40):** Fixed `_get_vwzio_secondary_status()` to determine `cooling` vs `heating` from live active operating state (`SystemOperatingState`, `broadcast/CoolingStatus`, outdoor `PowerStatus`/`HMUStatusCode`, and `is_cooling_active()`) instead of `CoolingReleaseStatus == "on"` alone (which can remain `on` year-round while `Z1OpModeCooling` is `off`) — credit to [@rmalbrecht](https://github.com/rmalbrecht) ([#40](https://github.com/R91g/arotherm-genia-ebusd/issues/40)).
- **Orphan Cleanup When Disabling `has_wireless_room_unit` (#40):** Extended `_async_cleanup_unconfigured_hardware_registry` to remove wireless-only `04_*` entities (`wireless_room_temp_dial`, `wireless_room_target_temp`) and the unused `DEVICE_WIRELESS_THERMOSTAT` device when `has_wireless_room_unit` is turned off in Reconfigure, first re-parenting `broadcast_outside_temp` and `broadcast_datetime` onto `DEVICE_CLIMATE_CONTROLLER` so their entity IDs and recorder history remain intact — credit to [@rmalbrecht](https://github.com/rmalbrecht) ([#40](https://github.com/R91g/arotherm-genia-ebusd/issues/40)).
- **`SetMode` Enum Options `deicing` & `lpc_limit_off`:** Added `deicing` (`4`) and `lpc_limit_off` (`23`) to `SETMODE_HC_MODES`, `icons.json`, `strings.json`, and all 6 locales so `sensor.*_setmode_hc_mode` displays valid states during defrost and §14a EnWG LPC power limitation instead of falling back to `unknown`.
- **TCP Outdated-CSV Repair Signatures Post-`beta.3`:** Updated eBUSd TCP `find -f` verification to check `RunDataLowPressure` (`r;u`) across all outdoor CSVs (`08.hmux0.csv`, `08.hmu.csv`, `08.hmu.HW5103.csv`), `RunDataEnergyIntegral` poll priority (`r9;u`) on `08.hmux0.csv`, `SensorData2` PWM `status_12` field on `26.vr_71.csv`, and active-readable `RunDataBackupHeaterPower` (`r;u`) + decoded `SecondaryCircuitStatus` (`pump_mode`/`valve_mode`) on `76.vwzio*`/`76.vwz.csv` so installations upgrading from `<= v1.6.0-rc.1` without updating local CSVs receive accurate Repairs without TCP clearing active MQTT markers.
- **`VR 71` `S12`/`S13` PWM `not_configured` Filtering:** Added `not_configured` (`0x80`) to `_INVALID_VR_PWM_STATES` so unconfigured `S12`/`S13` terminals on `VR 71` Config 3 modules report `unknown` instead of a spurious `%` value.
- **Auto-Detection of `BIG00` (`uniSTOR exclusive`) in Setup Flow:** Preserved `has_ebus_dhw_tank` when rebuilding `EbusdBusHardware` after probing active `heating_circuits` over eBUSd TCP (`ebusd_tcp.py`), ensuring detected `a2: BIG00` cylinders pre-enable the setup toggle reliably.
- **Post-Restart eBUSd Re-Hydration Edge Cases:** Seeded `_last_ebusd_running = False` from retained `ebusd/global/running=false` frames (so HA booting while `ebusd` is down still detects the first live `running=true` recovery) and rescheduled the +35 s re-hydration pass (+15 s) if an earlier hydration task is still running.
- **Non-Transient TCP Write Rejection & Live `ERR` Controller Circuit Guard:** Stopped falling back to unacknowledged MQTT `/set` (and fake optimistic success) when eBUSd TCP explicitly rejects a write with a non-transient `ERR:` (e.g. `ERR: element not found` or `ERR: invalid argument`), reserving MQTT fallback strictly for TCP transport failures; ignored live `ERR:` controller frames when updating `_active_controller_circuit`.
- **Weekly Schedule Summary Sensors Showing `unknown` on Hydrated 0-Slot Days:** `SaunierGeniaWeeklyScheduleSensor` (e.g. `SilentTimer`, `Z1Timer`, `HwcTimer`, `CoolingTimer`, `CirculationTimer`) now reports `"Off"` instead of `unknown` when today's schedule has been hydrated with `0` active slots (`active_slots == 0`), while still reporting `unknown` (`None`) before hydration completes.
- **`76.vwzio.HW0504.csv` `RunDataBackupHeaterPower` Active Read (`u → r;u`):** Upgraded `RunDataBackupHeaterPower` (`b509 540200bf0d`) in `vaillant/76.vwzio.HW0504.csv` from passive-only `u` to `r;u` (matching `76.vwzio.csv` and `76.vwz.csv`, verified live on `HPIM 7` `HW=0504`), preventing `ERR: element not found` and false `outdated_vwzio_csv` Repairs when `backup_heater_power` is enabled on `HW=0504` boards.

---

## [1.6.0-rc.1] - 2026-12-29

> [!IMPORTANT]
> **Release Candidate 1 for `v1.6.0` — CSV update recommended (24 CSVs total):** Updating via HACS / Home Assistant Marketplace does **not** install or overwrite local `ebusd` CSV files. Since `v1.6.0-beta.3`, this release candidate updates **`08.hmux0.csv`** (`RunDataEnergyIntegral` upgraded to `r9;u`, new `r;u` `RunDataLowPressure` / `D.500` / `D.516` / `D.527`, `HMUStatusCode` `S.91`/`S.278`, `SetMode` `4=deicing;23=lpc_limit_off`), **`08.hmu.csv` & `08.hmu.HW5103.csv`** (`SW=0901` support for `FlowPressure` `[id_sw=901;>=903]` and `CompressorHc/Hwc/Cool` `[id_sw>=901]`, `RunDataLowPressure`, `S.91`/`S.278`, `SetMode`), **`76.vwzio*.csv` / `76.vwz.csv`** (`SetMode` `4`/`23`), and **`26.vr_71.csv`** (`SensorData2` PWM decoding on `S12`/`S13`).

Install or update all 24 CSVs pinned to this release candidate:

```sh
curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.6.0-rc.1/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.6.0-rc.1 --reload
```

> [!WARNING]
> **Migration notice (if upgrading from `v1.5.x` or `<= v1.6.0-beta.2`) — `HMUStatusCode` state literals changed (`S.285` and `S.289`):** Once you update the outdoor eBUSd CSVs (`08.hmux0.csv` / `08.hmu*.csv`), `sensor.*_hmu_status_code` reports two corrected state literals:
> - **`S.285`**: `compressor_outlet_temp_too_high` → **`compressor_outlet_temp_too_low`**
> - **`S.289`**: `current_limt_active` → **`current_limit_active`**
>
> Update any Home Assistant automations, templates, or dashboards matching those old literals (`current_limt_active` remains in the enum list strictly to avoid validation errors on installations that have not updated their CSVs yet).

### Added
- **Outdoor Refrigerant Low Pressure (`RunDataLowPressure`, D.522), `HMUX0` D-Code Registers & `HMUStatusCode` `S.91`/`S.278` (#41):** Added `r;u` `RunDataLowPressure` (`b509 5402006009`) to `08.hmux0.csv`, `08.hmu.csv`, and `08.hmu.HW5103.csv` plus disabled-by-default diagnostic sensor `sensor.*_refrigerant_low_pressure` (on-demand live polling only when enabled, zero default bus traffic, icons + all 6 locales); added `r;u` `StatusLockoutContactS20` (`D.500`), `StatusLockoutContactS21` (`D.516`), and `ThreeWayValvePosition` (`D.527`) to `08.hmux0.csv`; added `S.91` (`service_message_demo_mode`) and `S.278` (`building_circuit_flow_temp_too_high`) to `HMUStatusCode` across all outdoor CSVs, icons, and 6 locales; and added `4=deicing` and `23=lpc_limit_off` to `SetMode.hcmode` — credit to [@ChristianForstner](https://github.com/ChristianForstner) ([#41](https://github.com/R91g/arotherm-genia-ebusd/issues/41)).
- **Hydraulic Interface Secondary Circuit Pump (`MA1`) & DHW 3-Way Diverter Valve (`UV1`) Binary Sensors (#38):** Added `binary_sensor.*_vwzio_secondary_pump` (`SecondaryCircuitStatus` `pump_mode` bit 0, `MA1`) and `binary_sensor.*_vwzio_hwc_valve` (`SecondaryCircuitStatus` `valve_mode == 2`, `UV1`, `on` = DHW / `off` = heating) on the Hydraulic Interface device with zero extra eBUS traffic (decoded directly from the existing passive 10 s `b512 0f` frame), including icons and translations across all 6 locales — credit to [@MXH-1098](https://github.com/MXH-1098) ([#38](https://github.com/R91g/arotherm-genia-ebusd/issues/38)).

### Fixed
- **`VR 71` `SensorData2` PWM Decoding for Terminals `S12` & `S13` (#41):** Updated `vaillant/26.vr_71.csv` `SensorData2` (`b523 07`) to decode the 3-pin signal terminals `S12` and `S13` as `status_12`/`status_13` (`0=off;3=on;128=not_configured`) + `D1C` PWM duty cycle (`%`) instead of `D2C` temperatures (eliminating `-895.81 °C` on solar PWM stations and fake `0.0 °C`/`8.0 °C` readings on Config 3 setups), and updated the disabled-by-default `vr71_sensor_s12` / `vr71_sensor_sx` entities to `%` PWM sensors (preserving `unique_id`s and exposing `connection_status`) — credit to [@ChristianForstner](https://github.com/ChristianForstner) ([#41](https://github.com/R91g/arotherm-genia-ebusd/issues/41)).
- **`HMUX0` `RunDataEnergyIntegral` Stale With Cloud Gateway (#41):** Upgraded `RunDataEnergyIntegral` (`b509 540200fe0a`) in `vaillant/08.hmux0.csv` from `r;u` to `r9;u` (matching `08.hmu*.csv` `EnergyIntegral`) and moved it out of `HMUX0` supplementary gateway polling into `FALLBACK_SLOW_OUTDOOR_R9_RESCUE_MESSAGES` so the compressor energy integral updates live instead of freezing after startup hydration — credit to [@ChristianForstner](https://github.com/ChristianForstner) ([#41](https://github.com/R91g/arotherm-genia-ebusd/issues/41)).
- **`HMU00 SW=0901` (`HW=5103`) `FlowPressure` & `CompressorHc/Hwc/Cool` Firmware Gating (#29):** Updated `vaillant/08.hmu.HW5103.csv`, `vaillant/08.hmu.csv`, and coordinator SW guards so `FlowPressure` (`[id_sw=901;>=903]`) and `CompressorHc`/`CompressorHwc`/`CompressorCool` (`[id_sw>=901]`) are enabled on `SW=0901` while keeping `SW=0902` (`FlowPressure` `ff01`) and older firmware safely excluded — credit to [@TobiaszJ](https://github.com/TobiaszJ) ([#29](https://github.com/R91g/arotherm-genia-ebusd/issues/29)).
- **Automatic Missing-Entity Re-Hydration After `ebusd` Restarts (#29):** Scheduled a debounced post-restart re-hydration pass (+35 s after `ebusd/global/running` recovery or `uptime` drop, non-retained only) that queries only still-missing registers (zero extra traffic when entities are already populated), preventing controller entities from staying `unknown` after restarting HA followed by an `ebusd` restart with a cloud gateway active — credit to [@TobiaszJ](https://github.com/TobiaszJ) ([#29](https://github.com/R91g/arotherm-genia-ebusd/issues/29)).
- **`BIG00` (`a2`) Post-`scan a2` CSV Load Race (#39):** After a successful targeted `scan a2`, poll `info` briefly (up to 5 attempts / ~8 s) for `loaded "vaillant/a2.big00.csv"` before running TCP CSV verification and `StorageTemps`/`EnergyLevel` hydration, eliminating the brief transient `outdated_controller_csv` Repair and `not found` reads while `ebusd` loads the CSV asynchronously — credit to [@TobiaszJ](https://github.com/TobiaszJ) ([#39](https://github.com/R91g/arotherm-genia-ebusd/issues/39)).
- **Hydraulic Interface `vwzio_secondary_circuit_status` & `vwzio_secondary_circuit_hwc` Stuck on `standby` (#38):** Prioritized decoded `vwzio/SecondaryCircuitStatus` (`pump_mode` bit 0 and `valve_mode`) ahead of `vwzio/Status01.pumpstate` (which stays `0x00`/`off` on all `VWZIO` units during heating and DHW), subscribed `vwzio_secondary_circuit_hwc` to `SecondaryCircuitStatus`, and exposed `pump_mode`, `valve_mode`, `secondary_pump_active`, `dhw_circulation_pump_active`, and `valve_position` as extra attributes while preserving legacy `Status01` / `HEX:7` fallbacks — credit to [@MXH-1098](https://github.com/MXH-1098) ([#38](https://github.com/R91g/arotherm-genia-ebusd/issues/38)).
- **`NETX2` (`VR 921`) Gateway Device Display Name (#40):** Display detected `NETX2` internet gateways as `Communication Gateway (VR 921)` (Vaillant) / `Communication Gateway (NETX2)` (Saunier Duval) instead of `Wireless Thermostat RF` when the optional wireless/gateway device is enabled — credit to [@rmalbrecht](https://github.com/rmalbrecht) ([#40](https://github.com/R91g/arotherm-genia-ebusd/issues/40)).

### Documentation & Testing
- Synced `README.md`, `README_es.md`, `docs/hardware.md`, `docs/hardware_es.md`, `docs/configuration.md`, `docs/configuration_es.md`, `docs/technical_reference.md`, `docs/technical_reference_es.md`, `docs/entities.md`, `docs/entities_es.md`, and `ebusd-configuration/README.md` for `v1.6.0` (promoting `VRC 700`/`MiPro`/`MiPro R` from beta, documenting all 24 CSVs, `VWZ AI`, `MA1`/`UV1`, `VR 71` `S12`/`S13` PWM, `a2.big00`, and community credits).
- Added an anonymized community regression fixture (`vaillant_arotherm_plus_75_8_1_meh97_7_vr71_big00_ctlv3_christianforstner.json`) covering `HMUX0` + `VWZIO HW=0504` + `CTLV3` + `VR 71` solar PWM + `BIG00` (#41).

---

## [1.6.0-beta.3] - 2026-12-28

> [!IMPORTANT]
> **CSV update recommended for `v1.6.0-beta.3` (24 CSVs total):** Updating via HACS / Home Assistant Marketplace does **not** install or overwrite local `ebusd` CSV files. This beta adds two new CSVs (**`vaillant/15.b7s.csv`** for Saunier Duval MiPro R `B7S00` and **`vaillant/a2.big00.csv`** for Vaillant `uniSTOR exclusive` `BIG00`), updates all 11 controller CSVs (`Errorhistory` BCD `BTM`/`BDA:3`, `MultiRelaySetting` `4=not_connected;5=cool`, `15.700` `HwcEnabled` + `STR:*`), updates outdoor/hydraulic CSVs (`S.285`/`S.289`/7 status codes, passive `b516` dated decoders, `r;u` diagnostic promotions), and adds passive `broadcast/OutsideTempAvg` (`b516/04`). **Existing `VRC 720` / `MiPro Sense` installations** remain **100% compatible** (golden entity inventory and `b5 55` schedules intact).

Install or update all 24 CSVs pinned to this beta tag:

```sh
curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.6.0-beta.3/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.6.0-beta.3 --reload
```

> [!WARNING]
> **Migration notice — `HMUStatusCode` state literals changed (`S.285` and `S.289`):** Once you update the outdoor eBUSd CSVs (`08.hmux0.csv` / `08.hmu*.csv`), `sensor.*_hmu_status_code` will report two corrected state literals:
> - **`S.285`**: `compressor_outlet_temp_too_high` → **`compressor_outlet_temp_too_low`**
> - **`S.289`**: `current_limt_active` → **`current_limit_active`**
>
> Update any Home Assistant automations, templates, or dashboards matching those old literals (`current_limt_active` remains in the enum list strictly to avoid validation errors on installations that have not updated their CSVs yet).

### Added
- **Vaillant `uniSTOR exclusive` eBUS DHW Cylinder (`a2` / `BIG00`) Optional Support (#39):** Added `vaillant/a2.big00.csv` (`r;u` `StorageTemps` + `EnergyLevel`, 24th CSV in `scripts/install_ebusd_csvs.sh` with legacy 404 skip on `<= v1.6.0-beta.2`), opt-in Setup/Reconfigure toggle (`has_ebus_dhw_tank`, auto-detected when `a2: BIG00` is already scanned), dedicated HA device with 3 read-only sensors (`dhw_tank_temp_top`, `dhw_tank_temp_bottom`, `dhw_tank_energy_level`, icons + all 6 locales), automatic rate-limited eBUSd TCP `scan a2` with progressive backoff (`30s -> 120s -> 300s -> 900s -> 3600s`) after daemon startup/reload, gentle integration-controlled polling (`fallback_poll_interval`, even with a cloud gateway active, skipped when fresh telemetry already arrived), and TCP/MQTT-only CSV verification — zero entities or bus traffic when disabled. Credit to [@Styx85](https://github.com/Styx85) ([john30/ebusd-configuration#725](https://github.com/john30/ebusd-configuration/issues/725)) and [@TobiaszJ](https://github.com/TobiaszJ) ([#39](https://github.com/R91g/arotherm-genia-ebusd/issues/39), [john30/ebusd-configuration#725](https://github.com/john30/ebusd-configuration/issues/725#issuecomment-8124846059)).
- **`VRC 700` / `MiPro` Full Write Support for `CcTimer` (Circulation) & `NoiseReductionTimer` (Silent Mode) (#29):** Unlocked `write_time_program`, `set_weekly_timer`, and `write_parameter` (including automatic weekday alias translation `CirculationTimer_<Day>` → `CcTimer_<Day>`, `SilentTimer_<Day>` → `NoiseReductionTimer_<Day>`, `CoolingTimer_<Day>` → `Z1CoolingTimer_<Day>`, while rejecting VRC 720-only `_SlotN`/`_Slots` writes) for `CcTimer` (`04 01 00 02 0x`) and `NoiseReductionTimer` (`04 00 00 02 0x`) after real-hardware verification of instance byte `0x00` on `VRC 700 SW=0614` — credit to [@xUniverse](https://github.com/xUniverse) ([#29](https://github.com/R91g/arotherm-genia-ebusd/issues/29)).
- **Saunier Duval `MiPro R` (`B7S00` / `vaillant/15.b7s.csv`) Support:** Bundled `15.b7s.csv` as a byte-for-byte twin of `15.700.csv` (23 CSVs in `scripts/install_ebusd_csvs.sh` with safe 404 skip on tags `<= v1.6.0-beta.2`), added automatic eBUSd TCP detection (`ID=B7S00` → `Saunier Duval` + `vrc700`), and enabled MQTT routing for `ebusd/b7s/*` — credit to [@lsteelandt](https://github.com/lsteelandt) ([john30/ebusd-configuration#619](https://github.com/john30/ebusd-configuration/pull/619)) and [@rf-dev-lab](https://github.com/rf-dev-lab) ([john30/ebusd-configuration#760](https://github.com/john30/ebusd-configuration/pull/760)).
- **Passive `broadcast/OutsideTempAvg` (`b516/04`), `HMU` `BuildingPumpConfigHeating`, and Dated `b516` Passive Decoders:**
  - Added passive `u,Broadcast,,OutsideTempAvg` (`fe,b516,04`) to `broadcast.csv` and wired it as a zero-traffic passive fallback on `sensor.*_outside_temp_avg` — credit to [@joltcoke](https://github.com/joltcoke) ([john30/ebusd-configuration#708](https://github.com/john30/ebusd-configuration/pull/708)).
  - Added `r;u,,,BuildingPumpConfigHeating` (`b51a 05ff3316`, `D.122`) to `08.hmu.csv` & `08.hmu.HW5103.csv` (matching `08.hmux0.csv`) — credit to [@meierchen006](https://github.com/meierchen006) ([john30/ebusd-configuration#710](https://github.com/john30/ebusd-configuration/issues/710)).
  - Added passive `u` `StatEnergySumTotal`/`Day`/`Month`/`Year` decoders (`b516 1000ffff..1003ffff`) to `08.hmux0.csv`, `08.hmu*.csv`, `76.vwzio*.csv`, and `76.vwz.csv` so `ebusd` decodes dated controller `b516` energy queries cleanly without extra bus traffic — credit to [@lars077](https://github.com/lars077) ([john30/ebusd-configuration#715](https://github.com/john30/ebusd-configuration/pull/715)).
- **`VRC 700` / `MiPro` `HwcEnabled` Diagnostic Binary Sensor:** Added `r;u,,,HwcEnabled` (`b524,020001000100`) to `15.700.csv` & `15.b7s.csv` and exposed disabled-by-default `binary_sensor.*_hwc_enabled` (VRC 700-only, 6-hour optional poll only when explicitly enabled; zero extra default bus traffic) — credit to [@vsychov](https://github.com/vsychov) ([john30/ebusd-configuration#773](https://github.com/john30/ebusd-configuration/issues/773)).
- **Optional Outdoor Diagnostic Registers & 7 Disabled-by-Default Diagnostic Sensors (`HMU` / `HMUX0`):**
  - Upgraded passive outdoor diagnostic registers to `r;u` (queryable on demand with zero eBUSd auto-polling) and added `MaxResidualHeadSetting`, `RunDataHwcOperationMode` (aliased to `HwcOperatingMode`), `RunDataBackupHeaterFlowSetpoint`, `RunDataMaintenanceList`/`EmergencyList`/`FaultList` (`r;u`), and passive `RegisterAvailability` (`b51a 04`) to `08.hmu.csv` & `08.hmu.HW5103.csv` — credit to [@pdailis](https://github.com/pdailis) ([john30/ebusd-configuration#745](https://github.com/john30/ebusd-configuration/pull/745)) and [@moozaad](https://github.com/moozaad) ([john30/ebusd-configuration#775](https://github.com/john30/ebusd-configuration/pull/775)).
  - Added 7 disabled-by-default outdoor diagnostic sensors (`superheat_target`, `subcooling_target` with dynamic `SubcoolingTargetTemp` ↔ `RunDataSubcoolingTarget` wire mapping on `HMU`, `inverter_current_limit`, `stats_crank_case_heater_hours`, `stats_crank_case_heater_switches`, `stats_compressor_safety_relay_hours`, `stats_compressor_safety_relay_switches`) polled only on demand if enabled, with icons and translations across all 6 locales.

### Fixed
- **`MultiRelaySetting` Enum Values `4=not_connected` & `5=cool` (#29):** Added `4=not_connected` and `5=cool` (matching upstream `Values_mamode2` in `john30/ebusd-configuration`) to `MultiRelaySetting` across all 11 controller CSVs (`15.700.csv`, `15.b7s.csv`, and all 9 `VRC 720` CSVs), expanded `MULTI_RELAY_SETTING_OPTIONS` with state icons and translations in all 6 locales, and added numeric-code fallback decoding (`"4"` → `"not_connected"`, `"5"` → `"cool"`) so installations running older CSVs also stop showing `unknown` — credit to [@TobiaszJ](https://github.com/TobiaszJ) ([#29](https://github.com/R91g/arotherm-genia-ebusd/issues/29)) and upstream `john30/ebusd-configuration`.
- **Outdoor `HMUStatusCode` `S.285`, `S.289` Typo & 7 Missing Vaillant Manual Status Codes:** Fixed `S.285` (`compressor_outlet_temp_too_high` → `compressor_outlet_temp_too_low`), corrected the `S.289` state literal from `current_limt_active` to `current_limit_active` (**breaking state-literal change once outdoor CSVs are updated**; see migration notice above — `current_limt_active` stays in the enum options only so un-updated CSVs keep working), and added `S.173`, `S.176`, `S.203`, `S.212`, `S.273`, `S.276`, and `S.290` across `08.hmux0.csv`, `08.hmu.csv`, `08.hmu.HW5103.csv`, `const.py`, `icons.json`, and all 6 locales — credit to [@MarcelT87](https://github.com/MarcelT87) ([john30/ebusd-configuration#754](https://github.com/john30/ebusd-configuration/issues/754)) and [@oliof](https://github.com/oliof) ([john30/ebusd-configuration#669](https://github.com/john30/ebusd-configuration/pull/669)).
- **Controller `Errorhistory` BCD Timestamp Decoding:** Fixed `Errorhistory` fields from `VTM`/`HDA:3` to BCD `BTM`/`BDA:3` across all 10 controller CSVs (`15.700.csv`, `15.b7s.csv`, and all `VRC 720` twins) — credit to [@vinc91600](https://github.com/vinc91600) ([john30/ebusd-configuration#740](https://github.com/john30/ebusd-configuration/issues/740)).
- **`VRC 700` Variable-Length Zone & Installer Strings:** Updated the 13 read-only string fields (`Installer1/2`, `PhoneNumber1/2`, `Z1..Z3Shortname/Name1/Name2`) in `15.700.csv` & `15.b7s.csv` from fixed `STR:5`/`STR:6` to `STR:*` so shorter NUL-terminated names decode without errors — credit to [@rf-dev-lab](https://github.com/rf-dev-lab) ([john30/ebusd-configuration#693](https://github.com/john30/ebusd-configuration/issues/693), [#760](https://github.com/john30/ebusd-configuration/pull/760)).
- **Outdated-CSV Repairs Sync (eBUSd TCP & MQTT):** Updated TCP `find` checks to detect pre-update outdoor CSVs (`RunDataSuperheatTarget` readable `r;u`), pre-BCD `VRC 720` `Errorhistory` (`HDA:3` vs `BDA:3`), `VRC 700` / `B7S00` CSVs missing `HwcEnabled`, and inverted `VR 70` / `VR 71` `Mc1Operation` field order (`status` before `pump`); added MQTT-only detection for the new optional outdoor/controller registers and legacy `HMUStatusCode` `S.285` (`compressor_outlet_temp_too_high`, non-retained only) with automatic clearing once updated CSVs are loaded.
- **Ignore Devices Not Requiring a CSV in `ebusd_missing_csv_devices`:** Excluded remote room units (`VR_91`, `VR_92`, which have no upstream CSV and are relayed through controller `Z1..Z3`) and `ec:SOL00` (upstream `ec.sol.sc.csv` exists for `VR 68`, but this integration reads all solar telemetry via the controller's `Solar*` registers in `15.*.csv` and does not need the `sc` circuit) from the `missing_csv_devices` primary state (`OK`, `missing_count: 0`) while keeping them visible in the new `no_csv_needed_devices` diagnostic attribute.
- **`HMU00` Hardware SCOP Sensors & DHW Circulation Pump Labels (#38):** Added `CopHc` / `CopHwc` fallbacks to `hw_scop_hc_total` and `hw_scop_hwc_total`, queued enabled optional `HMU` registers (such as `CopHcMonth` / `CopHwcMonth`) immediately on late `hmu` circuit detection instead of waiting for the 6-hour slow poll, and renamed `primary_circulation_pump` (`StatusCirPump`, `b5 12 00`) labels across all 6 locales to DHW Circulation Pump (`Zirkulationspumpe` / `Bomba de recirculación ACS` / `Pompe de bouclage ECS` / `Pompa di ricircolo ACS` / `Bomba de recirculação de AQS`) without changing `unique_id` — credit to [@MXH-1098](https://github.com/MXH-1098) ([#38](https://github.com/R91g/arotherm-genia-ebusd/issues/38)).
- **VRC 700 / MiPro & Shared Safety Hardening:**
  - Prevented 28-character / semicolon / JSON serial numbers published under `scan.15/id` or `scan.15/identification` from being misinterpreted as controller model IDs or triggering false `controller_family_mismatch` Repairs, while preserving short device ID detection (e.g., `hmu00`, `b7s00`).
  - Enforced active quick-veto priority directly inside `coordinator.is_cooling_active()` (aligning both `climate` and the `quick_veto` service even after an HA restart in summer), added a soft `VRC 700` cooling-season latch so summer `cooling → standby/dhw` transitions on `auto/auto` stay `COOL` until live `SystemOperatingState=heating` arrives, respected explicit `Z{n}OpModeCooling=off` even when `ManualCooling > 0`, and tightened multi-zone `ManualCooling` cleanup.
  - Prevented stale retained MQTT messages from inactive/duplicate circuits (e.g., `700/*` after live `b7s/*`, including empty registers once the active circuit is confirmed) from entering mirrored state or degrading provenance, and purged stale retained entries + re-hydrated missing registers on controller circuit switches (`700 → b7s`).
  - Hardened `_saved_heating_target` against Holiday/Veto/Night contamination, cancelled active heating quick vetos when activating Holiday Mode, rejected expired Holiday end dates/datetimes, and rejected non-finite (`NaN`/`Inf`) floats across all service schemas.
  - Hardened `_async_force_read_controller_message` (shared by `b5 24` and `b5 55` schedule reads/read-back) with a clock-independent monotonic live-delivery sequence so `retained` broker frames or `optimistic` writes are ignored until a genuine live bus reply arrives, hardened `b5 24` `set_weekly_timer` with mandatory fresh bus read before edits and post-write read-back verification, strict 10-minute/non-overlapping `decode_b524_day_message` validation, `active_slots: None` for unhydrated schedule days, already-sent/written day reporting on multi-day write or read-back errors, and a defensive 5,000-message cap (`truncated`) on `record_topic_changes`.
  - Tightened PII/serial redaction (`4+4` masking, 7-part semicolon serials, `scan.*` JSON serial fields, `Installer1/2`, `PhoneNumber1/2`, `KeyCodeforConfigMenu`, and `sanitize_ebusd_info_lines`), preserved hidden `auto_cooling_lock_bypass` in `VRC 700` OptionsFlow, removed residual `ctlv2` fallback on `controller_current_error`, suppressed repeated `FlowPressure` polls on `ERR: element not found`, and updated Saunier Duval `vrc700` selector labels across all 6 locales to include `MiPro R` / `B7S00`.

### Documentation
- Synced `docs/entities.md`, `docs/entities_es.md`, `docs/hardware.md`, `docs/hardware_es.md`, `docs/services.md`, `docs/services_es.md`, `docs/faq.md`, `docs/faq_es.md`, and `ebusd-configuration/README.md` with the 8 new disabled-by-default diagnostic entities, optional eBUS DHW cylinder (`a2`/`BIG00`), unlocked `VRC 700` `CcTimer`/`NoiseReductionTimer` writes, FAQ guidance (DHW circulation relay, devices without CSV, cooling schedule guard), `Saunier Duval MiPro R` (`B7S00` / `15.b7s.csv`), and upstream community credits (including [@lars077](https://github.com/lars077) from [john30/ebusd-configuration#707](https://github.com/john30/ebusd-configuration/pull/707)).

---

## [1.6.0-beta.2] - 2026-12-25

🎄 **Merry Christmas & Happy Holidays!** Thank you to everyone in the community testing `VRC 700` / `MiPro`, `VR 70`/`VR 71`, and `HMU00` dumps and helping shape `v1.6.0`.

> [!IMPORTANT]
> **CSV update note for `v1.6.0-beta.2`:** Since `v1.6.0-beta.1`, **`vaillant/08.hmu.csv`**, **`vaillant/08.hmu.HW5103.csv`** (`FlowPressure` raised to `[id_sw>=903]`), **`vaillant/52.vr_70.csv`**, and **`vaillant/26.vr_71.csv`** (`Mc*Operation` pump/status fields fixed) were updated. **`vaillant/15.700.csv`** and all `VRC 720` controller CSVs remain **100% untouched byte-for-byte** since `beta.1`.
>
> Install or update the CSVs pinned to this beta tag:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.6.0-beta.2/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.6.0-beta.2 --reload
> ```
> **Existing `VRC 720` / `MiPro Sense` installations** remain **100% unchanged** (golden entity inventory and `b5 55` schedules intact).

### Added
- **Phase 3 — Native `VRC 700` / `MiPro` `b5 24` Weekly Schedule Engine (Refs #29):**
  - Added profile-dispatched `B524ScheduleBackend` alongside the untouched `B555ScheduleBackend` (`VRC 720`).
  - Reopened weekly schedule calendars (`calendar.*`), weekly schedule summary sensors (`sensor.*_weekly_schedule_summary`), and `read_time_program` / `write_time_program` / `set_weekly_timer` on `VRC 700`, with reversible entity registry sync that re-enables `beta.1`-disabled schedule entries while strictly respecting `disabled_by=USER`.
  - Enabled reading across all 9 programs (`Z1..Z3Timer`, `HwcTimer`, `Z1..Z3CoolingTimer`, `CcTimer`, `NoiseReductionTimer`) and atomic 1-frame/day writing (max 3 slots/day, 10-minute grid, `24:00` ↔ `0x90`, read-back verification) for Heating `Z1`/`Z2` (`Z3` opt-in with `VR 71`), DHW (`HwcTimer`), and Cooling `Z1..Z3`.
  - Rejected per-slot `temp` / `temperature` on `VRC 700` with a clear `HomeAssistantError` (`b5 24` schedules do not carry per-slot temperatures; use `Z{n}DayTemp`, `Z{n}CoolingTemp`, or `HwcTempDesired`).
  - Preserved the safety write block on `CcTimer*` and `NoiseReductionTimer*` (read-only until the hardware write instance byte `0xff` vs `0x00` is confirmed) and preserved the issue #35 cooling-enabled guard on `VRC 720` (`Hc{n}CoolingEnabled`) while resolving cooling readiness cleanly on `VRC 700`.
- **Vaillant `VWZ AI` Indoor Model (Refs #38):** Added `VWZ AI` to `INDOOR_MODELS_VAILLANT` and `INDOOR_MODEL_SPECS`.
- **Merged `v1.5.2` & `v1.5.3` Maintenance Fixes:** Includes `#36` (`HMU00` `b5 16` energy fallback spike suppression) and `#37` (freshest `EnergyIntegral` selection, fast polling for `RunDataFlowTempDesired`/`RunDataEEVPositionAbs`, and monotonic mode-specific compressor counters).

### Fixed & Hardened
- **Prevent False `COOL` Mode in Winter on `VRC 700` (Refs #29):** Encapsulated seasonal cooling logic in `ControllerProfile.is_cooling_active(...)`. When heating is active (`Z{n}OpMode` in `auto`/`day`/`night`), `Z{n}OpModeCooling=auto` and `ManualCooling=0` no longer report `HVACMode.COOL` or route `quick_veto` to cooling without real cooling evidence (`SystemOperatingState=cooling`, `broadcast/CoolingStatus=on`, or `Z{n}OpMode=off`), while keeping cooling priority for `ManualCooling > 0` or `Z{n}OpModeCooling=day` with heating off. Verified against real winter community dumps (`xUniverse` & `rama1981`).
- **`VRC 700` Energy Telemetry, Entity Filtering & Subscription Hygiene (Refs #29):**
  - Added scoped alias `700/PrEnergySum -> PrEnergySumTotal` (with wire poll mapping `PrEnergySumTotal -> PrEnergySum`) to populate `bass3_energy_total` on `VRC 700`.
  - Filtered the 13 `VRC 720`-only energy/yield sensors via `required_capability="has_extended_energy_counters"` and `VRC720_EXCLUSIVE_UNIQUE_ID_SUFFIXES` (without auto-enabling default-disabled counters on `VRC 720`).
  - Eliminated residual `720-only` subscriptions in `climate.py` (`CoolingTimer_Monday`, `Z{2,3}RoomHumidity`) and `sensor.py` (`wireless_room_target_temp`, `holiday_duration_remaining`, `cooling_duration_remaining`, `z{2,3}_quick_veto_remaining_time`) without changing any `unique_id`, and removed dead helper code in `calendar.py`.
- **`VRC 700` Hardware Ranges, OptionsFlow & PII Redaction (Refs #29):**
  - Applied `VRC 700` manual ceilings (`HwcTempDesired` up to `70.0 °C`, `HolidayTemp` up to `30.0 °C`) strictly on `VRC 700` while keeping `68.0 °C` / `24.0 °C` enforced on `VRC 720`.
  - Hid `auto_cooling_lock_bypass` in `OptionsFlow` on `VRC 700`.
  - Added `Installer1`, `Installer2`, `PhoneNumber1`, `PhoneNumber2`, and `KeyCodeforConfigMenu` (including integer PINs) to `TO_REDACT` and `_anonymize_value`, and added value-based serial redaction in `diagnostics.py`.
- **Eliminated False `outdated_controller_csv` Repair on `VRC 700` (Refs #29):** TCP CSV write signature verification now runs `find -w -f <msg>` so write-only `w` definitions (such as `700/HwcSFMode`) are matched accurately, and 4-segment `ebusd` version strings (e.g. `26.1.26.1`) are preserved during IP anonymization.
- **`HMU00 SW=0902` `FlowPressure` & `energy_thermal_hc` Defrost Dips (Refs #29):** Raised `FlowPressure` guard to `[id_sw>=903]` in `08.hmu.csv` / `08.hmu.HW5103.csv` and Python; switched `energy_thermal_hc` to `SensorStateClass.TOTAL` so defrost heat subtraction (`-80..-584 Wh`) no longer logs Recorder `not strictly increasing` warnings.
- **`VR 70` / `VR 71` `Mc*Operation` Pump/Status Swap (Refs #38, #34):** Fixed inverted `pump` and `status` fields in `52.vr_70.csv` and `26.vr_71.csv` and updated mixer pump binary sensors to treat `cooling` (`2`) as active.

---

## [1.6.0-beta.1] - 2026-12-21

> [!IMPORTANT]
> **Mandatory CSV update for `VRC 700` / `MiPro` testers (optional for `VRC 720`):** Updating via HACS / Home Assistant Marketplace does **not** install or overwrite local `ebusd` CSV files. This beta adds **`vaillant/15.700.csv`** (the 22nd CSV) for Vaillant `multiMATIC VRC 700` / Saunier Duval `MiPro` (`ID=70000`, `b5 24`), while leaving all **21 existing CSVs (`15.720*`/`bass*`/`basv*`/`ctls*`/`ctlv*`, `08.hmu*`, `76.vwz*`, `52.vr_70`, `26.vr_71`, `04/f6.netx*`, `broadcast.csv`) 100% untouched byte-for-byte**.
>
> Install or update the CSVs pinned to this beta tag:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.6.0-beta.1/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.6.0-beta.1 --reload
> ```
> **Existing `VRC 720` / `MiPro Sense` installations** remain **100% unchanged** (`controller_family` defaults to `vrc720`, golden entity inventory and `b5 55` schedules intact).

### Added
- **Multi-Controller Profile Architecture (`VRC 700` / `MiPro` · `15.700` · `b5 24`, Refs #29):**
  - Added dedicated `controller_family` selector (`vrc720` default vs `vrc700`) in Config Flow and Reconfigure Flow (strictly separated from `indoor_model`), with eBUSd TCP pre-detection of `ID=70000` / `15.700.csv` and manufacturer (`MF=Vaillant` / `Saunier Duval`).
  - Added `controller_profiles.py` isolating circuits (`("700",)` vs `720*`), hydration/fallback/optional polling queues (zero polling of `720-only` registers), circuit-scoped `700/RoomHumidity -> Z1RoomHumidity` alias, `DeviceInfo` labels/versions, and profile-specific CSV Repairs (verifying `SystemOperatingState`, `Z1Status`, `Hc3CircuitType`, and the `020101ff0d00` write signature on `HwcSFMode` without touching `Z1DayTemp` or triggering on retained frames).
  - Bundled **`ebusd-configuration/vaillant/15.700.csv`** (LF, upstream-compatible passive `r;u` coverage + verified `020101ff0d00` `HwcSFMode` and `0401ff01` `HwcTimer_*` write definitions + `SystemOperatingState`, `Z1..Z3Status`, `Z1..Z3CoolingTempDesired`, `Z1..Z3TimeSlotActive`, `Z1..Z3CoolingTimeSlotActive`, `Hc2`/`Hc3`, and `GatewayLpcSignal`) and added it to `scripts/install_ebusd_csvs.sh` with backwards-compatible 404 handling for `v1.0.*`–`v1.5.*` tags.
  - Added reversible entity registry synchronization (`_async_sync_profile_entities`) when reconfiguring `720 ↔ 700`, disabling inactive-family entities with `disabled_by=INTEGRATION` (preserving history and never modifying `disabled_by=USER`) and protecting `Z{n}DayTemp` from legacy cleanup.
- **Full `VRC 700` Telemetry & Profile-Gated Entities:**
  - Extended system water pressure fallback chain (`15/WaterPressure` → `08/FlowPressure` → `08/RunDataWaterPressure` → `08/Status07.pressure`) for `HMU00 SW=0902` installations where `WaterPressure` is `NaN`.
  - Added VRC 700 `number` entities `z{1..3}_day_temp` (`Z{n}DayTemp`, `number_700_z{n}daytemp_value`) and `manual_cooling_days` (`ManualCooling`, `0..99 d`, `number_700_manualcooling_value`), expanded profile bounds for `z{n}_night_temp` (max `30.0 °C`) and `hc{n}_dew_point_offset` (min `-10.0 K`), restricted `select.z{1..3}_op_mode_cooling` to `["off", "auto", "day"]`, and gated out `720-only` entities (`ventilation_boost`, `ventilation_remaining_time`, `cooling_season_switch`, `cooling_start_date`/`end_date`, `z{n}_heating_demand`, `z{2..3}_room_humidity`, `z{n}_manual_temp`, `z{n}_cooling_temp_manual`, `z{n}_quick_veto_duration`).
  - Added translations across all 6 languages (`de`, `en`, `es`, `fr`, `it`, `pt`) and icons.
- **Byte-Verified `VRC 700` Basic Controls:**
  - **Climate (`[OFF, HEAT, COOL]`):** heating manual writes `Z{n}DayTemp`; single cooling setpoint `Z{n}CoolingTemp` preserved on `HEAT → COOL` (no writes to `CoolingStartDate`/`EndDate`/`Z{n}CoolingManualTemp`/`Z{n}CoolingTempDesired`/`VentilationBoost`), with `ManualCooling > 0` contrasted against `Hc{n}CoolingEnabled`, `CoolingReleaseStatus`, and `SystemOperatingState`.
  - **Quick Veto (6.0 h hardware duration):** defaults to `6.0 h` without writing `Z{n}QuickVetoDuration`; returns `remaining = None` for external vetos with unknown start; supports shorter HA-initiated durations (`< 6.0 h`) via a unified live-provenance early-cancellation guard requiring fresh live (non-retained, non-optimistic) `Z{n}SFMode` and `Z{n}QuickVetoTemp`, bounded retries on transient bus/telemetry issues, safe `OFF` restoration, and immediate disarm on live `SFMode` exit/re-entry or external setpoint change.
  - **Holiday Mode:** writes `HolidayTemp`, `HolidayStartPeriod`, and `HolidayEndPeriod` (`DD.MM.YYYY`, open-ended `01.01.2099`) without time registers; cancels by resetting both periods to `01.01.2015`; treats `year <= 2015`, `end_date < today`, and future windows (`start_date > today`) as inactive.
  - **DHW Boost:** operates over `700/HwcSFMode` (`020101ff0d00`) with Smart Forced DHW Boost and setpoint restoration.

### Beta.1 Scope & Limitations (`VRC 700` Only)
- **Weekly schedules (`b5 24`) are planned for `v1.6.0-beta.2`:** in `beta.1`, weekly schedule calendars, weekly schedule summary sensors, and the `read_time_program` / `write_time_program` / `set_weekly_timer` actions are cleanly gated/blocked on `VRC 700` (raw bus telemetry remains accessible via `read_parameter` and `dump_mqtt_values`). `VRC 720` `b5 55` schedules are completely unaffected.
- **Safety write guard:** all `VRC 700` writes to `CcTimer*` and `NoiseReductionTimer*` (including via `write_parameter`) remain blocked until the hardware write instance byte (`0xff` vs `0x00`) is confirmed during beta testing.

---

## [1.5.3] - 2026-12-22

> [!NOTE]
> **CSV note for `v1.5.3`:** No `.csv` files changed since `v1.5.0`. If you already deployed the `v1.5.0` CSVs, no CSV update is needed. Otherwise, run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.5.3/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.5.3 --reload
> ```

### Fixed
- **Prevent Stale `RunData*` / `RunStats*` Shadowing & Poll Target Flow / EEV in Gateway Mode (closes #37):**
  - Updated `energy_integral` to select the freshest reading across `RunDataEnergyIntegral` (`r;u`) and `EnergyIntegral` (`r9;u`, live over retained, then newest timestamp, preferring `EnergyIntegral` on `HMU`/`HMU00` ties) so a one-shot startup or retained `RunDataEnergyIntegral` value never shadows live `EnergyIntegral` updates.
  - Added `RunDataFlowTempDesired` and moved `RunDataEEVPositionAbs` (out of the hourly slow cycle) into the fast fallback/refrigerant poll queue for both `HMU` and `HMUX0` (with and without a cloud gateway).
  - Extended monotonic counter resolution (`_get_monotonic_outdoor_counter` / `_get_monotonic_outdoor_runtime_hours`) to all six mode-specific compressor statistics (`stats_compressor_{hc,hwc,cool}_{hours,starts}`) so stale retained `RunStatsCompressor*` topics never shadow live `Compressor*` counters on `HMU00`.

---

## [1.5.2] - 2026-12-22

> [!NOTE]
> **CSV note for `v1.5.2`:** No `.csv` files changed since `v1.5.0`. If you already deployed the `v1.5.0` CSVs, no CSV update is needed. Otherwise, run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.5.2/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.5.2 --reload
> ```

### Fixed
- **Prevent Statistics Spikes on `HMU00 HW=5103` Thermal & Environmental Yield Energy Sensors (closes #36):**
  - Suppressed legacy coarse `kWh` fallbacks (`(Yield* + PrEnergySum*) × 1000`, `Yield* × 1000`, `PrEnergySum* × 1000`) in `get_outdoor_thermal_energy_wh()`, `_get_env_yield_*_wh()`, and `_async_recalculate_thermodynamics()` during the initial retained-wait window, while the `b5 16` probe is pending, after transient bus errors (`arbitration lost`, `timeout`, `busy`, `no signal`), or once any `b5 16` counter is detected (live or retained).
  - Restricted the `SW=0522` thermal energy derivation (`PrEnergyEnvYield* + PrEnergyElectric*`) strictly to when `PrEnergyThermal*` explicitly reports `0.0` (never while `PrEnergyThermal*` is `None`/not yet hydrated), eliminating temporary `+~780 kWh` / `+~955 kWh` statistics spikes on Home Assistant restarts or reloads.
  - Prioritized remaining `b5 16` energy registers at the front of the hydration queue once `b5 16` support is detected, and added bounded retries (up to 2) for transient `PrEnergyElectricHc` probe bus collisions instead of prematurely marking `b5 16` unsupported.
  - Guarded cumulative `b5 16` `PrEnergy*` Wh EEPROM counters against transient `null`, non-finite, negative, or `0.0` MQTT payloads overwriting an already-recorded positive total.

---

## [1.5.1] - 2026-12-21

> [!NOTE]
> **CSV note for `v1.5.1`:** No `.csv` files changed since `v1.5.0`. If you already deployed the `v1.5.0` CSVs, no CSV update is needed. Otherwise, run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.5.1/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.5.1 --reload
> ```

### Added
- **Cooling Enabled State in `read_time_program` (closes #35):**
  - Added generic `enabled_register` support on `TimeProgramSpec` for cooling schedules (`CoolingTimer` → `Hc1CoolingEnabled`, `Z2CoolingTimer` → `Hc2CoolingEnabled`, `Z3CoolingTimer` → `Hc3CoolingEnabled`).
  - `arotherm_genia_ebusd.read_time_program` now refreshes `Hc{n}CoolingEnabled` while the eBUS is operational (falling back to cache when offline/on timeout) and includes `"enabled": true | false | null` in responses for cooling programs so schedule cards such as `citoki/ebusd-time-program` can warn users before editing. Non-cooling programs omit `enabled`.

### Fixed
- **Fail-Fast Guard for Cooling Schedule Writes While Cooling Is Off (closes #35):**
  - `arotherm_genia_ebusd.write_time_program` now forces a live read of `Hc{n}CoolingEnabled` before writing non-empty cooling slots and raises a clear `HomeAssistantError` (naming the circuit and register) instead of failing later with a read-back verification mismatch when cooling is confirmed disabled. Clearing a day (`slots: []`) is always allowed, and writes proceed when the live read returns `true`, `null`, or times out without confirming `off`.
  - `arotherm_genia_ebusd.set_weekly_timer` reuses the same guard for `action: set` on cooling circuits (`cooling`, `cooling_z2`, `cooling_z3`) with full multi-instance preflight across all target instances before any write occurs, preventing partial updates while keeping `action: delete` and `action: clear` allowed.

---

## [1.5.0] - 2026-12-17

> [!IMPORTANT]
> **Recommended CSV update for `v1.5.0`:** Updating via HACS / Home Assistant Marketplace does **not** overwrite your local `ebusd` CSV files. This release adds **`vaillant/15.720.csv`** (`VRC 720` Gen 1 `ID=72000`), **`vaillant/26.vr_71.csv`** (`VR 71` / `FM5` / `RED-5`), and **`vaillant/76.vwz.csv`** (`GeniaAir Split` / `aroTHERM Split` `ID=VWZ00`), and updates all controller (`15.*.csv`), outdoor (`08.*.csv`), and hydraulic (`76.vwzio*.csv`) definitions. Update all 21 CSVs in one command with automatic backup and live reload:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.5.0/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.5.0 --reload
> ```
> Single-zone installations (`1 heating circuit`, `no mixer module`) remain **100% unchanged** with zero extra entities and zero extra eBUS traffic.

### Highlights Since `v1.4.1`

### Added
- **Opt-In Multi-Zone Support (Zones 1–3) & `VR 71` / `FM5` / `RED-5` Expansion Module (closes #27, closes #28):**
  - Added `heating_circuits` (`1`–`3`, default `1`) and `mixer_module` (`none`, `VR 70`, `VR 71`) in Config Flow and Reconfigure Flow with automatic eBUSd TCP pre-detection and registry cleanup when downscaling.
  - Added native Zone 2 & Zone 3 `climate`, `sensor`, `number`, `select`, `switch`, and `calendar` entities (full heating & cooling Quick Veto, pre-veto `"off"` restoration, `PRESET_BOOST`, and 12-slot `b5 55` schedules across all 9 controller CSVs).
  - Bundled `vaillant/26.vr_71.csv` (`SensorData1` `S1`–`S7`, `SensorData2` `S8`–`S12` + `Sx`, `Mc1`–`Mc3` mixer/pump telemetry, `RelaisData`, `Currenterror`) with safe disconnected-probe filtering.
- **New Hardware Families: `VRC 720` Gen 1 (`15.720.csv`) & `GeniaAir / aroTHERM Split` (`76.vwz.csv`, closes #28):**
  - Bundled `vaillant/15.720.csv` with full `CIRCUIT_720` auto-detection (`ID=72000` / `720`), `[id_sw>=200]` guard on `Z1/Z2/Z3HeatingState`, and variable-length `Unknown04` to eliminate passive `ERR: invalid position` noise on older Gen 1 firmware.
  - Bundled `vaillant/76.vwz.csv` for Split hydraulic stations (`ID=VWZ00`, e.g. `HA *-5 WSB` / `aroTHERM Split`), exposing `secondary_pump_status` on `vwzio_secondary_circuit`, plus automatic thermal Wh derivation (`PrEnergyEnvYield* + PrEnergyElectric*`) when `HMU00` leaves `PrEnergyThermal*` at `0`.
- **§14a EnWG / EEBUS LPC Diagnostic Sensors (closes #30):**
  - Added disabled-by-default `LPC Power Limit (§14a EnWG)` (`lpc_power_limit`) and `LPC Nominal Max Power (§14a EnWG)` (`lpc_nominal_max_power`) with split outdoor (`08`) + hydraulic (`76`) limit aggregation, `655350 W` sentinel filtering, and per-device attributes.
- **eBUS Bus RX/TX Health Watchdog, Symbol Latency & Auto-Recovery Blueprint:**
  - Added zero-traffic **`eBUS Bus Health`** (`ok`, `tx_degraded`, `rx_stalled`, `no_signal`, `daemon_offline`), **`eBUS Communication Problem`** (`problem` binary sensor), 2-decimal **`eBUS Arbitration Latency`** (`ms` + `max_arbitration_us`), dedicated **`eBUS Symbol Latency`** (`ms`), and the official **[`ebus_watchdog_recovery.yaml`](blueprints/automation/ebus_watchdog_recovery.yaml)** Blueprint.
- **Opt-In Outdoor/Hydraulic Stats Polling with Cloud Gateway (closes #32):**
  - Added `poll_outdoor_stats_with_gateway` (`off` by default) so installations with `VR 940f` / `sensoNET` / `MiGo Link` that don't poll outdoor counters/refrigerant can opt in without polling the climate controller, plus monotonic guards for `CompressorHours`/`CompressorStarts` and `RunDataFan1Speed` polling.
- **Additional Sensors & Bilingual Catalog:**
  - Added 5 optional controller storage/system temperature probes with live passive auto-enable, `stats_cooling_hours`, `maintenance_date`, `four_way_valve`, `high_pressure_cutout`, `HMU00` monthly SCOP fallback, and the full bilingual entity & polling guide (`docs/entities.md`, `docs/entities_es.md`).
- **Multi-Instance Optional `entry_id` Across All 16 Services:**
  - Every custom service now accepts an optional `entry_id` field (translated across all 6 locales) so multi-heat-pump setups can target a specific instance while single-heat-pump setups work identically without passing it.

### Security, Reliability & Fixes
- **Strict Bus Write Error Handling:** Checked explicit `False` write returns from eBUSd TCP across DHW Boost (elevate, `load`, cancel, restore — preserving pending restore/store on failure), Quick Veto, Holiday Mode, Ventilation Boost, and `climate`, `water_heater`, `number`, `select`, `switch`, `datetime`, and `time` entities.
- **Retained MQTT, Validation & Zone Guards:** Prevented broker-retained MQTT frames from switching active circuits or triggering physical side effects; rejected `bool`/`NaN`/`Inf` in `get_float()`/`get_int()`; validated and bounded all persisted veto/boost/ventilation stores; strictly validated Holiday calendar dates/times and `end > start` (cancelling cooling veto across all configured zones); enforced `1 <= zone <= heating_circuits`; cancelled `_optional_live_poll_task` on unload; and snapshotted coordinator dicts in service loops.
- **Privileged Service Authorization & Input Hardening:** Required HA administrator privileges for human-initiated calls to `send_hex_command`, `write_parameter`, `read_parameter`, and un-anonymized `dump_mqtt_values` / `record_topic_changes` (preserving system automations); enforced identifier/payload validation with no MQTT fallback on unsafe payloads; restricted `send_hex_command` overrides to configured enabled TCP endpoints with hex length/timeout/error guards; and strictly validated `mqtt_prefix` in Config Flow.
- **Hardened CSV Installer, Blueprint & CI:** Pinned `CSV_INSTALL_ONE_LINER` to the exact release tag, added HTTP retry/404 discrimination, ref validation + `v` normalization, fail-closed GitHub API behavior, symlink rejection, and atomic file replacement in `scripts/install_ebusd_csvs.sh`; added SemVer validation in `ebusd_csv_auto_update.yaml`; enabled Hassfest/HACS on `feat/**` branches; and updated `Home Assistant 2026.12` `DeviceInfo` compatibility.
- **Instant Optimistic Derived-Status Feedback:** Immediate UI status updates + delayed `/get` confirmations for Holiday Mode, DHW Boost cancellation, Cooling Season Lock 1, and Multi-Zone Ventilation Boost.

*(Full per-beta development breakdown from `1.5.0-beta.1` through `1.5.0-beta.8` is preserved below.)*

---

## [1.5.0-beta.8] - 2026-12-16

> [!IMPORTANT]
> **CSV note for this beta:** No `.csv` file definitions changed since `v1.5.0-beta.7`. If you are upgrading from an earlier version (or want to test the hardened `install_ebusd_csvs.sh` updater), run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.5.0-beta.8/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.5.0-beta.8 --reload
> ```

### Added
- **eBUS Symbol Latency Diagnostic Sensor (`sensor_descriptions.py`, `coordinator.py`, `icons.json`, all 6 locales):**
  - Added dedicated `eBUS Symbol Latency` (`ebusd_symbol_latency`, in `ms`, 2 decimals) alongside 2-decimal `eBUS Arbitration Latency` (`ms`) so single-millisecond arbitration figures no longer round to `0`.
  - Exposed `secondary_pump_status` as an attribute on `vwzio_secondary_circuit` for Split `VWZ00` (`76.vwz.csv`) installations.
  - Added missing UI icons in `icons.json` for `ebus_bus_health`, `ebusd_symbol_latency`, and `ebus_bus_problem`.

### Security & Hardening
- **Privileged Service Authorization & Input Validation (`__init__.py`, `coordinator.py`, `config_flow.py`):**
  - Required Home Assistant administrator privileges for human-initiated calls to `send_hex_command`, `write_parameter`, `read_parameter`, and un-anonymized `dump_mqtt_values` / `record_topic_changes` (preserving `user_id=None` automation/script calls).
  - Enforced strict identifier (`[A-Za-z0-9_.-]{1,64}`) and payload validation (rejecting control chars, whitespace, quotes, `NaN`/`Inf`, and >256-char payloads) across `async_write_parameter`, `async_request_get`, `read_parameter`, and `write_parameter` so unsafe payloads fail closed without falling back to MQTT.
  - Hardened `send_hex_command` with even-length/max-128-char hex validation, `entry_id` binding, strict restriction of `host`/`port` overrides to configured enabled entries, socket drain/close timeouts, oversized-line `ValueError` handling, and case-insensitive/empty `ERR:` detection.
  - Added strict MQTT topic prefix validation in `config_flow.py` rejecting wildcards (`+`, `#`), empty segments, whitespace, and control characters.
- **CSV Installer & Auto-Update Blueprint Hardening (`scripts/install_ebusd_csvs.sh`, `blueprints/automation/ebusd_csv_auto_update.yaml`):**
  - Validated and normalized `GIT_REF` (blocking `..`, query/fragment, and whitespace; normalizing bare SemVer tags to `vX.Y.Z`), switched GitHub `releases/latest` API failure to fail-closed instead of silently falling back to `main`, rejected symbolic links in target/backup paths, and wrote CSV updates atomically via same-directory temporary files.
  - Validated and normalized `installed_version` against a strict SemVer pattern in `ebusd_csv_auto_update.yaml` before invoking `shell_command`.
- **CI Workflows & Docs (`.github/workflows/validate.yml`, `.github/workflows/release.yml`, `SECURITY.md`, `ebusd-configuration/README.md`):**
  - Enabled Hassfest & HACS validation on `feat/**` branches, disabled unnecessary git credential persistence on checkout steps, and passed `github.ref_name` through an environment variable in `release.yml`.

### Fixed
- **Strict Write Error Propagation on DHW Boost & Control Entities (`coordinator.py`, `climate.py`, `water_heater.py`, `datetime.py`, `time.py`):**
  - Checked explicit `False` write failures across DHW boost elevation, `HwcSFMode=load`, cancellation, and setpoint restoration (preserving `_pending_dhw_boost_restore` and persisted store on transient TCP failure) as well as `climate`, `water_heater`, `datetime`, and `time` entities (preventing local buffer/state mutation after failed writes).
- **Retained MQTT Side-Effect Guards & Numeric/Storage Validation (`coordinator.py`):**
  - Prevented broker-retained MQTT messages from switching active circuits or triggering DHW restore, Quick Veto, Ventilation, or Holiday side effects while still hydrating cached state.
  - Rejected `bool`, `NaN`, and `Inf` in `get_float()` / `get_int()`, validated and bounded all persisted veto/boost/ventilation restore files, strictly validated Holiday Mode calendar dates/times and `end > start` ordering (never falling back to an indefinite `01;01;99` window on malformed input), cancelled cooling quick veto across all configured zones on Holiday activation, enforced configured zone bounds (`1..heating_circuits`) across coordinator and services, cancelled `_optional_live_poll_task` on unload, and snapshotted coordinator registries during service iteration.

---

## [1.5.0-beta.7] - 2026-12-15

> [!IMPORTANT]
> **Recommended CSV update for this beta:** Updating via HACS / Home Assistant Marketplace does **not** overwrite your local `ebusd` CSV files. This release updates `vaillant/08.hmux0.csv`, `vaillant/08.hmu.csv`, and `vaillant/08.hmu.HW5103.csv` (`r;u` readable access for `RunDataHighPressureSwitch`, `RunDataFourWayValve`, `RunDataBuildingCPumpPower`, and `SubcoolingTemp`). Run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.5.0-beta.7/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.5.0-beta.7 --reload
> ```

### Added
- **eBUS Bus RX/TX Health Diagnostics & Watchdog Auto-Recovery Blueprint (`coordinator.py`, `sensor_descriptions.py`, `binary_sensor.py`, `blueprints/automation/ebus_watchdog_recovery.yaml`, all 6 locales):**
  - Added zero-traffic **`eBUS Bus Health`** (`enum`: `ok`, `tx_degraded`, `rx_stalled`, `no_signal`, `daemon_offline`) and **`eBUS Communication Problem`** (`problem` binary sensor) diagnostic entities on the Outdoor Unit, tracking live RX vs sustained active `r1` TX freshness (requiring `>= 2` spaced `r1` reads or `poll > 0` so `--pollinterval=0` never false-triggers), transient TCP/MQTT bus errors (`ERR: SYN received`, `arbitration lost`, `read timeout`), and `ebusd info` `max_symbol_latency_ms` + exact `max_arbitration_us` (also exposed as attributes on `eBUS Arbitration Latency`).
  - Added the **`ebus_watchdog_recovery.yaml`** Blueprint (continuous template fault timer across oscillating fault states, staged adapter recovery action + optional `hassio.addon_restart` escalation + anti-loop cooldown + notifications) and documented the optional `rest_command` for `adapter.ebusd.eu` Shield v5 / C6 / Stick adapters.
- **Optional Controller Probes with Live Passive Auto-Enable (`sensor_descriptions.py`, `coordinator.py`, `const.py`, all 6 locales):**
  - Added 5 disabled-by-default temperature sensors on the **Climate Controller** (`SystemFlowTemp`, `HcStorageTempTop`, `HcStorageTempBottom`, `HwcStorageTempTop`, `HwcStorageTempBottom`) that remain silent until a valid finite **live (non-retained)** reading arrives on the bus (one-shot passive auto-enable that never overrides manual user disables) and poll on demand if enabled manually without a gateway.
- **Additional Outdoor & Controller Diagnostic Sensors (`sensor_descriptions.py`, `binary_sensor.py`, `const.py`, all 6 locales):**
  - Added `stats_cooling_hours` (`RunStatsCoolingHours`), `maintenance_date` (`MaintenanceDate` with `next_maintenance_date` attribute), `four_way_valve` (`RunDataFourWayValve`), and `high_pressure_cutout` (`RunDataHighPressureSwitch`, NC polarity).
  - Added `HMU00` `CopHcMonth` / `CopHwcMonth` fallback for hardware monthly SCOP sensors (`hw_scop_hc_month`, `hw_scop_hwc_month`).
- **Bilingual Entity Catalog & Polling Architecture Guide (`docs/entities.md`, `docs/entities_es.md`, `README*.md`):**
  - Documented every exposed entity by device, the 6-tier collision-safe polling model, and why each disabled-by-default entity group starts hidden, plus `heatpump-hydraulic-card` references.

### Changed
- **Outdoor CSV Polling & Freshness-Aware Fallback (`08.hmux0.csv`, `08.hmu.csv`, `08.hmu.HW5103.csv`, `coordinator.py`, `const.py`):**
  - Switched `RunDataHighPressureSwitch`, `RunDataFourWayValve`, `RunDataBuildingCPumpPower`, and `SubcoolingTemp` in `08.*` CSVs to readable `r;u` and updated TCP & MQTT `08.*` CSV Repair checks (`find -f RunDataHighPressureSwitch`) to detect outdated outdoor definitions cleanly.
  - Added freshness-aware polling filtering (`_filter_stale_poll_messages`) so registers already arriving fresh via `r1`/`r9` or a gateway are skipped automatically, and moved the 5 `r9;u` refrigeration safety-net probes (`RunDataHighPressure`, `RunDataAirInletTemp`, `RunDataCompressorInletTemp`, `RunDataCompressorOutletTemp`, `RunDataEEVOutletTemp`) from the fast fallback cycle to the hourly slow fallback cycle so short `fallback_poll_interval` values never overlap `ebusd` native `r9` polling.
  - Added `RunDataBuildingCPumpPower` and `SubcoolingTemp` to fast fallback and `GlobalSystemOff` to on-demand 6 h optional polling when enabled.
- **Version-Pinned CSV Installer Command (`const.py`):**
  - `CSV_INSTALL_ONE_LINER` (used in Config Flow and Repair popups) now always pins both the script download URL and `-v <tag>` to the exact running release tag from `manifest.json` (both pre-releases and stable releases), preventing script/CSV mismatches across future releases.

### Fixed
- **Instant Derived-Status UI Feedback for Holiday, DHW Boost, Cooling Lock 1 & Multi-Zone Ventilation (`coordinator.py`, `switch.py`, `climate.py`):**
  - `async_activate_holiday_mode()` now applies optimistic `holidayaway` state to active zone statuses (`Z1Status`–`Z3Status`) and `HwcStatus` (only when the holiday window starts immediately, leaving future-scheduled holidays untouched) and schedules delayed `/get` confirmations, eliminating the ~30 s UI lag on gateway setups; `async_cancel_holiday_mode()` likewise clears `HwcStatus` and confirms `Z<n>ActualRoomTempDesired`.
  - `async_cancel_dhw_boost()` now clears stale `HwcStatus='load'` optimistically and schedules `/get` confirmation so `water_heater` leaves `boost` immediately instead of lingering until the next gateway poll (`async_trigger_dhw_boost()` also schedules `HwcStatus` confirmation).
  - Opening or closing Cooling Season Lock 1 (`SaunierGeniaCoolingSeasonSwitch` and `climate.py` auto-bypass) now updates `CoolingReleaseStatus` optimistically only when writes succeed (and `"on"` only when the date window covers today) and schedules `/get` confirmation, preventing switch bounce-back on turn-off and keeping `climate` in sync.
  - `async_activate_ventilation_boost()` and `async_cancel_ventilation_boost()` now apply optimistic status updates and `/get` confirmations across all active heating zones (`Z1`–`Z3`).
- **Separate Retained MQTT Cache from Live Freshness & Auto-Enable (`coordinator.py`):**
  - Tracked live (non-retained) MQTT timestamps separately from retained cache timestamps so stale broker-retained values still hydrate initial state without suppressing fallback/optional polling or triggering spurious passive auto-enable on startup.
- **Hardened CSV Installer HTTP & Network Error Handling (`scripts/install_ebusd_csvs.sh`):**
  - Distinguished confirmed `HTTP 404` responses from network/timeout/HTTP `5xx` errors with up to 3 automatic retries and portable POSIX `awk` header parsing in the `wget` fallback; `[skipped]` is now allowed **only** on confirmed `404` for known legacy tags predating a newly added CSV, aborting cleanly with exit code `1` (without touching the target directory) on any unexpected `404` or download failure.

---

## [1.5.0-beta.6] - 2026-12-14

> [!IMPORTANT]
> **Recommended CSV update for this beta:** Updating via HACS / Home Assistant Marketplace does **not** overwrite your local `ebusd` CSV files. This release updates `vaillant/76.vwz.csv` (decoding `secondary_pump_status` on Split `VWZ00`) and all 9 controller `15.*.csv` files (`[id_sw>=200]` guard on `Z1/Z2/Z3HeatingState` + variable-length `HEX` `Unknown04`). Run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.5.0-beta.6/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.5.0-beta.6 --reload
> ```

### Added
- **Opt-In Outdoor & Hydraulic Stats Polling with Cloud Gateway (`config_flow.py`, `coordinator.py`, `const.py`, all 6 locales, ref #32):**
  - Added the `poll_outdoor_stats_with_gateway` option so installations with `sensoNET` / `MiGo Link` (`has_migo_link = true`) can opt in to periodic outdoor/hydraulic fallback polling (lifetime counters, fan speed, energy stats) while still leaving the climate controller untouched for the cloud gateway.
  - Added `RunDataFan1Speed` polling and monotonic guards for outdoor compressor runtime/start counters (`_get_monotonic_outdoor_counter`).
  - Added community diagnostic fixture (`arotherm_plus_75_6_meh97_6_ctlv3_drag0n141.json`) to the regression test suite.

### Fixed
- **Split `VWZ00` `SecondaryCircuitStatus` Byte 2 Decoding (`76.vwz.csv`, `sensor_descriptions.py`, `coordinator.py`):**
  - Corrected `vaillant/76.vwz.csv` so byte 2 of `SecondaryCircuitStatus` (`b512 0f`) is decoded as `secondary_pump_status` on Split `VWZ00` hydraulic stations, cleanly separated from `sg_ready_status` on monobloc `VWZIO` units (`76.vwzio*.csv`).
  - Added automatic late hydraulic circuit re-hydration (`_async_on_hydraulic_circuit_changed`) when `vwz`/`vwzio` is first detected after startup.
- **Home Assistant 2026.12 `DeviceInfo` Compatibility (`__init__.py`, `coordinator.py`, ref #27, #28):**
  - Handled attribute/dict `DeviceInfo` compatibility changes introduced in Home Assistant 2026.12.
- **Older Controller Firmware CSV Guard (`15.720.csv` & all 8 `15.bas*/ctl*.csv`, ref #28):**
  - Added `[id_sw>=200]` conditional guard on `Z1/Z2/Z3HeatingState` and switched trailing `Unknown04` to variable-length `HEX` to eliminate `ERR: invalid position` on older Gen 1 `720` firmware.

---

## [1.5.0-beta.5] - 2026-12-13

> [!IMPORTANT]
> **Recommended CSV update for this beta:** Updating via HACS / Home Assistant Marketplace does **not** overwrite your local `ebusd` CSV files. This release adds **`vaillant/76.vwz.csv`** for Split hydraulic stations reporting `ID=VWZ00` (e.g., Saunier Duval `HA *-5 WSB` and Vaillant `aroTHERM Split`). Run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.5.0-beta.5/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.5.0-beta.5 --reload
> ```

### Added
- **Saunier Duval `GeniaAir Split` / Vaillant `aroTHERM Split` (`ID=VWZ00` / `76.vwz.csv`) Support:**
  - Bundled `ebusd-configuration/vaillant/76.vwz.csv` for `ID=VWZ00` hydraulic stations without affecting `76.vwzio*.csv` (initially copied from `76.vwzio.csv`, then refined in `1.5.0-beta.6` so byte 2 of `SecondaryCircuitStatus` decodes `secondary_pump_status` instead of `sg_ready_status`) and added it to `scripts/install_ebusd_csvs.sh`.
  - Added `HYDRAULIC_CIRCUITS` (`vwzio`, `vwz`, `vwz00`) dynamic MQTT aliasing, `resolve_circuit()` routing, address `76` hardware scan detection, and Repair check support in `const.py` & `coordinator.py`.
  - Added `GeniaAir Split 4/6/8/12`, `aroTHERM Split VWL 35–125/5 AS`, and `HA *-5 WSB` / `VWL *7/5 IS` / `VWL *8/5 IS` / `GeniaSet Split FEW 190-5` indoor hydraulic station models to the setup/reconfigure selectors (`const.py`).

### Fixed
- **Derive Cumulative Thermal Energy & COP/EER When `HMU00` Leaves `PrEnergyThermal*` at `0` (`coordinator.py`, `sensor_descriptions.py`, `sensor.py`):**
  - On `HMU00 SW=0522 HW=5103` (GeniaAir Split / aroTHERM Split), `b5 16` `PrEnergyElectric*` and `PrEnergyEnvYield*` report accurate Wh totals while `PrEnergyThermalHc`/`Hwc`/`Cool` remain fixed at `0`.
  - `get_outdoor_thermal_energy_wh()` now automatically derives delivered thermal Wh from `PrEnergyEnvYield* + PrEnergyElectric*` (heating/DHW) or `PrEnergyEnvYieldCool` (cooling) whenever `PrEnergyThermal* <= 0` and `PrEnergyEnvYield* > 0`, restoring accurate `energy_thermal_*`, `calculated_hc_cop`, `calculated_hwc_cop`, `calculated_cool_eer`, and `calculated_global_efficiency` without affecting `HMUX0` or units that report positive `PrEnergyThermal*`.

---

## [1.5.0-beta.4] - 2026-12-13

> [!IMPORTANT]
> **Recommended CSV update for this beta:** Updating via HACS / Home Assistant Marketplace does **not** overwrite your local `ebusd` CSV files. If you already updated CSVs for `v1.5.0-beta.2` or `beta.3`, no CSV changes are required; otherwise run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.5.0-beta.4/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.5.0-beta.4 --reload
> ```

### Fixed
- **§14a EnWG / EEBUS LPC Split Limit Aggregation (`sensor_descriptions.py`, `sensor.py`, ref #30):**
  - Vaillant/Saunier Duval EEBUS gateways (`f1`) distribute active §14a EnWG limits independently across both power consumers — sending the compressor cap to the outdoor unit (`08` `hmu`/`hmux0`, e.g. `1500 W`) while capping the immersion heater (`76` `vwzio`) to `0 W`. Previously `lpc_power_limit` prioritized `vwzio` first and reported `0 W` whenever the heater was capped.
  - `_get_lpc_power_limit` now reads both `08` and `76` and sums active limits (`< 655350 W`), returning `None` (`Unknown`) when all reporting devices hold the `655350 W` inactive sentinel.
  - Added per-device breakdown attributes (`outdoor_unit_limit_w`, `hydraulic_interface_limit_w`, `outdoor_unit_raw_w`, `hydraulic_interface_raw_w`, `gateway_lpc_signal` subscribed to `15.*` `GatewayLpcSignal`) and dual-device on-demand 6 h polling for `LpcNominalPowerRange` (`outdoor_unit_nominal_*_w` + `hydraulic_interface_nominal_*_w`).
- **Prevent Legacy `hmu/Yield*` kWh Leak on `HMUX0` Units (`sensor_descriptions.py`, ref #27):**
  - Added the `active_outdoor_circuit in (CIRCUIT_HMU, CIRCUIT_HMU00)` guard to `_get_env_yield_hc_wh`, `_get_env_yield_hwc_wh`, `_get_env_yield_cool_wh`, and `_get_thermal_cool_wh` (matching `_get_thermal_hc_wh` and `_get_thermal_hwc_wh`), preventing stale retained `ebusd/hmu/Yield*` whole-kWh topics from temporarily dipping `total_increasing` Wh sensors on `HMUX0` units.

### Changed
- **Streamlined `v1.5.0` Outdated CSV Repairs (`coordinator.py`, `strings.json`, all 6 locales):**
  - Simplified TCP and MQTT outdated-CSV checks to verify only the latest `v1.5.0` signature per board (`Hc3CircuitType` on all controller CSVs, `SensorData1` when `VR 71` is enabled, `HMUStatusCode` `building_circuit_head_limit_active` on `08.hmux0.csv`, `YieldCooling` `,ulg,,kwh` on `08.hmu*.csv`, and `LpcPowerLimit` on `76.vwzio*.csv`).
- **Documentation (`README*.md`, `docs/*.md`, `ebusd-configuration/*.md`):**
  - Updated all English and Spanish documentation for `v1.5.0` (opt-in multi-zone Zones 1–3, `VR 71 / FM5`, `VRC 720` Gen 1 `15.720.csv`, and §14a EnWG LPC diagnostic sensors).

---

## [1.5.0-beta.3] - 2026-12-11

> [!IMPORTANT]
> **Recommended CSV update for this beta:** Updating via HACS / Home Assistant Marketplace does **not** overwrite your local `ebusd` CSV files. If you already updated CSVs for `v1.5.0-beta.2`, no CSV changes are required; otherwise run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.5.0-beta.3/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.5.0-beta.3 --reload
> ```

### Added
- **§14a EnWG / EEBUS LPC Diagnostic Sensors (`sensor_descriptions.py`, `sensor.py`, closes #30):**
  - Added two disabled-by-default diagnostic sensors on the **Hydraulic Interface** device (`76.vwzio`, with automatic `08.hmu` / `08.hmux0` fallback) across all 6 locales:
    - **`LPC Power Limit (§14a EnWG)`** (`lpc_power_limit`): 100% passive (`uw`) power limit sensor in `W`; filters the `655350 W` inactive sentinel (`None` when no limitation is active) and exposes `lpc_active`, `raw_value_w`, `nominal_min_power_w`, and `nominal_max_power_w` attributes.
    - **`LPC Nominal Max Power (§14a EnWG)`** (`lpc_nominal_max_power`): maximum / failsafe nominal power in `W` (`LpcNominalPowerRange`, with `nominal_min_power_w` attribute) polled on demand every 6 h only while enabled (zero bus traffic while disabled).

### Fixed
- **Suppress Repeating `ERR: invalid position` Fallback Polls on Older Firmware (`coordinator.py`, ref #28):**
  - Registers that return deterministic `ERR: invalid position` on older hardware/firmware (e.g., `720 SW=0122` `Z1/Z2HeatingState`, `HMU00 SW=0607` `PowerStatus`, `VWZIO SW=0607` `PowerStatus`/`RunStatsHeaterHc`/`RunStatsHeaterHwc`) are now suppressed from periodic fallback polls for the session (and self-heal automatically if valid telemetry later arrives). Transient errors (`timeout`, `no signal`, `busy`, `element not found`) are never suppressed.
- **Climate Controller Model Label Preserved After Reconfigure (`coordinator.py`, `entity.py`, `const.py`, ref #28):**
  - Refreshing the detected controller circuit from live MQTT traffic (e.g., `ebusd/720/...`) now updates `model` in the Home Assistant Device Registry (`model_only=True`, preserving real detected `SW`/`HW` versions) so the label does not revert to `VRC 720/3 (BASV3)` after Reconfigure.
- **Clean Reconfigure Reload Without HA Update-Listener Warning (`config_flow.py`, `__init__.py`, ref #28):**
  - Switched Reconfigure flow to `async_update_entry` + `async_abort(reason="reconfigure_successful")` and taught `_async_update_listener` to trigger a single reload when `entry.data` changes, eliminating the Home Assistant Core warning *"has an update listener and should use it for scheduling a reload"*.

---

## [1.5.0-beta.2] - 2026-12-11

> [!IMPORTANT]
> **Recommended CSV update for this beta:** Updating via HACS / Home Assistant Marketplace does **not** overwrite your local `ebusd` CSV files. To pull all `v1.5.0-beta.2` CSVs (including the new `vaillant/15.720.csv` for Gen 1 `VRC 720` `ID=72000`, `vaillant/26.vr_71.csv`, and HC2/HC3 + Z2/Z3 registers across all 9 controller CSVs), run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.5.0-beta.2/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.5.0-beta.2 --reload
> ```
> Single-zone installations (`1 heating circuit`, `no mixer module`) remain **100% unchanged** with zero extra entities and zero extra eBUS traffic.

### Added
- **Vaillant `sensoCOMFORT VRC 720` Gen 1 (`ID=72000` / `15.720.csv`) Support (ref #28):**
  - Bundled `ebusd-configuration/vaillant/15.720.csv` (kept byte-for-byte in sync with all 8 other controller CSVs, including HC1–HC3, Z1–Z3, and 12-slot `b5 55` weekly schedules) and added it to `scripts/install_ebusd_csvs.sh`.
  - Added native `CIRCUIT_720 = "720"` support across `CONTROLLER_CIRCUITS`, `TEN_MINUTE_STEP_CONTROLLER_CIRCUITS`, passive `scan.15` detection (`72000` / `720`), eBUSd TCP hardware/manufacturer pre-detection (`Vaillant`), and Device Registry model display (`sensoCOMFORT VRC 720 (72000)`).

### Fixed
- **CSV Installer Backwards Compatibility (`scripts/install_ebusd_csvs.sh`):**
  - Marked `vaillant/15.720.csv` and `vaillant/26.vr_71.csv` as optional in `is_optional_csv()` so pinned older release tags (`-v v1.4.1` / `v1.4.0` / `v1.3.2`) continue to download cleanly without aborting.
- **Release Workflow Resilience (`.github/workflows/release.yml`):**
  - Uploaded `arotherm_genia_ebusd.zip` before SLSA provenance attestation (with `continue-on-error: true` on attestation) so transient Sigstore transparency log `500` errors never block HACS ZIP releases.

---

## [1.5.0-beta.1] - 2026-12-11

> [!IMPORTANT]
> **Recommended CSV update for this beta:** Updating via HACS does **not** overwrite your local `ebusd` CSV files. To pull the `v1.5.0-beta.1` CSVs (including the new `26.vr_71.csv`, HC2/HC3 & Z2/Z3 registers across all 8 controller CSVs, `76.vwzio*.csv` LPC registers, and the `HMU00 YieldCooling` fix), run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/v1.5.0-beta.1/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.5.0-beta.1 --reload
> ```
> Single-zone installations (`1 heating circuit`, `no mixer module`) remain **100% unchanged** with zero extra entities and zero extra eBUS traffic.

### Added
- **Opt-In Multi-Zone Support (Heating/Cooling Zones 1–3, ref #27):**
  - Added `heating_circuits` (1–3, default `1`) and `mixer_module` (`none`, `VR 70 / FM3 / RED-3`, `VR 71 / FM5 / RED-5`) options in Config Flow and Reconfigure Flow with automatic eBUSd TCP pre-detection (`Hc2CircuitType`, `Hc3CircuitType`, `scan.52` / `scan.26`) and automatic entity/device registry cleanup when downscaling.
  - Added full `Hc2*` / `Hc3*` and `Z2*` / `Z3*` registers (including 12-slot `Z2Timer` / `Z3Timer` / `Z2CoolingTimer` / `Z3CoolingTimer` weekly schedules) across all 8 bundled controller CSVs (`15.bass2`, `15.bass3`, `15.basv2`, `15.basv3`, `15.ctls2`, `15.ctls3`, `15.ctlv2`, `15.ctlv3`).
  - Added native Zone 2 & Zone 3 `climate`, `sensor`, `number`, `select`, `switch`, and `calendar` entities (with full heating and cooling Quick Veto, pre-veto `"off"` restoration, `PRESET_BOOST`, `Z2/Z3QuickVetoDuration` re-triggering, and `quick_veto` / `cancel_quick_veto` / `set_weekly_timer` / `read_time_program` / `write_time_program` service support).
- **VR 71 / FM5 / RED-5 Mixer & Solar Expansion Module (`26.vr_71.csv`, ref #27):**
  - Bundled `vaillant/26.vr_71.csv` (and updated `scripts/install_ebusd_csvs.sh` and CSV Repair detection) with passive/on-demand decoding for `SensorData1` (`S1`–`S7`), `SensorData2` (`S8`–`S12` + `Sx`), `Mc1Data`–`Mc3Data` mixer/pump telemetry, and `RelaisData` (`R1`–`R13`).
  - Safe handling of disconnected NTC probes (`cutoff` / `-` / `null` return `None` on numeric sensors without raising `ValueError`).
  - Complete UI, entity, config flow, and service translations across all 6 languages (`en`, `es`, `de`, `fr`, `it`, `pt`).
- **Hydraulic Module LPC Registers (`76.vwzio.csv`, `76.vwzio.HW0504.csv`):**
  - Added `b5 31` `LpcPowerLimit` and `LpcNominalPowerRange` passive/read definitions.

### Fixed
- **Strict Bus Write Failure Handling (`coordinator.py`, `number.py`, `select.py`, `switch.py`):**
  - Checked explicit `False` return values from `async_write_parameter` (when eBUSd TCP exhausts bus retries) across heating/cooling Quick Veto activation, cancellation, and deferred `"off"` restoration, Holiday Mode, Ventilation Boost, and Number/Select/Switch entities — raising `HomeAssistantError` and rolling back or persisting deferred restores instead of leaving stale state or zones stuck on.
- **Home Assistant 2026.8+ Device Registry Deprecation (`__init__.py`):**
  - Migrated mixer device lookup from deprecated `device_registry.async_get_device` to `async_get_device_by_identifier` with automatic legacy fallback.
- **`HMU00` Cooling Energy Yield Scaling (`08.hmu.csv`, `08.hmu.HW5103.csv`):**
  - Decoded `YieldCooling` (`05ff322c`) as raw 32-bit `ULG` kWh without `/10` divisor.

---

## [1.4.1] - 2026-12-04

> [!IMPORTANT]
> **Recommended CSV update:** Updating via HACS / Home Assistant Marketplace does **not** overwrite your local `ebusd` CSV files. Update all bundled CSVs (including `76.vwzio.csv` / `76.vwzio.HW0504.csv` passive SG Ready decoding, 12-slot schedules across all 8 controller CSVs, `08.hmux0` / `08.hmu*` `HwcOperatingMode` & `S.272`, solar thermal registers, and `f6.netx2.csv`) in one command with automatic backup and live reload:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh -s -- --reload
> ```
> Built-in Home Assistant Repair notices (via both eBUSd TCP `find` and live MQTT checks) will automatically alert you if any pre-v1.4.1 CSV remains loaded.

### Added
- **Live Passive SG Ready / EVU Contact Status (`76.vwzio.csv`, `76.vwzio.HW0504.csv`, `sensor_descriptions.py`, closes #24):**
  - Reverse-engineered and verified all 4 SG Ready states from byte 2 of the passive 10-second `10 → 76 b5 12 0f` hydraulic status poll (credit: `@rmalbrecht` for live FEMS SG Ready captures): `0x00 = normal` (SG Ready 2), `0x01 = pv_boost` (`ME`/PV active, SG Ready 3), `0x02 = evu_lock` (`EVU`/`S21` active, SG Ready 1), and `0x03 = evu_lock_pv_boost` (both active, SG Ready 4 — where `S21` EVU lockout takes precedence on Vaillant boards).
  - Unified `SecondaryCircuitStatus` (`b512,0f`) in `76.vwzio*.csv` to decode `storage_temp`, `sg_ready_status`, `buffer_temp`, and `pressure` passively every 10 seconds with zero extra bus traffic (keeping `StationState` `b512,0f0613` intact).
  - Added the **`SG Ready / EVU Status`** (`sg_ready_status`) enum sensor on the Hydraulic Interface device (all 6 locales, dynamic icons, attributes `sg_ready_state`, `me_pv_contact`, `evu_lock_contact`, `multi_input_setting`, and automatic legacy `HEX:7` fallback until the CSV is updated).
- **Multifunction Input (`ME`) Diagnostic Sensor & Gateway Connection Clarity (ref #24):**
  - Added the **`Multifunction Input Function`** (`multi_input_setting`, `b524 020000006a00`) diagnostic enum sensor (`off` / `circulation` / `photovoltaic` / `cooling`) on the Climate Controller device across all 6 locales.
  - Renamed the display label of `binary_sensor.app_session_status` to **`Internet Gateway Connection`** (preserving entity/unique IDs) and exposed the raw `b5 31 03` `GatewayLpcSignal` value (`absent` / `present`) as the `lpc_signal` attribute.
- **Writable DHW Charging Profile (`HwcOperatingMode`, `D.268`) & Optional EU Data Act Sensors:**
  - Added the **`DHW Charging Mode`** (`hwc_operating_mode`) `select` entity (`eco` / `normal` / `balance`) on the Outdoor Unit device (`b5 1a 05ff3444` / `06ff3444`, hydrated and fallback-polled on both `HMUX0` and `HMU00`).
  - Added disabled-by-default diagnostic sensors with on-demand optional polling (zero traffic when disabled): **`Building Circuit Pump Modulation`** (`BuildingPumpModulation`, `HMUX0`), **`Hardware Heating SCOP (Total)`** (`RunDataScopHcTotal`), **`Hardware DHW SCOP (Total)`** (`RunDataScopHwcTotal`), and **`Backup Heater Live Power`** (`RunDataBackupHeaterPower`, `76.vwzio`).
- **Up to 12 Daily Weekly Schedule Slots for Heating, Cooling, and Silent Mode (`citoki/ebusd-time-program#18`):**
  - Empirically verified exact `b5 55` hardware limits via live `b5 55 a3` / `a5` reads: **12 slots/day** (`0x00`..`0x0b`) for `Z1Timer`, `CoolingTimer`, and `SilentTimer`, and **3 slots/day** (`0x00`..`0x02`) for `HwcTimer` and `CirculationTimer`.
  - Added on-demand `r;u`/`w` definitions for `_Slot4`..`_Slot12` (plus passive `Z1Timer_*_Slot4..12_Passive` eavesdropping rows) across all 8 controller CSVs, updated `read_time_program` (including additive `"max_slots"` field), `write_time_program`, `set_weekly_timer`, calendars, and summary sensors.
- **Full `VRC 720` / `SRC 720` Controller Family & Additional Hardware Models (`15.ctls2`, `15.ctls3`, `15.bass2`, `15.basv2`, `f6.netx2`, `76.vwzio.HW0504`, ref #15):**
  - Added bundled CSVs, automatic `scan.15` detection, manufacturer pre-detection, and 10-minute `/2` schedule step enforcement across all 8 controller variants (`BASS2`/`BASS3`/`BASV2`/`BASV3`/`CTLS2`/`CTLS3`/`CTLV2`/`CTLV3`).
  - Added `aroTHERM pro VWL 35/7.1` & `75/7.1`, `VWZ MEH 97/6`, and `uniTOWER VIH QW 190/6` hardware profiles, plus passive `f6.netx2.csv` and `NETX2 (VR 921)` gateway identification.
  - Shipped hardware-scoped `vaillant/76.vwzio.HW0504.csv` alongside `vaillant/76.vwzio.csv` (`HW=5103`).
- **Solar Thermal Support (`15.*.csv` + Native Entities with Passive Auto-Enable, ref #18):**
  - Added on-demand `r;u` solar thermal registers across all 8 controller CSVs (`FM5Config`, `SolarFlowRate`, `SolarPump`, `SolarPumpKick`, `SolarCollectorTemp*`, `SolarYieldTemp`, `SolarPumpHours`, `SolarCylinder1*`).
  - Added native disabled-by-default solar entities (`solar_pump`, `solar_collector_temp`, `solar_yield_temp`, `solar_storage_temp_bottom`, `solar_storage_temp_top`, `solar_pump_hours`, `solar_yield_total`) with one-shot passive auto-enable and stale-only on-demand polling while enabled.
- **Native `b5 16` Wh Energy Counters for `HMU00 HW=5103` (`08.hmu.csv`, `08.hmu.HW5103.csv`):**
  - Added all 13 `b5 16` Wh counter definitions to `08.hmu*.csv`, probing `PrEnergyElectricHc` on startup with automatic Wh precision upgrade on `HMU00 HW=5103` while keeping seamless kWh fallback for older `HMU` firmware.
- **Outdoor Unit Status Code `S.272` (`building_circuit_head_limit_active`, ref #19):**
  - Added `272=building_circuit_head_limit_active` (*Building circuit: Remaining feed head limit active*) to `08.hmux0.csv`, `08.hmu.csv`, `08.hmu.HW5103.csv`, `HMU_STATUS_CODES`, `icons.json`, and all 6 locales.
- **French, Italian, and European Portuguese Translations (`translations/fr.json`, `it.json`, `pt.json`):**
  - Complete UI, entity, config flow, service, and Repair localization across 6 European languages (`en`, `es`, `de`, `fr`, `it`, `pt`) with 100% key and placeholder parity tests.
- **Home Assistant 2026.12 & Legacy Compatibility (`entity.py`, `__init__.py`, `config_flow.py`, `time_programs.py`):**
  - Prefer `probatio` on Home Assistant 2026.12+ with automatic fallback to `voluptuous` on older releases.
  - Added automatic `via_device_id` (HA 2026.6+, including HA 2026.12 `DeviceInfo` dataclass) vs legacy `via_device` (HA 2024.12–2026.5) compatibility detection.
- **Security CI, SLSA Build Provenance & Funding Links:**
  - Added Bandit (`-ll`), CodeQL, Dependabot, `SECURITY.md`, SLSA build provenance attestation (`actions/attest-build-provenance@v4`) on release ZIPs, `.github/FUNDING.yml`, and Home Assistant Marketplace 1-click install links.

### Fixed
- **Endless Home Assistant Reload Loop on `HMU00 HW=5103` (fixes #16):**
  - Stopped speculatively disabling the 3 outdoor `b5 16` electrical sensors on first `hmu` discovery (which caused HA Core to reload the entry every ~30 s when re-enabled on `PrEnergyElectricHc`); they are now only disabled if `hmu/PrEnergyElectricHc` returns a definite bus refusal.
- **False Outdated/Missing CSV Repairs on Stale Retained MQTT Topics & `CurrentConsumedPower`/`CurrentYieldPower` (fixes #13):**
  - Removed `CurrentConsumedPower` and `CurrentYieldPower` from `UPSTREAM_DEFAULT_CSV_MESSAGES`.
  - Ignored retained (`retain=True`) orphaned legacy/upstream MQTT topics, retained semicolon payloads, and retained `ERR:` frames when activating CSV Repairs (and skipped aliasing retained upstream topics so broker leftovers never overwrite modern telemetry on HA restart).
  - Updated CSV Repair detection (TCP `find` + live MQTT) to verify the latest v1.4.1 signatures across controller (`Z1Timer_Monday_Slot12`), outdoor (`HwcOperatingMode` + `HMUStatusCode S.272`), and hydraulic (`RunDataBackupHeaterPower` + `SetMode D1C` + `SecondaryCircuitStatus sg_ready_status`) CSVs.
- **Multi-Signal Defrost Detection When `S.272` Displaces `S.516` into Slot 2 (ref #19):**
  - Hardened `coordinator.is_defrost_active` to detect defrost from `HMUStatusCode` slot 1 (`516`), slots 2–5 (`0402` LE UIN16 in `data`), `PowerStatus` (`defrost` / `4`), or `StateCompressor.mode_flags == 110`.
- **eBUSd CSV Wire Fixes & EU Data Act Alignment (`ebusd-configuration#660`, `#690`, `#719`, `#745`):**
  - Upgraded `CompressorSilentOperationLevel` (`b5 1a 05/06 ff 34 28`) from 1-byte `UCH` to 2-byte `UIN`, `CurrentYieldPower`/`CurrentConsumedPower` (`08.hmu*.csv`) to 32-bit `SLG,10`, `SetMode` `hwcflowtempdesired` from `UCH` to `D1C` across all outdoor/hydraulic CSVs, and `RunStats*` counters to 32-bit `ULG`.
  - Corrected `08.hmu*.csv` refrigerant addresses (`a60e`, `a70e`, `a80e` `RunDataSuperheatTarget`, `a90e`, `aa0e`, `ac0e` `RunDataSubcoolingTarget`, `b608`) and preferred byte 3 (`modulation`) in `_get_compressor_modulation()` on modern CSVs.
  - Removed the clashing `AppSessionStatus` (`b531,0301`) row across all 8 controller CSVs so `GatewayLpcSignal` (`b531,03`) decodes cleanly, and removed hardcoded `(BASS3)` suffixes from controller energy sensor labels.
- **eBUSd CSV Updater Add-on Host Auto-Detection & HA `shell_command` Pipe Quirk (fixes #17):**
  - `scripts/install_ebusd_csvs.sh` now auto-probes Supervisor, `/addon_configs/*_ebusd`, and known HA add-on hostnames (`b4d7ad18-ebusd`, `2ad9b828-ebusd`, `local-ebusd`, `ebusd`, `127.0.0.1`), and `docs/installation*.md` wraps the Option C `shell_command` in `sh -c '...'` with positional `{{ tag }}` forwarding.

---

## [1.4.0] - 2026-11-28

> [!IMPORTANT]
> **Recommended CSV update:** Updating via HACS does **not** overwrite your local `ebusd` CSV files. Update all bundled CSVs (including the new `52.vr_70.csv` and EU Data Act register alignments in `08.hmux0.csv`, `08.hmu*.csv`, `76.vwzio.csv`, and `15.*.csv`) in one command with automatic backup and live reload:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh -s -- --reload
> ```
> Built-in Home Assistant Repair notices will automatically alert you if any pre-v1.4.0 CSV remains loaded.
>
> **Renamed diagnostic counters:** Verified against official Vaillant / Saunier Duval EU Data Act exports, `RunStatsHwcStarts` → `RunStatsHwcValveSwitches` (`stats_hwc_valve_switches`, DHW 3-way valve switches) and `RunStatsDeiceHours`/`RunStatsDeiceStarts` → `RunStatsCondensateTrayHeaterHours`/`RunStatsCondensateTrayHeaterSwitches` (`stats_condensate_tray_heater_*`, condensate tray heater). Obsolete entities are automatically purged on upgrade, and backward-compatible fallbacks keep reading older CSVs until you update them.

### Added
- **Optional VR 70 / RED-3 Mixer & Solar Expansion Module Support (`52.vr_70.csv`, `entity.py`, `sensor_descriptions.py`, `binary_sensor.py`, refs #14):**
  - Bundled self-contained `ebusd-configuration/vaillant/52.vr_70.csv` (aligned with upstream `52.vr_70.tsp`: `SensorData` `s1`–`s6`, `SetActorState`, `Mc1Operation`, `Mc2Operation`, `Currenterror`, `Errorhistory`, `Clearerrorhistory`) and added it to `scripts/install_ebusd_csvs.sh`.
  - Added an opt-in **VR 70 (`has_vr70`)** toggle in Initial Setup and Reconfigure (disabled by default so setups without a VR 70 stay clean), exposing a dedicated **VR 70 (Mixer / Expansion Module)** device with `VR 70 Sensor S1`–`S6`, `MC1`/`MC2` flow setpoint, mixer position & pump (`MC2` disabled by default), `VR 70 Active Error` (wired into `active_fault` and `system_health_alert`), and automatic `SW`/`HW`/serial detection on address `52`.
- **Automatic eBUS Hardware Pre-Detection & One-Line Installer in Setup Flow (`ebusd_tcp.py`, `config_flow.py`):**
  - During initial setup, probes reachable local/add-on `ebusd` TCP `info` once (reused in the TCP step with zero extra roundtrips) to pre-fill **manufacturer** (`BASS3` → Saunier Duval; `BASV3`/`CTLV2`/`CTLV3` → Vaillant), **official cloud gateway** (`f1`/`f6`), **wireless RF thermostat** (`04`/`f6` `NETX3`, distinguishing `NETX2` internet-only gateways), and **VR 70** (`52`/`53`). Falls back cleanly to defaults when `ebusd` is remote or bus scan has not completed.
  - Surfaced the one-line CSV installer command directly in setup step 1 (`confirm_prerequisites`) and in CSV Repair notices (`{install_cmd}`).
- **One-Line POSIX eBUSd CSV Installer & Updater (`scripts/install_ebusd_csvs.sh`):**
  - Auto-detects the HAOS eBUSd add-on, `/share/ebusd-configuration/en`, or `/etc/ebusd`, validates downloaded CSVs, creates timestamped backups, skips optional newer CSVs absent on older pinned release tags (e.g. `v1.3.2`), supports `--dry-run`, `--version`, `--main`, and live TCP `--reload` (`b4d7ad18-ebusd:8888` / `127.0.0.1:8888`), and skips redundant restart hints when live reload succeeds.
- **System Health Alert Binary Sensor & 3 Official Home Assistant Blueprints (`binary_sensor.py`, `blueprints/automation/`):**
  - Added aggregated `system_health_alert` binary sensor combining per-board `Currenterror` (outdoor, controller, hydraulic, and optional VR 70), genuine `HMUStatusCode` fault codes (`S.252`–`S.590`), hydraulic water pressure bounds (`< 0.8 bar` / `> 2.8 bar`), and sustained eBUS offline status (`90 s` debounce to ignore transient Wi-Fi adapter signal blips without delaying hardware faults or pressure alerts).
  - Shipped three 1-click importable HA automation blueprints:
    - `system_health_alerts.yaml` (fault, pressure, eBUS loss & maintenance alerts with recovery duration guard)
    - `pv_surplus_dhw_boost.yaml` (automated solar surplus DHW boost)
    - `ebusd_csv_auto_update.yaml` (automatic `shell_command` CSV update + notification after each HACS update, with optional `{{ tag }}` beta version tracking)
- **15 Optional Controller Energy & Yield Counters (`15.*.csv`, `sensor_descriptions.py`, `coordinator.py`):**
  - Added disabled-by-default controller energy/yield counters (`Yield*`, `PrEnergySumHc*`, `PrEnergySumHwc*`, `PrEnergySumCooling`, `PrEnergySumTotal*`, `SolarYieldTotal`) with on-demand 6-hour polling active **only** for entities explicitly enabled by the user.
- **EU Data Act Register Alignment & `PowerStatus` Defrost Mode (`08.hmux0.csv`, `08.hmu*.csv`, `76.vwzio.csv`, `binary_sensor.py`, `sensor_descriptions.py`):**
  - Added `4=defrost` to `PowerStatus` (`b5 16 14`) across `08.hmux0.csv` and `76.vwzio.csv` and wired `defrost` / `4` into `energy_integration_active`.
  - Aligned `HMUX0`/`VWZIO`/`HMU` register names, data types (`ULG` 32-bit counters), and units with official Vaillant / Saunier Duval EU Data Act exports (`RunStatsHwcValveSwitches`, `RunStatsCondensateTrayHeaterHours`/`Switches`, `RunDataBackupHeaterPower`, `RunStatsCoolingHours`, `RunDataInverterCurrentLimit`, etc.) and clarified `stats_4port_valve_*` as *Cooling / Defrost*.
  - Extended v1.4.0 CSV Repair detection (both TCP `find` and MQTT `ERR: element not found`) across all four CSV families (`PrEnergySumTotal`, `RunStatsCondensateTrayHeaterHours`, `RunStatsHwcValveSwitches`).
- **Richer Diagnostics & GitHub Issue Form Templates (`__init__.py`, `diagnostics.py`, `.github/ISSUE_TEMPLATE/`):**
  - `dump_mqtt_values` and HA Diagnostics now include sanitized `ebusd_info`, `active_repair_issues`, and `device_versions` for faster troubleshooting, alongside structured bug report and hardware support issue forms.

### Fixed
- **False Outdated CSV Repair Notices on Transient Bus Errors (`coordinator.py`, #13):** Restricted CSV probe Repair triggers to genuine `ERR: element not found` responses so transient `ERR: read timeout` / `ERR: arbitration lost` / `ERR: SYN received` glitches never flash false Repair warnings.
- **Read-Only Controller Registers & `0x3a` `DewPointOffset` (`15.*.csv`, `number.py`, refs #11):** Removed 13 erroneous write lines from read-only controller registers, dropped `w` from `0x3a` `DewPointOffset` (behaves as a read-only live calculated value; `Hc1DewPointOffset` `02 0a00` is the writable circuit 1 offset), deprecated duplicate `number.dew_point_offset`, clarified `CoolingStartDate`/`CoolingEndDate` manual cooling comments, and fixed `MultiInputSetting` data type (`UIN`).
- **Outdoor Unit `e50b`/`e60b` Cycle Counters (`08.hmux0.csv`, `08.hmu*.csv`, `sensor_descriptions.py`, `const.py`):** Reclassified `540200e50b`/`540200e60b` as passive unverified diagnostics (`RunStatsDiage50b`/`RunStatsDiage60b`) after confirming they track compressor cycles rather than the hydraulic backup heater, and automatically cleaned up the deprecated `stats_immersion_heater_*`, `stats_hwc_starts`, and `stats_deice_*` entity registry entries.
- **Fallback Polling Efficiency (`coordinator.py`):** Moved `HwcLegionellaDay` and `HwcLegionellaTime` from fast to slow hourly fallback polling.

---

## [1.3.2] - 2026-11-22

> [!IMPORTANT]
> **Recommended CSV update:** Updating via HACS does **not** overwrite your local `ebusd` CSV files. Please copy the updated `ebusd-configuration/vaillant/*.csv` files (`15.bass3.csv`, `15.basv3.csv`, `15.ctlv2.csv`, `15.ctlv3.csv`, `08.hmux0.csv`, `08.hmu.csv`, `08.hmu.HW5103.csv`, and `76.vwzio.csv`) into your `ebusd` configuration folder and restart `ebusd`. Built-in Home Assistant Repair notices will automatically alert you if any older CSV remains loaded.
>
> **Entity rename:** Register `020000002600` (`25 °C` factory default, previously mislabeled `CoolingFlowTempDesiredMax`) has been verified on hardware as the **Emergency Operation Flow Temperature** (`EmergencyFlowTempDesired`, `20–80 °C`). The old `cooling_flow_temp_desired_max` entity is cleaned up automatically on upgrade, while a message alias preserves seamless reading on older CSVs.

### Added
- **Weekly Time Program Services & Visual Editor Card Integration (`time_programs.py`, `services.yaml`):**
  - Added `arotherm_genia_ebusd.read_time_program` and `arotherm_genia_ebusd.write_time_program` response actions (`SupportsResponse.ONLY`), fully compatible with the **[eBUSd Time Program Card](https://github.com/citoki/ebusd-time-program)** (`source: arotherm_genia_ebusd`) for visual weekly schedule editing directly from Home Assistant dashboards.
  - Works 100% over MQTT (without requiring eBUSd TCP), with mandatory bus read-back verification after writing, `0xFFFF` no-op temperature preservation when DHW writes omit `temperature`, uniform-setpoint pre-validation on `HwcTimer` (matching the controller's shared `HwcTempDesired` setpoint), 1-minute resolution on `bass3`/`basv3`/`ctlv3`, and automatic 10-minute increment enforcement on `ctlv2` controllers (in both `write_time_program` and `set_weekly_timer`).
- **Read-Only Weekly Schedule Calendars (`calendar.py`):**
  - Added 5 read-only Home Assistant `calendar` entities projecting the controller's active weekly schedules (`Zone 1 Heating`, `DHW`, and `Zone 1 Cooling` enabled by default; `DHW Circulation` and `Silent Mode` hidden by default) with zero extra eBUS traffic, controlled by the new `enable_schedule_calendars` option.
- **Optional eBUSd TCP Step in Initial Setup & Reconfigure Flows (`config_flow.py`):**
  - Added an optional final step (`ebusd_tcp` / `reconfigure_ebusd_tcp`) that auto-detects and pre-fills the Home Assistant eBUSd add-on or local daemon when reachable, validates manual host/port entries, allows leaving TCP disabled to run purely over MQTT, and preserves all other options when reconfiguring.
- **New Hardware-Verified Entities & Active Fault Binary Sensor:**
  - Added `active_fault` binary sensor (consolidating outdoor, controller, and hydraulic error states), `z1_time_slot_active`, `z1_cooling_time_slot_active`, `hc1_cooling_enabled`, `hc1_dew_point_offset`, and direct `SubcoolingTemp` (D.375) support.
- **v1.3.2 CSV Repair Detection (MQTT & TCP `find`/`find -f`):**
  - Extended `outdated_controller_csv`, `outdated_hmux0_csv`, `outdated_vwzio_csv`, and `outdated_hmu_csv` Repair checks to detect pre-v1.3.2 CSVs both over MQTT (`RunStatsAuxHeaterSwitches`, `Z1QuickVetoEndTime`, `Z1TimeSlotActive`, `Hc1CoolingEnabled`) and via zero-traffic eBUSd TCP `find`/`find -f` (`SubcoolingTemp`, `ImmersionHeaterPower`, `CirculationTimer_Monday` `=ffff` padding, and `Status01` `8=venting`).

### Changed
- **Confirmed TCP Writes with Automatic Retries & Explicit Service Failure Propagation (`coordinator.py`, `__init__.py`, `time_programs.py`):**
  - When optional eBUSd TCP is enabled and healthy, `async_write_parameter` now uses synchronous `write -c <circuit> <msg> <payload>` with up to 3 retries (`0.6 s` / `1.2 s` backoff) on transient bus errors (`ERR: read timeout`, `ERR: SYN received`, `ERR: arbitration lost`, etc.), logs a warning on non-transient errors before falling back to MQTT `/set`, withholds false optimistic state if all retries fail, and returns `False` so explicit actions (`set_weekly_timer`, `write_time_program`, `write_parameter`, `set_legionella_protection`) abort cleanly instead of advancing optimistic counters.
- **Upstream CSV Alignment & Verified D-Codes (`08.hmux0.csv`, `08.hmu*.csv`, `76.vwzio.csv`, `15.*.csv`):**
  - Synced community/upstream `HMUX0`/`VWZIO` register updates (all `r;u` or `u` with zero new periodic polling): renamed `RunStatsHcStarts` → `RunStatsAuxHeaterSwitches` (D.074) and `RunDataNominalFlowRate` → `RunDataMaxResidualHead` (D.231) with backward-compatible `MESSAGE_ALIASES`, mapped `Status01` `pumpstate` `8=venting`, and added 20+ display-verified installer D-codes (`SubcoolingTemp`, `SubcoolingTargetTemp`, `ImmersionHeaterPower`, etc.).
- **Outside Average Temperature Label (`OutsideTempAvg`):** Updated the display name from `(3h)` to `(24h)` across EN/ES/DE translations to match the controller's 24-hour rolling average (`Temp. ext. acumulada 24 h`), keeping `unique_id` unchanged.
- **Documentation:** Added Home Assistant eBUSd add-on screenshot & YAML example, `--latency=50` guidance for Wi-Fi adapters (`ens:`), visual schedule editing guide for `citoki/ebusd-time-program`, updated setup/reconfigure docs, and refreshed technical reference write semantics.

### Fixed
- **Compressor Modulation Scaling (`08.hmux0.csv`, `08.hmu.csv`, `08.hmu.HW5103.csv`, `coordinator.py`):** Applied divisor `2` (`0.5 %` steps) to `StateCompressor` `modulation` and `_get_compressor_modulation()` to match the heat pump display (fixes readings showing 2× too high).
- **`CirculationTimer` & `SilentTimer` Schedule Writes (`15.*.csv`):** Replaced trailing `ign_end,,IGN:2` with `ign_end,,HEX:2,=ffff` across all 42 `w` lines in the 4 controller CSVs so `BASS3`/`BASV3`/`CTLV2`/`CTLV3` accept Circulation and Silent schedule writes instead of silently ignoring `0x0000`-padded frames.
- **`EmergencyFlowTempDesired` (`020000002600`):** Fixed mislabeled `CoolingFlowTempDesiredMax` (`15–30 °C`) to `EmergencyFlowTempDesired` (*Emergency Operation Flow Temperature*, `20–80 °C`) across all 4 controller CSVs and `number.py`.
- **`DewPointMonitoring` Register ID (`15.*.csv`):** Corrected subcommand from `020002000400` (which collided with `Hc1DesiredReturnTemp`) to `020002000500` (`r;u` / `w`).
- **Quick Veto Cancellation & Hardware End-Time Sync (`coordinator.py`):** Cancelling a heating Quick Veto now writes only `Z1SFMode = auto` (avoiding firmware re-triggering a 0.5 h veto when writing `Z1QuickVetoDuration`); countdown syncs against `Z1QuickVetoEndDate`/`Z1QuickVetoEndTime` and filters inactive `2019` sentinels.
- **Error History BCD Decoding (`08.*.csv`, `76.vwzio.csv`):** Switched `Errorhistory` timestamp fields to `BTM` / `BDA:3` (BCD) for accurate fault dates and times.
- **Instantaneous Electric Power Selection (`coordinator.py`):** Always selects the freshest reading between `RunDataElectricPowerConsumption` and `PowerStatus` rather than holding a stale primary reading.

---

## [1.3.1] - 2026-11-17

> [!IMPORTANT]
> **Recommended CSV update:** Please update `ebusd-configuration/vaillant/08.hmux0.csv`, `08.hmu.csv`, `08.hmu.HW5103.csv`, and `76.vwzio.csv` in your `ebusd` configuration folder and restart `ebusd`. Diagnostic (`*Diag*`), `Status02`, `SecondaryCircuitStatus`, and test registers are now marked passive (`u`) to avoid unintended active bus queries.

### Added
- **Mandatory Setup Prerequisites Screen (`config_flow.py`):** Added an initial confirmation step before MQTT/model setup explaining how to deploy repository CSV files (`ebusd-configuration/`), enable local `--configpath` / `--mqttjson` flags, and turn OFF **"Seed HA MQTT integration config"** (`seed_mqtt_cfg`) if using the Home Assistant eBUSd Add-on, with direct links to the documentation and a required confirmation toggle.
- **Automatic eBUSd TCP Discovery & Serial/Metadata Extraction (`ebusd_tcp.py`, `coordinator.py`):**
  - Automatically discovers reachable eBUSd TCP endpoints across Supervisor add-on metadata, known add-on hostnames (`b4d7ad18-ebusd`, `local-ebusd`), loopback, and the configured MQTT broker host during setup, options, and startup (respecting explicit opt-outs).
  - Extracts device `ID`, `SW`, `HW`, active circuit bindings (`HMU00`/`HMUX0`, `CTLV2`/`CTLV3`/`BASV3`/`BASS3`), and 28-character serial numbers directly via eBUSd TCP (`info`, `scan result`, and one-shot `read -c scan.<addr> id` fallback) right after restart without waiting for a live `scan.*` MQTT broadcast, while keeping MQTT `scan.*` detection active whenever TCP is unavailable.
- **Passive CSV & External Sweep Repairs (`outdated_vwzio_csv`, `ebusd_external_sweep`):**
  - Verifies via zero-bus-traffic eBUSd TCP `find -F type,circuit,name` whether `Status02` (`hmux0`), `RunDataDiag000b` (`hmu`/`hmu00`), and `SecondaryCircuitStatus` (`vwzio`) still declare active polling (`r`) instead of passive capture (`u`), surfacing `outdated_hmux0_csv`, `outdated_hmu_csv`, and the new `outdated_vwzio_csv` Repair notice.
  - Detects legacy add-on `seed_mqtt_cfg: true` configurations via Supervisor API or repeated unsolicited canary sweeps (`YieldHcDay`, `YieldHwcDay`, `YieldTotal`) and raises an actionable Repair notice (`ebusd_external_sweep`).
- **13 Documented Controller & Energy Entities:** Added `dew_point_monitoring`, `dew_point_offset`, `cooling_outside_temp_threshold`, `offset_outside_temp`, `continuous_heating_threshold`, `frost_override_time`, `energy_env_yield_cool`, `hc1_circuit_type`, `hc1_heat_curve_adaptation`, `hc1_mixer_movement`, `multi_relay_setting`, `maintenance_due`, and `app_session_status`.
- **Complete Startup Hydration & Two-Tier Standalone Polling:** Expanded initial startup hydration to include `OutsideTempAvg`, `HydraulicScheme`, `StateCompressor`, `RunDataElectricPowerConsumption`, refrigeration telemetry, `RunStats*`, `vwzio` counters/status, and all 5 `*_Slots` weekly schedules with dynamic active-slot expansion; split standalone (`has_migo_link: false`) polling into a 5-minute fast telemetry cycle and an hourly configuration/statistics cycle (`3600s`).

### Changed
- **Passive `76.vwzio`, `Status02`, and `*Diag*` Definitions ([#3](https://github.com/R91g/arotherm-genia-ebusd/issues/3), [#9](https://github.com/R91g/arotherm-genia-ebusd/issues/9)):** Switched `SecondaryCircuitStatus` and test frames in `76.vwzio.csv`, plus `Status02`, `Status`, `RunDataUnsupported530d`, and all `*Diag*` registers across `08.hmux0.csv`, `08.hmu.csv`, `08.hmu.HW5103.csv`, and `76.vwzio.csv` to passive (`u`).

### Fixed
- **Home Assistant 2026.11 Event-Loop Thread Safety:** Added `@callback` to coordinator watchdog and boost timeout handlers (`_async_check_watchdog`, `_async_on_dhw_boost_timeout`) and `entity.py` update callbacks so `async_write_ha_state` always runs on the Home Assistant event loop, enforced by a new AST regression test.

---

## [1.3.0] - 2026-11-16

> [!IMPORTANT]
> **Action required when updating:**
> 1. Update **all** CSV files in your `ebusd` folder (`ebusd-configuration/vaillant/`): controller (`15.*`) and outdoor unit (`08.*`) definitions changed, then restart `ebusd`. Outdated files are flagged by the built-in Repair checks.
> 2. **If using the Home Assistant eBUSd Add-on ([LukasGrebe/ha-addons](https://github.com/LukasGrebe/ha-addons)):** Ensure **"Seed HA MQTT integration config"** is turned **OFF** (`seed_mqtt_cfg: false`) in the add-on configuration and `--mqttjson` is present in `commandline_options`. (This setting is exclusive to this add-on; standalone eBUSd or Docker setups are unaffected). A legacy seeded configuration queries 160+ registers every 16 minutes, saturating the eBUS and starving high-frequency telemetry. The integration now includes an automatic Repair issue (`ebusd_slow_polling_seed`) that warns you if power telemetry updates abnormally slowly.
> 3. **Home Assistant 2024.12.0 or newer is now required** (up from 2024.4.0).
> 4. The old `Z1DayTemp` setpoint entity is removed automatically; the cooling manual setpoint now lives in a new entity (`Z1CoolingManualTemp`). If your automations, scripts or dashboards referenced the old one, point them to the new entity.
> 5. `Z1MaxFlowTempDesired` was actually Zone 1 room humidity; it now appears as the "Zone 1 Room Humidity" sensor and as `current_humidity` on the climate entity.
> 6. Default device names migrate from Spanish to English automatically; any names you customized are preserved.
> 7. **Temperature-delta units unified from `K` to `°C`:** Temperature difference/offset controls and sensors (`calculated_delta_t`, `superheat`, `subcooling`, `hc1_excess_temp`, `cylinder_charge_hyst`, `cylinder_charge_offset`, `buffer_charge_offset`) now use `°C` (`TEMPERATURE_DELTA`, `1 K = 1 °C`). Current Home Assistant versions treat `K` and `°C` as compatible `temperature_delta` units automatically (`No issue`); if an older installation displays a unit-mismatch notice under **Developer Tools → Statistics**, accept the unit update without value conversion.

### Added
- **New hardware: CTLV2 / CTLV3 controllers (`sensoHOME` / `sensoCOMFORT` / `MiSet`) and Vaillant HMU00 (HW5103) / aroTHERM Split outdoor units.** New ebusd CSV templates (`15.ctlv2.csv`, `15.ctlv3.csv`, `08.hmu.HW5103.csv`) with automatic scan detection and circuit aliasing; Split water pressure, silent mode levels, compressor hours/starts fallbacks and native COP registers. Also added UK `aroTHERM pro 7.1` and `aroTHERM plus 8.1` models. Developed with the help of community testers and not yet validated on every model; please report any mismatch in GitHub issues.
- **Persistent overrides across restarts (Store):**
  - **Cooling Quick Veto:** Timed synthetic cooling veto for scheduled and manual cooling, stored in Home Assistant so active vetos resume after a restart and restore the previous operating mode and setpoint.
  - **Heating Quick Veto from Off:** Preserves and restores `Z1OpMode = "off"` upon veto expiration even if Home Assistant restarts mid-veto or if the eBUS daemon is offline.
  - **Smart Forced DHW Boost:** Preserves original `HwcTempDesired` across restarts, automatically restoring the setpoint upon charge completion or 60-minute timeout.
- **Quick veto controls.** Adjustable veto duration (0.5–12 h), heating and cooling boost deltas, `quick_veto` / `cancel_quick_veto` actions, and a unified `quick_veto_remaining_time` countdown sensor covering both active heating and cooling quick vetos across restarts.
- **Intensive Ventilation Boost (`VentilationBoost`).** Mapped `VentilationBoost` (`b5 24`, `f900`) across all 4 controller CSVs (`15.bass3.csv`, `15.basv3.csv`, `15.ctlv2.csv`, `15.ctlv3.csv`), added **Ventilation Boost** switch, **Intensive Ventilation** (`ventilation`) preset on Zone 1 Climate, `start_ventilation_boost` / `cancel_ventilation_boost` actions, persistent 30-minute countdown sensor (`ventilation_remaining_time`), `active_preset_remaining` countdown attribute on Zone 1 Climate, and updated `outdated_controller_csv` Repair verification to flag controller CSVs missing `VentilationBoost`.
- **Holiday Date & Time precision & unified remaining-duration sensors.** Upgraded holiday start/end `datetime` entities to full date + time controls (`HolidayStartTime` / `HolidayEndTime`) with formatted hour/minute remaining attributes (`remaining_hours`, `remaining_minutes`, `remaining_formatted`), and unified `holiday_duration_remaining` and `cooling_duration_remaining` as standard `DURATION` sensors returning numeric `0` when inactive or `None` (`Unknown`, with `is_open_ended=True` attribute) when open-ended instead of untranslated `"Inactive"`/`"Open-ended"` text states.
- **Anti-legionella control.** Day selector, time entity and `set_legionella_protection` action across all controller CSVs.
- **Weekly schedules: 3 slots per day + silent mode.** Heating, cooling, DHW and circulation expand from 1 to 3 daily slots; new silent mode weekly schedule (with its own summary sensor); passive decoding of schedule writes made from the official app, without polling.
- **New telemetry sensors.** Refrigeration cycle (evaporation, condensation, superheat, subcooling and more), per-mode compressor hours and starts, hydraulic auxiliary heater statistics, active error sensors for the outdoor unit and the controller, and Zone 1 relative humidity.
- **100% explicit MDI icon coverage.** Added missing entity icons across all platforms in `icons.json` for full UI consistency without relying on fallback icons.
- **ebusd daemon health.** A daemon status binary sensor plus an optional advanced TCP connection (Options Flow) that reports daemon info, verifies loaded CSV files, detects devices missing CSV definitions, and adds reload-CSV and restart-scan buttons. Metrics that ebusd does not publish over MQTT stay disabled by default.
- **Slow eBUS telemetry repair issue (`ebusd_slow_polling_seed`):** Automatically detects if high-priority power telemetry (`RunDataElectricPowerConsumption`) updates abnormally slowly (≥ 5 minutes while eBUS is active), alerting users running the Home Assistant eBUSd Add-on ([LukasGrebe/ha-addons](https://github.com/LukasGrebe/ha-addons)) to disable the legacy `seed_mqtt_cfg` option that overloads the bus.
- **Diagnostic actions.** Symbolic `read_parameter` / `write_parameter`; `dump_mqtt_values` and `record_topic_changes` mask serial numbers and barcodes by default (still review the output before sharing it); `send_hex_command` is now behind an explicit opt-in switch.
- **German translation** and full EN/ES/DE parity across all 14 actions.
- **Restructured documentation:** shorter README plus modular English and Spanish guides under `docs/` (installation, configuration, hardware, services, troubleshooting).

### Changed
- **Faster live electric power:** moved to ebusd's highest polling priority (`r1`), with `PowerStatus` as fallback when the primary source goes stale and a 10-minute expiration to `unavailable` when updates stop.
- **Faster thermal telemetry:** flow temperature, return temperature and flow rate moved from the slowest to the second polling priority (`r2`), so thermal power and live COP refresh sooner.
- **Install from the HACS default catalog:** no custom repository URL needed anymore.
- **Limited background polling:** low-priority (`r9`) reads are restricted to registers the official gateway never queries, and unverified registers carry conservative names.
- **ebusd add-on setup docs updated:** Added explicit instructions for the Home Assistant eBUSd Add-on ([LukasGrebe/ha-addons](https://github.com/LukasGrebe/ha-addons)) regarding `seed_mqtt_cfg` and `--mqttjson` after a known configuration caused heavy polling and duplicate MQTT entities.
- Minimum supported Home Assistant version raised from 2024.4.0 to **2024.12.0**.

### Fixed
- **State persistence across Home Assistant restarts:** fixed elevated `HwcTempDesired` becoming permanent when restarting during a forced DHW boost, and fixed Zone 1 staying in `auto` instead of reverting to `off` when restarting during a heating quick veto started from off. Also fixed a startup race condition where `Z1Status` could cancel an active heating veto before `Z1SFMode` arrived. Restoration writes across DHW boost, heating quick veto, and cooling quick veto now preserve their persisted state and memory flags until the eBUS write confirms successfully, retrying automatically on transport failures.
- **Cooling quick veto cancellation consistency during preset changes:** fixed an issue where cancelling an active cooling quick veto during preset selection (`restore=False`) prematurely marked the veto as ended in memory while retaining the on-disk state on transport failures. In-memory state, expiration timers, and persistent storage are now preserved on offline bus conditions and write failures, re-arming expiration timers safely (`max(0.0, remaining)`) to guarantee natural expiration and preventing revived vetos from overriding subsequent user setpoints after a restart. Background restoration tasks also handle transport exceptions cleanly without unhandled task logs.
- **Dead references and CSV field cleanup:** removed obsolete `EnergyYieldPrecision` fallbacks, purged redundant `"value"` fallback in `HwcLegionellaTime`, and aligned `Status01` flow temperature with canonical CSV field `flow_temp`.
- **Heating and cooling setpoints decoupled:** register `2300` was mislabeled as `Z1DayTemp`; it is the cooling manual setpoint (`Z1CoolingManualTemp`), while heating uses `2200`. This fixes cases where changing the heating temperature wrote cooling setpoints and where Boost from cooling armed the heating quick veto.
- **Energy counters on HMU / Split units:** fixed the 65,535 kWh 16-bit overflow (now 32-bit) and restored cumulative energy, environmental yield and per-mode COP/EER on units without Monobloc EEPROM registers.
- **Weekly schedule writing hardened:** validates every day before writing anything, rejects overlaps and slots crossing midnight, serializes writes with a lock, and safely invalidates the cached schedule state if a write fails midway.
- **Climate behavior:** holiday/away mode now takes priority over cooling, `AUTO` picks the season dynamically, and the cooling ECO preset behaves symmetrically to heating.
- **Instantaneous power staleness:** prefers the primary power register while it is fresh (up to 3 minutes old), falls back to `PowerStatus` when stale, and expires power and live COP to `unavailable` after 10 minutes without updates instead of showing obsolete values.
- **Connection watchdog:** control entities go unavailable after 10 minutes without bus telemetry, while historical sensors stay available.
- **CSV compliance:** headers on line 1 for the ebusd 26.1 parser, byte-for-byte parity across controller CSVs, and incompatible queries filtered on HMU units.
- **Home Assistant 2026.8+ compatibility** in the device registry, and automatic migration of legacy Spanish device names.

---

## [1.2.4] - 2026-11-04

> [!IMPORTANT]
> **Action Required:** Please update `ebusd-configuration/vaillant/08.hmux0.csv`, `ebusd-configuration/vaillant/15.bass3.csv`, and `ebusd-configuration/vaillant/15.basv3.csv` in your `ebusd` configuration folder and restart `ebusd`. This release fixes the `StateCompressor` `D2C` data type, activates real-time primary circuit water flow tracking (`RunDataFlowRate` `540200090b`), maps Holiday Mode reading to Zone 1 registers, and enables active startup hydration for heating starts and cooling season parameters.

### Fixed
- **Code Quality, Privacy & Diagnostics Hardening:**
  - Added automatic redaction of sensitive device identifiers (`serial_number`, `serial`, `mac`) in `diagnostics.py` for both configuration entries and raw `bus_state` to safeguard user privacy when sharing diagnostics on GitHub.
  - Added explicit `strict=False` parameter to `zip()` layout unpacking in `coordinator.py` for enhanced payload parsing safety (`B905`).
  - Normalized ambiguous Unicode dash characters in `datetime.py` comments (`RUF003`).
- **`StateCompressor` `D2C` Data Type Fix (`08.hmux0.csv` — [#2](https://github.com/R91g/arotherm-genia-ebusd/issues/2)):**
  - Replaced invalid `DATA2c` type token with the standard eBUSd type `D2C` in `StateCompressor` (`b511,00` in `ebusd-configuration/vaillant/08.hmux0.csv:32`), resolving the `[main error] error readingconfigfiles ... vaillant/08.hmux0.csv: ERR: invalid part type in line 32` error on `ebusd` startup.
  - Added automated schema test `test_ebusd_csv_field_types` in `tests/test_schema_integrity.py` to validate every field data type across all `.csv` files against official eBUSd type specifications.
- **Real-Time Primary Circuit Volumetric Water Flow Sensor (`RunDataFlowRate` `540200090b`):**
  - Updated `RunDataFlowRate` (`ebusd-configuration/vaillant/08.hmux0.csv:53`) from the static nominal/design flow parameter `540200680b` (which permanently reported `900 l/h`) to the live primary circuit vortex flow sensor register `b509 540200090b` (`flow_rate`, `UIN`, `l/h`), reporting `0 l/h` in standby and `850–2,500+ l/h` dynamically during heating, cooling, and DHW operation.
  - Extended the `outdated_hmux0_csv` Home Assistant Repair check to automatically detect pre-v1.2.4 `RunDataFlowRate` payloads (via the legacy `value` JSON key vs `flow_rate`, independent of the nominal flow number) and clear the warning once the v1.2.4+ `08.hmux0.csv` (`flow_rate` or `RunDataNominalFlowRate`) is loaded.
  - Extended the `missing_custom_csv` Home Assistant Repair check to verify after startup hydration that all three core CSV circuits (`08.hmux0.csv`, `15.bass3.csv`/`15.basv3.csv`, and `76.vwzio.csv`) have loaded and reported telemetry, alerting the user if any CSV file failed to load or experienced an initial `scan config` timeout (`ERR: read timeout`) and clearing automatically once all three circuits respond.
  - Retained `540200680b` as a passive (`u`) definition (`RunDataNominalFlowRate`) so `ebusd` continues decoding passive gateway reads without logging unknown telegrams.
- **Holiday / Away Mode Read Registers (`15.bass3.csv` / `15.basv3.csv`) & Sentinel Handling (`datetime.py`):**
  - Added automated Home Assistant Repair check `outdated_controller_csv` to detect older versions of `vaillant/15.bass3.csv` or `vaillant/15.basv3.csv` (reporting legacy `Z1HolidayTemp` instead of Zone 1 mapped Holiday Mode registers), automatically clearing once the v1.2.4+ files are loaded in `ebusd`.
  - Mapped the read (`r`, poll priority 0) definitions of `HolidayTemp` (`020003000500`), `HolidayStartDate` (`020003000300`), `HolidayStartTime` (`020003002100`), `HolidayEndDate` (`020003000400`), and `HolidayEndTime` (`020003002000`) in `15.bass3.csv` and `15.basv3.csv` to the Zone 1 registers actively polled by MiGo Link (`0xf1` every hour and 3 seconds after any app change), while keeping the write (`w`) definitions on the global `02010000f200..f600` registers.
  - Implemented clean UI sentinel filtering in `datetime.py`: `SaunierGeniaHolidayStartDateTime` and `SaunierGeniaHolidayEndDateTime` return `None` (displaying as `Desconocido` / empty in Home Assistant) when the bus holds the inactive reset sentinel (`2015-01-01`), unless the user has set a preselected date buffer in the UI. Similarly, `SaunierGeniaCoolingStartDateTime` and `SaunierGeniaCoolingEndDateTime` return `None` when inactive (`2019-01-01`). Open-ended / indefinite periods (`2099-01-01`) and active dates remain cleanly visible.
  - Surfaced diagnostic start and end dates as structured state attributes on the `holiday_duration_remaining` and `cooling_duration_remaining` sensors, as well as on `switch.holiday_mode` and `switch.cooling_season`.
  - Changed `RunStatsHcStarts` (`540200c00b` in `08.hmux0.csv`) and `CoolingStartDate`/`CoolingEndDate` (`15.bass3.csv`/`15.basv3.csv`) from `u` to `r` (poll priority 0) and added them to `ESSENTIAL_HYDRATION_MESSAGES` (with `76.vwzio` fallback for `stats_hc_starts`) so they hydrate immediately on startup.
  - Removed 4 redundant raw date string sensors (`cooling_start_date`, `cooling_end_date`, `holiday_start_date`, `holiday_end_date`) and the unsupported legacy VRC700 `yield_total` (`020000003e00`) sensor (bringing the integration to 142 strongly typed entities: 92 sensors [88 telemetry/energy + 4 weekly schedules], 25 numbers, 8 binary sensors, 6 switches, 5 selects, 4 datetimes, 1 climate, 1 water heater), adding their unique IDs to `DEPRECATED_UNIQUE_ID_SUFFIXES` for automatic Entity Registry cleanup.
- **HACS & Home Assistant Hassfest CI Validation:**
  - Added `"categories": ["climate.heat_pumps_air_conditioning", "climate.thermostats_heating", "climate.water_heaters"]` to `manifest.json` to resolve the HACS validation warning.
  - Restored root `LICENSE` to standard MIT text for GitHub SPDX license detection while documenting `ebusd-configuration/` GPL-3.0 attribution in `ebusd-configuration/LICENSE.md`.
  - Removed single quotes around the `{mqtt_prefix}` placeholder in `strings.json`, `translations/en.json`, and `translations/es.json` to comply with Hassfest translation placeholder checks.

### Changed
- **Empirical eBUS Polling Optimization (`08.hmux0.csv`):**
  - Audited 1.26M bus telegrams (`telegrams.db`) to optimize active `ebusd` polling (`0x31`) alongside passive master traffic from `MiPro Sense` (`0x10`) and `MiGo Link` (`0xf1`):
    - Kept active polling (`r1..r9`) on registers never queried passively (`RunDataElectricPowerConsumption` `r1`, `RunDataFlowTemp` `r2`, `RunDataReturnTemp` `r2`, `RunDataHighPressure` `r3`, and refrigerant temperatures `r9`) and configured `RunDataFlowRate` (`540200090b`) as `r2` (~3.5 min refresh) for accurate live thermal power and COP calculation.
    - Reverted `HMUStatusCode` (`b503 0003`, passively queried every 2.5 min by `0xf1`), `RunDataCompressorSpeed` (`5402000d0a`, every 9.8 min by `0xf1`), `RunDataBuildingCPumpPower` (`540200c509`, every 9.8 min by `0xf1`), and `RunDataFan1Speed` (`540200470a`, every 60 min by `0xf1`) to passive `u`, reducing multi-master bus collisions while maintaining active `/get` polling for standalone installations via `has_migo_link: false` and startup hydration (`ESSENTIAL_HYDRATION_MESSAGES`).

---

## [1.2.3] - 2026-11-03

> [!IMPORTANT]
> **Action Recommended:** Please update `ebusd-configuration/vaillant/08.hmux0.csv` in your `ebusd` configuration folder and restart `ebusd` to enable active `r2`/`r3` polling (`RunDataCompressorSpeed`, `RunDataFan1Speed`, `RunDataFlowRate`, `RunDataBuildingCPumpPower`, `HMUStatusCode`) and the corrected `StateCompressor` field definitions. Home Assistant will automatically display a **Repairs** notice until the updated `08.hmux0.csv` is loaded.

### Added
- **Automated Home Assistant Repairs for eBUSd & MQTT Diagnostics (`issue_registry`):**
  - `outdated_hmux0_csv`: Passively inspects incoming `ebusd/hmux0/StateCompressor` MQTT JSON keys (`comp_speed` vs `flow_temp`), raising a native Home Assistant Repair warning when an older `08.hmux0.csv` is detected and clearing it automatically in real time once `ebusd` reloads the v1.2.3+ file.
  - `missing_custom_csv`: Automatically raises a Home Assistant Repair warning if `ebusd` has active bus signal (`global/signal = true`) or publishes default `ebusd.eu` messages (`WaterThroughput`, `CurrentConsumedPower`) without loading the custom `08.hmux0.csv` definitions, clearing itself immediately once custom telemetry arrives.
  - `no_ebusd_mqtt_traffic`: Raises a Repair warning after initial hydration if zero MQTT messages have arrived on `<mqtt_prefix>/#` (wrong MQTT topic prefix or `ebusd` disconnected from broker), clearing itself automatically on the first message.
  - `mqttjson_not_enabled`: Raises a Repair warning if multi-field telemetry arrives as semicolon-separated plain text instead of JSON objects (missing `--mqttjson` startup argument in `ebusd`), clearing itself once JSON payloads arrive.

### Fixed
- **9-Byte `StateCompressor` (`b5 11 00`) Decoding, Compressor State & Modulation Fix:**
  - Fixed `binary_sensor.compressor_active` (`Compressor running`) remaining permanently `On` in standby because `StateCompressor` bytes `0..1` (`comp_speed` in earlier CSVs) actually encode `flow_temp` in $1/16\ ^\circ\text{C}$ (`D2C`).
  - Fixed `sensor.compressor_modulation` (`Compressor modulation`) staying stuck at `4.0%` during full-power heating and jumping to `31.0%` during pump overrun because byte `4` encodes a mode/valve bitmask (`0` standby, `4` heating, `24` DHW, `31` overrun, `104` cooling), whereas **true compressor modulation (`0–102%`)** resides in byte `3` and is mirrored in byte `8` (4th byte of `state_bytes`).
  - Implemented backward-compatible `state_bytes` decoding in Python (`_check_compressor_active` reading byte `5`: `0x09` = active, `0x00`/`0x08` = off; `_get_compressor_modulation` reading byte `8` with fallback to `modulation`), ensuring accurate state and modulation even before updating `08.hmux0.csv`.
  - Removed redundant `compressor_speed_rpm` entity (and added automatic Entity Registry cleanup in `DEPRECATED_UNIQUE_ID_SUFFIXES`), standardizing on the true rotational speed sensor `compressor_speed_rps` (`RunDataCompressorSpeed`, `r/s`).
- **Missing MDI Icons Fixed (`icons.json`):**
  - Replaced non-existent `mdi:snowflake-clock` on `number.z1_cooling_temp_time_controlled` with valid `mdi:snowflake-thermometer`, and `mdi:pump-clock` on `*_overrun` states with valid `mdi:pump` (validated all 71 unique icon names against the official `@mdi/svg` catalog).

### Changed
- **Active `r2`/`r3` Telemetry Polling in `08.hmux0.csv`:**
  - Updated `StateCompressor` (`b511,00`) field layout in `08.hmux0.csv` (`flow_temp`, `modulation` at byte 3, `mode_flags` at byte 4, `state_bytes`).
  - Promoted `RunDataCompressorSpeed`, `RunDataFlowRate`, and `HMUStatusCode` from passive `u` to active `r2`, and `RunDataFan1Speed` and `RunDataBuildingCPumpPower` to `r3` (plus added them to `ESSENTIAL_HYDRATION_MESSAGES`), ensuring 1–3 minute refresh intervals instead of waiting 10–60 minutes for cloud gateway (`f1`) sweeps.
- **Cleanup:** Removed unused `ebusd-configuration/mqtt-hassio.cfg.default` reference file.

---

## [1.2.2] - 2026-11-02

### Added
- **Native Vaillant sensoCOMFORT (VRC 720) Dual-Circuit Architecture (`basv3`):**
  - Added twin configuration template `ebusd-configuration/vaillant/15.basv3.csv` alongside `15.bass3.csv`, enabling out-of-the-box recognition by eBUSd for Vaillant sensoCOMFORT systems reporting eBUS device ID `BASV3`.
  - Implemented bidirectional controller circuit aliasing (`bass3` <-> `basv3`) in the coordinator. Home Assistant entities seamlessly subscribe and publish without needing code branching across individual entity platforms.
  - Added passive controller circuit auto-detection from eBUS address `15` scan messages (`ID=BASV3` dynamically selects `basv3`; `ID=BASS3` selects `bass3`).
  - Added dynamic routing for parameter write commands (`/set`) and active telemetry requests (`/get`), targeting the system's active controller circuit while applying instant optimistic UI updates across both circuits.
  - Comprehensive unit test suite coverage (`test_controller_circuit_aliasing_bass3_and_basv3` and `test_code_quality`) ensuring full linting, formatting, and behavioral compliance.
  - Closes Issue #1 (reported by `@john-cooper-lumera`).

## [1.2.1] - 2026-11-01

### Added
- **Declarative Dynamic Icons (`icons.json`):**
  - Fully implemented Home Assistant icon translation schema via `icons.json` replacing hardcoded icons with dynamic, state-reactive Material Design Icons.
  - `water_heater.dhw_water_heater`: Dynamic icon states for idle, eco, performance, and boost override (`mdi:water-boiler-off`, `mdi:water-boiler`, `mdi:water-boiler-alert`).
  - `climate.zone_1_climate`: Responsive HVAC mode icons for heating, cooling, and auto (`mdi:radiator`, `mdi:snowflake`, `mdi:thermostat-auto`, `mdi:thermostat-box`).
  - `select`: Dynamic icons for zone operating modes (`mdi:calendar-clock`, `mdi:white-balance-sunny`, `mdi:weather-night`, `mdi:power-off`).
  - `switch`: Reactive icons for DHW boost (`mdi:lightning-bolt`), cooling authorization (`mdi:snowflake-check`), and holiday mode (`mdi:bag-suitcase`).
  - `binary_sensor`: Real-time state icons for compressor operation (`mdi:heat-pump`), circulating pump (`mdi:pump`), and defrost cycles (`mdi:snowflake-melt`).
  - `sensor.hmu_status_code`: Comprehensive state mapping for over 50 Live Monitor status codes (standby, pre-run, modulation, overrun, deicing, backup heaters, and inverter/fan faults).
  - `services`: Native UI action icons for `set_weekly_timer`, `force_dhw_boost`, `set_holiday_mode`, and `cancel_holiday_mode`.
- **Comprehensive eBUS Protocol Reverse Engineering Technical Reference:**
  - Published exhaustive bilingual technical reference (`docs/technical_reference.md` and `docs/technical_reference_es.md`) with responsive vector SVG architecture flowcharts.
  - Documents 2400-baud physical layer, master/slave addressing, telemetry timing cycles, enthalpy heat metering (`0D5E`), compressor modulation divisor (`/16`), cooling double-lock safety envelopes, weekly timer format (`b5 55`), and firmware latch behavior (`HwcSFMode = load`).
- **Automated Schema Integrity Unit Tests:**
  - Expanded test suite to 39 unit tests with automated MDI icon schema validation and parity checks against `services.yaml` and `strings.json`.

### Changed
- Removed redundant legacy `_attr_icon` definitions across `switch.py` and `datetime.py` in favor of declarative `icons.json`.

---

## [1.2.0] - 2026-11-01

### Added
- **Passive Hardware Detection & Serial Numbers (eBUSd Scan):**
  - Zero-overhead passive listening to `ebusd/scan.*` and `ebusd/Scan.*/#` without active bus polling.
  - Automatic extraction and assembly of 28-character hardware serial numbers (`Scan.<zz>/Id`) for Outdoor Unit, Hydraulic Interface, Climate Controller, and Wireless Thermostat.
  - Dynamic detection of firmware `SW` and hardware `HW` versions (supporting both CSV semicolon-delimited strings and JSON payloads).
  - Real-time Device Registry propagation via `dr.async_update_device` and `DeviceInfo`.
  - Robust fallback defaults (`0407`/`0504`, `0708`/`4304`, `0500`/`0504`, `0129`/`0404`) ensuring metadata is available even before bus scan finishes.
- **Home Assistant Energy Dashboard Native Integration:**
  - Direct integration of verified 32-bit IEEE 754 float (`EXP`) registers in `Wh` with `total_increasing` state class:
    - Heating Electrical & Thermal Energy (`PrEnergyElectricHc`, `PrEnergyThermalHc`).
    - Domestic Hot Water Electrical & Thermal Energy (`PrEnergyElectricHwc`, `PrEnergyThermalHwc`).
    - Cooling Electrical & Thermal Energy (`PrEnergyElectricCool`, `PrEnergyThermalCool`).
    - Monthly mode energy yield tracking (`PrEnergySumHcThisMonth`, `PrEnergySumHwcThisMonth`, `PrEnergySumCoolThisMonth`).
- **Thermodynamic Performance Metrics:**
  - Real Historical Heating SCOP (`PrEnergyThermalHc / PrEnergyElectricHc`).
  - Real Historical DHW COP (`PrEnergyThermalHwc / PrEnergyElectricHwc`).
  - Real Historical Cooling EER (`PrEnergyThermalCool / PrEnergyElectricCool`).
  - Global Historical System Efficiency (SCOP Global: total thermal energy / total electrical energy).
- **Device Registry Modernization:**
  - Full compliance with Home Assistant 2026/2027 Device Registry architecture: migrated deprecated `via_device` parameter to `via_device_id`.
  - Pre-registration of parent Outdoor Unit device during `async_setup_entry` guaranteeing child devices link into topology seamlessly without deprecation warnings.

### Changed
- **Paced Hydration Queue Pruning:**
  - Reduced essential hydration queue strictly to 54 active-read (`r`/`r9`) messages, eliminating `ERR: invalid position` errors on passive eBUS registers.
  - Retained strict 2400-baud half-duplex CSMA/CD delay pacing to prevent bus arbitration storms with wall units (sensoCOMFORT / MiPro Sense).
- **Automated Migration of Legacy Virtual Entities:**
  - Integrated `_async_cleanup_deprecated_entities` to automatically purge deprecated virtual COP unique IDs from earlier versions upon startup.

---

## [1.1.0] - 2026-10-30

### Added
- **DateTime Platform (8th native platform):**
  - `datetime.holiday_start_datetime`: Interactive selector for Away Mode start date and time.
  - `datetime.holiday_end_datetime`: Interactive selector for Away Mode end date and time.
  - `datetime.cooling_start_datetime`: Interactive selector for Manual Cooling season start date and time.
  - `datetime.cooling_end_datetime`: Interactive selector for Manual Cooling season end date and time.
- **Away / Holiday Mode (`Holiday Mode`):**
  - `switch.holiday_mode`: Bidirectional toggle switch for system-wide Away Mode.
  - `climate` Preset Support: Added native `away` preset to Zone 1 climate entity with dynamic fallback to `HolidayTemp` (15.0 °C by default). Changing presets automatically triggers safe eBUS cancellation.
  - `number.holiday_temp`: Touch-safe numeric box control for away temperature setpoint (5.0 °C – 24.0 °C).
  - `sensor.holiday_duration_remaining`: Live countdown sensor returning `Inactivo` when off, `Final abierto` when open-ended (year 99), and positive day counts (`N d`) when active.
  - Actions / Services: `arotherm_genia_ebusd.set_holiday_mode` and `arotherm_genia_ebusd.cancel_holiday_mode`.
- **Dual Cooling Season Control:**
  - Automated Open-Ended Mode: Switching to `Cool` or turning on the cooling switch opens Lock 1 indefinitely (`01;01;26` to `01;01;99`).
  - Calendar Window Mode: Setting start/end dates via the new `datetime` entities programs the exact timeframe on the controller without open-ended override.
  - `sensor.cooling_duration_remaining`: Live countdown sensor returning `Inactivo` when off, `Final abierto` when open-ended, and positive day counts (`N d`) during active scheduled windows.
- **Protocol eBUS Definitions (`15.bass3.csv`):**
  - Full read/write support for `HolidayStartDate`, `HolidayStartTime`, `HolidayEndDate`, `HolidayEndTime`, `HolidayTemp`, and `HolidayCancel`.
- **Release Automation:**
  - Added `.github/workflows/release.yml` for automated HACS distribution packaging (`arotherm_genia_ebusd.zip`).

---

## [1.0.0] - 2026-10-29

### Added
- **Unified Multi-Brand Support:** Native support for both **Vaillant** (`aroTHERM plus ES` / `aroTHERM plus`) and **Saunier Duval** (`GeniaAir Max ES` / `GeniaAir Iso ES` / `GeniaAir Max Legacy`) air-to-water heat pumps.
- **Full Controller Compatibility:** Complete integration with **`sensoCOMFORT` (`VRC 720/2`, `VRC 720/3`)** and **`MiPro Sense` (`SRC 720/2`, `SRC 720/3`)** system controllers over local eBUS via `ebusd`.
- **4 Logical Devices in Home Assistant:**
  - Outdoor Unit (`08.hmux0`)
  - Climate Controller (`15.bass3`)
  - Indoor Hydraulic Module / Interface (`76.vwzio`)
  - Wireless Room Thermostat (`04.netx3` / `f6.netx3` / `broadcast`)
- **134 Native Entities across 7 Platforms:**
  - `climate` (1): Zone 1 thermostat supporting Heating, Cooling, and Auto modes with seasonal setpoint memory.
  - `water_heater` (1): Domestic Hot Water cylinder controller with operation modes (`off`, `eco`/schedule, `performance`/24h, `boost`).
  - `sensor` (90): Telemetry, IEEE 754 (`EXP`) energy counters, operational statistics, and 4 weekly schedule summaries (`b5 55`).
  - `binary_sensor` (8): Compressor state, primary pump, defrost cycle, heating demand, hardware cooling release, broadcast cooling, and eBUS bus signal.
  - `number` (24): Configuration parameters strictly in `NumberMode.BOX` to prevent accidental mobile touch drags.
  - `select` (5): Heating/cooling operating modes, DHW mode, night setback lowering mode, and room temperature modulation feedback.
  - `switch` (5): DHW Boost, Cooling Season Authorization (`Lock 1`), Adaptive Heat Curve, DHW Parallel Loading, and Global System Off.
- **Thermodynamic & Efficiency Engine:**
  - Real-time Primary Delta T ($\Delta T$).
  - Instantaneous Thermal Power ($P = \dot{V} \times \Delta T \times 1.163\text{ W}$) with zero-clamping during defrost and standby.
  - Live Instantaneous COP / EER.
  - Daily Real COP, Monthly Real COP, and Historical Total SCOP.
  - Combined Total Historical Electrical Energy sensor for Home Assistant Energy Dashboard.
- **Zone 1 Climate Double-Lock & Anti-Sentinel Protection:**
  - Automatic filtering of firmware sentinel values (`5.0 °C` when heating is off, `99.0 °C` when cooling is off).
  - Transparent management of cooling **Lock 1** (`CoolingStartDate` = `01;01;26`, `CoolingEndDate` = `01;01;99` vs. `01;01;19`) and **Lock 2** (`Z1OpModeCooling`).
- **Smart Forced DHW Boost (Dynamic Hysteresis Bypass):**
  - Overcomes the factory `5.0 K` hysteresis (`CylinderChargeHyst`) when the cylinder is warm ($\Delta T < 5.0\text{ K}$) by automatically applying $T_{\text{actual}} + \text{Hysteresis} + 1.5\ ^\circ\text{C}$ and restoring the original setpoint upon cycle completion or timeout.
- **2400-Baud Collision Safety & Paced Initial Hydration:**
  - Passive `u` frame listening when an official gateway (`myVAILLANT connect` / `MiGo Link` on `f1`) is present.
  - $5.0\text{ s}$ retained payload absorption + $0.8\text{ s}$ paced initial hydration queue for missing registers.
  - $0.3\text{ s}$–$0.6\text{ s}$ arbitration write pacing.
  - Fallback gentle polling loop when no official cloud gateway is connected.
- **Brand-Neutral Architecture & Live Reconfiguration:**
  - Every `unique_id` is hardware-derived (`{entry_id}_{circuit}_{message}_{field}`) without brand strings.
  - Reconfiguration flow (`Reconfigure`) updates manufacturer, outdoor/indoor models, or accessories without losing history or entity IDs.
- **Custom Services (Actions):**
  - `arotherm_genia_ebusd.set_weekly_timer`: Schedule weekly time slots (`heating`, `dhw`, `cooling`, `circulation`) with multi-day bus pacing.
  - `arotherm_genia_ebusd.force_dhw_boost`: Trigger immediate DHW boost with optional custom temperature override.
- **Local Brand Assets:**
  - Bundled `brand/icon.png`, `brand/icon@2x.png`, `brand/logo.png`, and `brand/logo@2x.png` with anti-aliased transparency for Home Assistant 2026.3+ native brand support.
- **Reverse-Engineered eBUSd CSV Files:**
  - Bundled custom CSV definitions in `ebusd-configuration/` for `08.hmux0`, `15.bass3`, `76.vwzio`, `04.netx3`, `f6.netx3`, and `broadcast.csv`.

