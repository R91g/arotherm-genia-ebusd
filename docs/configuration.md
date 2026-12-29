# Configuration & Runtime Options

**🇬🇧 English** | [🇪🇸 Versión en Español](configuration_es.md)

---

## Reconfiguring Hardware, Brand, or eBUSd TCP

To change the heat pump model, switch brand labels, select the climate controller family (`sensoCOMFORT VRC 720 / MiPro Sense` vs `multiMATIC VRC 700 / MiPro / MiPro R`), configure the number of heating circuits (`1`–`3`), select the optional mixer module (`VR 70 / FM3 / RED-3` or `VR 71 / FM5 / RED-5`), toggle the optional eBUS DHW cylinder (`uniSTOR exclusive / BIG00`), wireless thermostat, or cloud gateway, or update the optional eBUSd TCP endpoint after setup:

- Go to **Settings → Devices & Services → aroTHERM & GeniaAir (eBUS)**, open the **three-dot menu (`⋮`)** on the config entry and select **Reconfigure**.
- The wizard walks through manufacturer, hardware models & controller family (pre-detecting `VRC 700` via `scan.15` / `15.700.csv`, active heating circuits via `Hc2CircuitType`/`Hc3CircuitType`, and mixer modules via `scan.52`/`scan.26` when eBUSd TCP is reachable), and the optional eBUSd TCP step (auto-detecting local/add-on `ebusd` when unconfigured, while keeping custom hosts intact). You can also edit eBUSd TCP settings at any time under **Configure** below.
- Device titles and hardware specs update while preserving all entity IDs and historical statistics (reversibly disabling inactive-family entities when switching `VRC 720 ↔ VRC 700` without touching user-disabled entities, and automatically cleaning up unconfigured Zone 2/3 or mixer entities/devices if you downscale). Entity `unique_id`s are brand-neutral (`{entry_id}_{circuit}_{message}_{field}`), so changing the manufacturer or models never orphans entities or breaks energy history.

## Runtime Options (`Configure`)

Click **Configure** on the integration card to adjust runtime behavior without restarting Home Assistant:

