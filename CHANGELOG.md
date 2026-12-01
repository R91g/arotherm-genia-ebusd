# Changelog

All notable changes to **aroTHERM & GeniaAir (eBUS)** (`arotherm_genia_ebusd`) will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [1.4.1-beta.4] - 2026-12-01

> [!IMPORTANT]
> **Recommended CSV update for this beta:** Updating via HACS does **not** overwrite your local `ebusd` CSV files. To pull the `v1.4.1-beta.4` CSVs (including `Slot4`–`Slot12` for Heating/Cooling/Silent weekly schedules on all 8 controller CSVs and `HMUStatusCode` `272 = building_circuit_head_limit_active` on `08.hmux0.csv` / `08.hmu*.csv`), run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.4.1-beta.4 --reload
> ```

### Added
- **Up to 12 Daily Weekly Schedule Slots for Heating, Cooling, and Silent Mode (`citoki/ebusd-time-program#18`):**
  - Empirically verified exact `b5 55` hardware slot limits via live `b5 55 a3` timer configuration and `b5 55 a5` slot reads: **12 slots/day** (`0x00`..`0x0b`) for `Z1Timer`, `CoolingTimer`, and `SilentTimer`, and **3 slots/day** (`0x00`..`0x02`) for `HwcTimer` and `CirculationTimer`.
  - Added on-demand `r;u` and `w` definitions for `_Slot4`..`_Slot12` on `Z1Timer`, `CoolingTimer`, and `SilentTimer` (plus passive `Z1Timer_*_Slot4..12_Passive` eavesdropping rows) across all 8 controller CSVs (`15.{bass2,bass3,basv2,basv3,ctls2,ctls3,ctlv2,ctlv3}.csv`), with zero extra bus polling for setups using ≤ 3 slots.
  - Updated `read_time_program`, `write_time_program`, `set_weekly_timer`, coordinator timer hydration, schedule calendars, and weekly schedule summary sensors (`Slot 4`..`Slot N` attributes when active) to enforce per-program hardware limits (12 vs 3), fixing controllers with > 3 heating slots/day getting stuck in `incomplete` state.
  - Added an additive `"max_slots"` field (`12` or `3`) to the `read_time_program` service response so frontend cards can discover per-program limits dynamically.