| Option | Default | Range | Description |
| :--- | :---: | :---: | :--- |
| **Enable Smart Forced DHW Boost** (`force_dhw_boost`) | `True` | On / Off | Dynamically raises `HwcTempDesired` to `T_current + Hysteresis + 1.5 °C` when `ΔT < Hysteresis` during a one-time DHW boost, restoring the original setpoint afterward. |
| **Automatically open Cooling Lock 1** (`auto_cooling_lock_bypass`) | `True` | On / Off | *(`VRC 720` / `MiPro Sense` only; hidden on `VRC 700`)* Sets `CoolingStartDate = 01;01;26` and `CoolingEndDate = 01;01;99` when Zone 1 switches to `Cool`, and locks back to `01;01;19` in `Heat` / `Off`. |
| **Fallback `/get` polling interval** (`fallback_poll_interval`) | `300 s` | `60` - `3600 s` | Interval for gentle active polling of core registers when no cloud gateway (`f1`) is present, or for supplementary outdoor/hydraulic polling when `poll_outdoor_stats_with_gateway` is enabled. |
| **Poll outdoor statistics & refrigerant telemetry with cloud gateway** (`poll_outdoor_stats_with_gateway`) | `False` | On / Off | Opt-in supplementary poll for installations where the cloud gateway (e.g. `VR 940f` / `sensoNET`) does not refresh outdoor `b5 09`/`b5 16` registers (fan speed, refrigerant temps, Wh counters for historic COP, starts/hours, EEV). Polls only missing `r;u` outdoor/hydraulic registers without duplicating eBUSd `r1`/`r2`/`r9` polls or controller schedules. |
| **Enable eBUSd TCP Diagnostics** (`enable_ebusd_tcp`) | `False` | On / Off | Enables direct asynchronous TCP queries to `ebusd` (`ebusctl`, port `8888`) for physical bus metrics, scan status, CSV verification (`find`), missing-CSV alerts and daemon control buttons. |
| **eBUSd TCP Host** (`ebusd_tcp_host`) | `127.0.0.1` | Hostname / IP | Host running `ebusd` (e.g. `127.0.0.1`, `b4d7ad18-ebusd`, `2ad9b828-ebusd`, or `ebusd`). |
| **eBUSd TCP Port** (`ebusd_tcp_port`) | `8888` | `1` - `65535` | TCP port where `ebusd` accepts commands. |
| **Enable Raw Hex Command** (`enable_send_hex`) | `False` | On / Off | Security opt-in that unblocks the `send_hex_command` diagnostic action. Off by default; see the [actions reference](services.md#10-arotherm_genia_ebusdsend_hex_command). |
| **Enable Weekly Schedule Calendars** (`enable_schedule_calendars`) | `True` | On / Off | Exposes read-only Home Assistant `calendar` entities projecting your controller's weekly schedules (Zone 1 Heating, DHW and Cooling enabled by default; Circulation and Silent Mode hidden by default). |

## Everyday Use

> **Note on entity IDs:** Home Assistant prefixes entity IDs with the configured controller or device name and translates them to your UI language (for example `climate.mipro_sense_src_720_zone_1_climate`). Below, entities are referenced by their English UI names and translation key suffixes.

- **Zone 1–3 Climate** (`*_zone_1_climate`, plus `*_zone_2_climate` / `*_zone_3_climate` when `heating_circuits` is `2` or `3`): modes **Off / Heat / Cool** and presets **Scheduled (Comfort)**, **Continuous Manual**, **Eco (Night setback)**, **Quick Veto Override**, **Intensive Ventilation** (Zone 1), and **Away**. Changing the target temperature writes to the setpoint of the active mode; with cooling in scheduled mode it starts a persistent timed cooling quick veto (see [`quick_veto`](services.md#6-arotherm_genia_ebusdquick_veto)). The `active_preset_remaining` attribute shows a formatted countdown whenever **Quick Veto**, **Intensive Ventilation**, or timed **Away** mode is active.
- **Domestic Hot Water** (`water_heater`): modes **Off**, **Time-controlled (schedule)**, **Continuous (24h)** and **Boost**. A boost can also be started from **One-Time DHW Charge (Boost)** or the [`force_dhw_boost`](services.md#2-arotherm_genia_ebusdforce_dhw_boost) action.
- **Holiday / Away Mode:** the **Away Mode** switch with its **Holiday Start Date & Time** / **Holiday End Date & Time** `datetime` controls, or the [`set_holiday_mode`](services.md#4-arotherm_genia_ebusdset_holiday_mode) action.
- **Intensive Ventilation (`VentilationBoost`):** toggle **Intensive Ventilation Boost (30 min)** (`ventilation_boost_switch`, e.g. `switch.*_intensive_ventilation_boost_30_min`), select the **Intensive Ventilation** (`ventilation`) preset on **Zone 1 Climate**, or call [`start_ventilation_boost`](services.md#13-arotherm_genia_ebusdstart_ventilation_boost) / [`cancel_ventilation_boost`](services.md#14-arotherm_genia_ebusdcancel_ventilation_boost). It suspends space heating for **30 minutes** (keeping frost protection, DHW heating, and circulation active) and automatically restores the controller's prior operating mode when the 30 minutes elapse or when cancelled early.
- **Weekly schedules:** the **5 weekly schedule summary sensors** and read-only **schedule calendar entities** (`heating`, `dhw`, `cooling`, `circulation` and `silent`) show the active programs; changes can be written from automations via [`set_weekly_timer`](services.md#1-arotherm_genia_ebusdset_weekly_timer) / [`write_time_program`](services.md#16-arotherm_genia_ebusdwrite_time_program), or edited visually on a dashboard using the **[eBUSd Time Program Card](https://github.com/citoki/ebusd-time-program)** with `source: arotherm_genia_ebusd` (see [Visual Weekly Schedule Editor Card](services.md#visual-weekly-schedule-editor-card)).
- **Silent mode:** **Compressor Silent Operation Level** (`*_compressor_silent_operation_level`, `30–60 %`) sets the compressor noise reduction limit, and the `silent` schedule in `set_weekly_timer` controls when it applies.
- **Unified Remaining-Duration Sensors:** `quick_veto_remaining_time` (`min`), `ventilation_remaining_time` (`min`), `holiday_duration_remaining` (`d`), and `cooling_duration_remaining` (`d`) are all standard numeric `DURATION` sensors (`0` when inactive, `Unknown` with `is_open_ended: true` in attributes when an end date is open-ended), with detailed `remaining_hours`, `remaining_minutes`, `remaining_formatted`, and start/end date & time attributes where supported.
- **System Health Alert (`system_health_alert`):** aggregated diagnostic `problem` binary sensor combining board errors (`Currenterror` across outdoor, controller, hydraulic and optional `VR 70` / `VR 71` boards), fault-level `HMUStatusCode` states (`S.252+`), water pressure out-of-range (`< 0.8` or `> 2.8 bar`), and sustained eBUS loss (`90 s` debounce to ignore transient Wi-Fi adapter blips). Works directly with the official [System Health & Fault Alerts Blueprint](../blueprints/automation/system_health_alerts.yaml).
- **eBUS Bus Health (`ebus_bus_health` & `ebus_bus_problem`):** zero-traffic diagnostic enum (`ok`, `tx_degraded`, `rx_stalled`, `no_signal`, `daemon_offline`) and `problem` binary sensor detecting both frozen RX and stuck/failing TX (e.g., Wi-Fi adapter arbitration/SYN errors) plus TCP `max_symbol_latency_ms` and `max_arbitration_us`. Works directly with the official [eBUS Bus Watchdog & Auto-Recovery Blueprint](../blueprints/automation/ebus_watchdog_recovery.yaml).
- **Grid Control — SG Ready / EVU & §14a EnWG LPC:** `sg_ready_status` on the Hydraulic Interface reports live passive SG Ready / EVU contact states (`normal`, `pv_boost`, `evu_lock`, `evu_lock_pv_boost`). For German §14a EnWG / EEBUS installations, two optional disabled-by-default diagnostic sensors on the Hydraulic Interface — **`LPC Power Limit (§14a EnWG)`** (`lpc_power_limit`, passive `uw`, filtering the `655350 W` inactive sentinel) and **`LPC Nominal Max Power (§14a EnWG)`** (`lpc_nominal_max_power`, polled every 6 h only when enabled) — can be enabled from the device page with zero bus overhead when unused.

## Quick Veto Tuning Entities

Two numeric configuration entities on the Climate Controller adjust how [`quick_veto`](services.md#6-arotherm_genia_ebusdquick_veto) calculates its temporary setpoint when no explicit temperature is passed:

- **Zone 1 Quick Veto Boost Temperature Delta** (`*_z1_quick_veto_boost_delta`): degrees added above the current heating target when starting a heating veto without an explicit temperature (default `+3.0 °C`).
- **Zone 1 Cooling Quick Veto Boost Temperature Delta** (`*_z1_cooling_quick_veto_boost_delta`): degrees subtracted from the current cooling target when starting a cooling veto without an explicit temperature (default `-2.0 °C`).

The default veto duration is read from the controller's own **Zone 1 Quick Veto Duration** register (`*_z1_quick_veto_duration`, factory default `3.0 h`, range `0.5–12.0 h`).

## Anti-Legionella Schedule Entities

The weekly thermal disinfection cycle is exposed on the Climate Controller device:

- **Anti-Legionella Protection Day** (`select.*_hwc_legionella_day`): `off` or Monday through Sunday.
- **Anti-Legionella Protection Time** (`time.*_hwc_legionella_time`): execution time (`HH:MM`).

The same schedule can be set from automations with the [`set_legionella_protection`](services.md#3-arotherm_genia_ebusdset_legionella_protection) action.

## Zone 1 Climate Behavior & Watchdogs

Four operational rules in the climate entity and coordinator are worth knowing before building automations around them:

- **Sentinel filtering:** the controller reports `5.0 °C` as the desired room temperature when heating is off (frost protection) and `99.0 °C` when cooling is off. The integration filters both values and persists your real heating and cooling targets independently across Home Assistant restarts (`RestoreEntity`), so the UI never jumps to those extremes.
- **Cooling double-lock:** the controller guards active cooling behind Gate 1 (calendar dates `CoolingStartDate`–`CoolingEndDate` plus `CoolingOutsideTempThreshold`) and Gate 2 (`Z1OpModeCooling`). Selecting `Cool` opens both (when `auto_cooling_lock_bypass` is enabled, Gate 1 opens indefinitely unless you set custom dates with **Manual Cooling Start Date** / **Manual Cooling End Date**); switching back to `Heat` or `Off` closes Gate 1 (`01;01;19`) and restores the heating setpoint.
- **Away / Holiday mode priority over cooling:** `HolidayTemp` (`5.0–24.0 °C` on `VRC 720`, `5.0–30.0 °C` on `VRC 700`, default `15.0 °C`) is strictly a heating frost-protection setback. While Away / Holiday mode is active (`holidayaway`), cooling and cooling quick veto activation are blocked (and any active cooling quick veto is cleared) so an unoccupied home is never cooled unnecessarily.
- **Communication watchdog:** if eBUS telemetry stops arriving for `10 minutes` (`600 s`, or `2 × fallback_poll_interval`), control entities safely transition to `unavailable` while historical counters remain preserved.

All `number` entities use box inputs (`NumberMode.BOX`) with steppers instead of sliders to prevent accidental edits while scrolling on mobile devices.

## Home Assistant Energy Dashboard

The integration exposes sub-kWh (`Wh`, IEEE 754) cumulative `TOTAL_INCREASING` energy sensors combining the outdoor unit (`08.hmux0`) and the hydraulic module (`76.vwzio`), structured for the Energy Dashboard's **Individual Devices** hierarchy (parent/child nesting so `Parent == Heating + DHW + Cooling` with no double-counting):

1. Open **Settings → Dashboards → Energy → Individual devices** and click **Add device**.
2. **Add the parent (total heat pump) sensor:**
   - Select **Total System Electrical Energy** (`*_calculated_system_total_energy`, in `Wh`, on the Outdoor Unit device).
   - Give it a friendly name (e.g. `Heat Pump (Total)`).
3. **Add the 3 nested child sensors** (setting **Included in** → `Total System Electrical Energy` on each):
   - **Heating:** `Total Heating Electrical Energy` (`*_calculated_heating_total_energy`).
   - **Domestic Hot Water:** `Total DHW Electrical Energy` (`*_calculated_dhw_total_energy`).
   - **Cooling:** `Total Cooling Electrical Energy` (`*_energy_electric_cool`).

Home Assistant computes hourly, daily, monthly and yearly deltas from these Wh-resolution hardware counters and shows an expandable **Heating vs. DHW vs. Cooling** breakdown without counting any watt-hour twice. Component-level `08.hmux0` vs `76.vwzio` counters remain available as diagnostic sensors if you want to inspect compressor and hydraulic module consumption separately.

> **Note on `HMU` / `HMU00` (`HW5103`) units:** `HMU00 (HW5103)` boards with `b5 16` support automatically re-enable the 3 native Wh per-mode outdoor electrical sensors and compute totals and COP/EER at Wh precision. On older `HMU` firmware without `b5 16` EEPROM slots, the integration seamlessly falls back to controller `PrEnergySum*` (`kWh`) and outdoor `Yield*` / `TotalEnergyUsage` (`ULG`) counters and disables those 3 Monobloc-exclusive outdoor sensors in the entity registry.

### Instantaneous Power & Computed Thermodynamic Values

Instantaneous electrical power prioritizes `RunDataElectricPowerConsumption` (`r1;u`) while fresh (`<= 180 s`), dynamically falling back to `PowerStatus` if stale, and expiring both live power and Live COP to `unavailable` after `600 s` (`10 min`) without updates:

```text
Primary ΔT (°C)              = T_flow (RunDataFlowTemp) - T_return (RunDataReturnTemp)
Instantaneous Thermal Power  = Flow_Rate (L/h) × |ΔT| (°C) × 1.163   [Watts]
Live Instantaneous COP / EER = Thermal_Power (W) / Electric_Power (W)
Mode & Global COP / EER      = (HMUX0_Thermal_Wh + VWZIO_Thermal_Wh) / (HMUX0_Elec_Wh + VWZIO_Elec_Wh)
Total System Energy (Wh)     = Heating_Total_Wh + DHW_Total_Wh + Cooling_Total_Wh
```

Values are clamped to zero during defrost cycles and compressor standby so residual circulation pump flow does not produce phantom COP spikes.