- **Outdoor Unit Status Code `S.272` (`building_circuit_head_limit_active`, ref #19):**
  - Added `272=building_circuit_head_limit_active` (*Building circuit: Remaining feed head limit active*) to `08.hmux0.csv`, `08.hmu.csv`, `08.hmu.HW5103.csv`, `HMU_STATUS_CODES` (non-fault), `icons.json` (`mdi:gauge-full`), and all 6 locales (`en`, `de`, `es`, `fr`, `it`, `pt`).

### Fixed
- **Multi-Signal Defrost Detection When `S.272` Displaces `S.516` into Slot 2 (ref #19):**
  - On `HMUX0` units where `S.272` is active concurrently during a defrost cycle, `b5 03 0003` sorts status codes numerically so `272` (`10 01`) occupies Slot 1 and `516` (`04 02`, `deicing_active`) shifts to Slot 2 in the trailing `data` bytes.
  - Hardened `coordinator.is_defrost_active` (shared by `binary_sensor.defrost_active` and `climate` `hvac_action: defrosting`) to detect defrost from any of: `HMUStatusCode` slot 1 (`516` / `deicing_active`), `HMUStatusCode` slots 2–5 (`0402` LE UIN16 in `data`), `PowerStatus` (`defrost` / `4`), or `StateCompressor.mode_flags == 110`.

---

## [1.4.1-beta.3] - 2026-11-30

> [!IMPORTANT]
> **Recommended CSV update for this beta:** Updating via HACS does **not** overwrite your local `ebusd` CSV files. To pull the `v1.4.1-beta.3` CSVs (including `SolarPump` / `SolarCircuit` / `FM5Config`, `GatewayLpcSignal` clash fix on `CTLV2`, and Vaillant Data Act `a80e`/`ac0e` alignment), run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.4.1-beta.3 --reload
> ```

### Added
- **Solar Thermal Support (`15.*.csv` + Native Entities with Passive Auto-Enable, ref #18):**
  - Added on-demand `r;u` (zero auto-polling) solar thermal registers across all 8 controller CSVs (`15.{bass2,bass3,basv2,basv3,ctls2,ctls3,ctlv2,ctlv3}.csv`): `FM5Config`, `SolarFlowRate`, `SolarCircuit` (`SolarPump`, `SolarPumpKick`, `SolarCollectorTemp`, `SolarCollectorTempMin`, `SolarCollectorTempMax`, `SolarYieldTemp`, `SolarPumpHours`), and `SolarCylinder1` (`SolarCylinder1TempMax`, `SolarCylinder1SwitchOnDifferential`, `SolarCylinder1SwitchOffDifferential`).
  - Added native disabled-by-default solar entities (`solar_pump` binary sensor + `solar_collector_temp`, `solar_yield_temp`, `solar_storage_temp_bottom`, `solar_storage_temp_top`, and `solar_pump_hours` sensors, translated across all 6 locales) with one-shot passive auto-enable when valid solar telemetry arrives and stale-only on-demand polling while enabled.
- **Additional Vaillant Indoor Models & Community Fixture (ref #15):**
  - Added `VWZ MEH 97/6` and `uniTOWER VIH QW 190/6` to the Vaillant indoor model selector and hardware spec profiles.
  - Added community regression fixture for `aroTHERM plus VWL 55/6 + VWZ MEH 97/6 + VR 70 + CTLV2`.

### Fixed
- **eBUSd CSV Updater Add-on Host Auto-Detection & HA `shell_command` Pipe Quirk (ref #17):**
  - `scripts/install_ebusd_csvs.sh` now auto-probes Supervisor (when available), `/addon_configs/*_ebusd`, and known HA add-on hostnames (`b4d7ad18-ebusd`, `2ad9b828-ebusd`, `local-ebusd`, `ebusd`, `127.0.0.1`) instead of hardcoding `b4d7ad18-ebusd` for `/share/*` paths.
  - Added `2ad9b828-ebusd` to `EBUSD_ADDON_HOST_CANDIDATES` in `ebusd_tcp.py`.
  - Updated `docs/installation.md` and `docs/installation_es.md` Option C `shell_command` to wrap the pipe in `sh -c '...'` with positional `{{ tag }}` forwarding so templated HA `shell_command` calls (`create_subprocess_exec`) work seamlessly for both stable releases and beta pre-releases.
- **Controller `b5 31` `AppSessionStatus` / `GatewayLpcSignal` Decode Clash & `(BASS3)` Labels (ref #15):**
  - Removed the clashing `AppSessionStatus` (`b531,0301`) row from all 8 `15.*.csv` files so `f1 → 15 b531 0301 / 00` decodes cleanly via passive `GatewayLpcSignal` (`b531,03`), while preserving the existing `binary_bass3_appsessionstatus_status` `unique_id` to prevent duplicate/orphaned entities.
  - Removed hardcoded `(BASS3)` suffixes from the 6 controller energy entity labels across `strings.json` and all 6 locales.
- **Vaillant Data Act Alignment for `08.hmu*.csv` `/a80e` & `/ac0e` (`ebusd-configuration#690`):**
  - Aligned `RunDataSuperheatTarget` (`a80e`) and `RunDataSubcoolingTarget` (`ac0e`) with the official Vaillant EU Data Act export (1,674 exact Float32 matches).

---

## [1.4.1-beta.2] - 2026-11-29

> [!IMPORTANT]
> **Recommended CSV update for this beta:** Updating via HACS does **not** overwrite your local `ebusd` CSV files. To pull the `v1.4.1-beta.2` CSVs (including `f6.netx2.csv`, `SetMode` `D1C` fix, `CompressorSilentOperationLevel` 2-byte `UIN`, 32-bit `SLG,10` `CurrentYieldPower`/`CurrentConsumedPower`, `Status07`, `StatusHistory`, and `b5 31` LPC registers), run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.4.1-beta.2 --reload
> ```

### Fixed
- **Endless Home Assistant Reload Loop on `HMU00 HW=5103` (#16):**
  - Stopped speculatively disabling the 3 outdoor `b5 16` electrical sensors in the Entity Registry when `hmu` is first detected (previously disabling them and re-enabling them seconds later on `PrEnergyElectricHc` caused Home Assistant Core to schedule a full config-entry reload every ~30 s, wiping in-memory sensor state). They now stay enabled on `HMU00 HW=5103` with zero Entity Registry writes on startup, and are only disabled on legacy Split HMUs if `hmu/PrEnergyElectricHc` returns a deterministic bus refusal.
- **Compressor Modulation Decoding on `HMU00 HW=5103` (`sensor_descriptions.py`):**
  - Updated `_get_compressor_modulation()` to prefer byte 3 (`modulation` = `modulationValue1`, matching `b5 1a ff3225`) on modern CSVs exposing `mode_flags`, reserving byte 8 (`state_bytes[3] / 2.0` = `Status07` relative load) as fallback for legacy CSVs (credits: `@MarcelT87`, `@buliwyf42`, `@chrizzzp`, `ebusd-configuration#660`).
- **eBUSd CSV Wire Fixes (`ebusd-configuration#660` / `#719`):**
  - Upgraded `CompressorSilentOperationLevel` (`b5 1a 05/06 ff 34 28`) from 1-byte `UCH` to 2-byte `UIN` in `08.hmux0.csv` and `08.hmu*.csv` (credit: `@TheNavy`).
  - Upgraded `CurrentYieldPower` (`05ff3223`) and `CurrentConsumedPower` (`05ff3224`) in `08.hmu*.csv` from `SCH,10` to 32-bit `SLG,10` to fix >12.7 kW negative wraparound (credits: `@buliwyf42`, `@MarcelT87`).
  - Fixed `SetMode` (`b5 10 00`) `hwcflowtempdesired` from `UCH` to `D1C` (0.5 °C steps) across `08.hmu*.csv`, `08.hmux0.csv`, `76.vwzio.csv`, and `76.vwzio.HW0504.csv` (credits: `@MarcelT87`, `@buliwyf42`).
  - Fixed swapped `RunDataSuperheatTarget` (`ac0e`) and `RunDataSubcoolingTarget` (`a80e`) in `08.hmu*.csv`, and marked unsupported `Status16` (`b5 04 16`) as passive-only.

### Added
- **Passive `f6.netx2.csv` & `NETX2` Gateway Model Support (`VR 921` / `sensoNET`):**
  - Shipped passive `vaillant/f6.netx2.csv` (registered as optional in `scripts/install_ebusd_csvs.sh`) so `ebusd` loads `f6` cleanly and `sensor.ebusd_missing_csv_devices` reports `OK` on `VR 921` setups without enabling an unused wireless RF thermostat device.
  - Stored detected eBUS scan ID in device metadata and updated Device Info to label `NETX2` devices as `Communication Gateway NETX2 (VR 921)`.
- **Additional Passive / On-Demand Telemetry Registers (`ebusd-configuration#660`):**
  - `08.hmu*.csv`: `HwcOperatingMode` (`b5 1a 05/06 ff 34 44`, `UIN`), `EEVSteps` (`340d`), `RunDataBuildingCircuitFlow` (`ba09`), `Status07` (`b5 11 07`), `Currentstatus` (`b5 03 0003`), `StatusHistory` (`b5 03 0103`), `LpcPowerLimit` (`b5 31 01`), and `LpcNominalPowerRange` (`b5 31 02`).
  - `08.hmux0.csv`: `HwcOperatingMode` write (`06ff3444`), live-verified `StatusHistory` (`b5 03 0103`), `LpcPowerLimit` (`b5 31 01`), and `LpcNominalPowerRange` (`b5 31 02`).
  - All 8 `15.*.csv` controller files: passive `GatewayLpcSignal` (`b5 31 03`).
- **UI Polish (`icons.json`):**
  - Differentiated the `water_heater` scheduled (`eco`) mode icon (`mdi:calendar-clock`) from continuous 24h (`performance`, `mdi:water-boiler`).

---

## [1.4.1-beta.1] - 2026-11-29

> [!IMPORTANT]
> **Recommended CSV update for this beta:** Updating via HACS does **not** overwrite your local `ebusd` CSV files. To pull the `v1.4.1-beta.1` CSVs (including `76.vwzio.HW0504.csv`, `15.ctls2/ctls3/bass2/basv2.csv`, `08.hmu*.csv` `b5 16` Wh & refrigerant fixes, and 32-bit `ULG` `RunStats*` counters), run:
> ```sh
> curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh -s -- -v v1.4.1-beta.1 --reload
> ```

### Added
- **Full `VRC 720` / `SRC 720` Controller Family Support (`15.ctls2.csv`, `15.ctls3.csv`, `15.bass2.csv`, `15.basv2.csv`):**
  - Added bundled CSVs, automatic `scan.15` detection, manufacturer pre-detection in setup flow (`CTLS2`/`CTLS3`/`BASS2` → Saunier Duval; `BASV2` → Vaillant), Device Registry model names, 10-minute `b5 55` schedule step enforcement on all `/2` variants (`CTLV2`, `CTLS2`, `BASS2`, `BASV2`), and full Repair coverage across all 8 controller variants.
- **French, Italian, and European Portuguese Translations (`translations/fr.json`, `it.json`, `pt.json`):**
  - Full UI, entity, config flow, service, and Repair localization across 6 European languages (`en`, `es`, `de`, `fr`, `it`, `pt`), validated for 100% recursive key and `{placeholder}` parity against `strings.json`.
- **Native `b5 16` Wh Energy Counters for `HMU00 HW=5103` (`08.hmu.csv`, `08.hmu.HW5103.csv`, `coordinator.py`, `sensor_descriptions.py`):**
  - Added all 13 `b5 16` Wh counter definitions to `08.hmu*.csv` (verified against live `HMU00 HW=5103` bus captures).
  - Probes `PrEnergyElectricHc` first on startup with a temporary kWh-fallback guard to prevent Energy Dashboard kWh→Wh restart spikes; when confirmed, automatically re-enables per-mode outdoor electrical sensors, hydrates and polls all 9 `b5 16` counters (even without a `myVAILLANT` gateway), and upgrades energy totals and COP/EER to Wh precision while keeping automatic kWh fallback for legacy `HMU` units without `b5 16`.
- **Hardware-Scoped Hydraulic Module Profiles (`76.vwzio.HW0504.csv` & `76.vwzio.csv`):**
  - Shipped `vaillant/76.vwzio.HW0504.csv` (aligned with upstream `ebusd-configuration#707`) alongside `vaillant/76.vwzio.csv` (aligned with `HW=5103` `b5 1a` + `b5 09 a00a` backup heater and 3-way valve registers from `ebusd-configuration#745`, verified against live `VWZIO HW=5103` captures).
  - Marked all new CSVs as optional in `scripts/install_ebusd_csvs.sh` so older pinned tags (`-v v1.4.0` / `-v v1.3.2`) skip them cleanly.
- **CSV Auto-Updater Blueprint Polish (`blueprints/automation/ebusd_csv_auto_update.yaml`):**
  - Added optional `check_on_ha_start` toggle (disabled by default) to catch fast restarts right after HACS updates, formatted notification output in monospace ` ```text `, and added a quiet-tip when no CSV changes are detected.

### Fixed
- **Intermittent False `outdated_hmu_csv` Repair Warning (fixes #13):**
  - Removed `CurrentConsumedPower` and `CurrentYieldPower` from `UPSTREAM_DEFAULT_CSV_MESSAGES` (they are defined in our own `08.hmu*.csv` and were briefly triggering `outdated_hmu_csv` until the next `Status01` cleared it), and added a schema test guarding against future overlap.
- **`HMU00 HW=5103` Refrigerant Circuit Registers (`08.hmu.csv`, `08.hmu.HW5103.csv`):**
  - Corrected `RunDataCondensationTemp` (`a60e`), `RunDataEvaporationTemp` (`a70e`), `RunDataSuperheat` (`a90e`), `SubcoolingTemp` (`aa0e`), and `RunDataCondensateTemp` (`b608`, `TRefriBuildHexEev`) to verified `HW=5103` `b5 09` `EXP` addresses, added `HW=5103` passive diagnostics, and updated HMU Repair checks (`PrEnergyElectricHc`, `SubcoolingTemp`).
- **32-Bit `ULG` Runtime Counters (`08.hmux0.csv`, `08.hmu*.csv`, `76.vwzio.HW0504.csv`):**
  - Upgraded `RunStats*` operating hours and start counters from 16-bit `UIN` to 32-bit `ULG` (verified as 4-byte payloads on both `HW=0504` and `HW=5103`) to prevent 65,535-hour wraparound overflow, and refreshed Repair descriptions across all locales.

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

