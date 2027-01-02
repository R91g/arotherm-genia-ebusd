# Entity Catalog, Polling Architecture & Disabled Entities

[Leer en Español](entities_es.md)

This page lists every entity exposed by **aroTHERM & GeniaAir (eBUS)** grouped by Home Assistant device, explains how each telemetry tier is polled on the 2,400 baud eBUS bus, and documents why certain optional entities start disabled by default.

---

## 1. How Polling & Telemetry Updates Work

The eBUS bus runs at **2,400 baud half-duplex**, so the integration follows a **push-first, collision-safe** strategy that adapts automatically to whether you have a Vaillant/Saunier cloud gateway (`MiGo Link` / `sensoNET`) on the bus:

| Mechanism | Cadence | Bus Traffic | Applies To |
| :--- | :--- | :--- | :--- |
| **1. Passive push (`u` / `uw` / `broadcast`)** | Event-driven (every 5–30 s on bus) | **Zero extra traffic** | `SetMode`, `StatusCirPump`, `SecondaryCircuitStatus`, `Mc*Operation`, `GatewayLpcSignal`, `LpcPowerLimit`, `RoomTempDial`, `broadcast/*`, plus any register polled by the cloud gateway (`f1`). |
| **2. eBUSd internal polling (`r1` / `r2` / `r9`)** | Driven by `ebusd --pollinterval` (default `5 s`) | Managed natively by `ebusd` | Core live temperatures, flow rate, electrical power, refrigerant pressures/temperatures, `Z1RoomTemp`, `Hc1FlowTemp`, `HwcStorageTemp`. |
| **3. Staggered startup hydration** | Once at HA start (`5.0 s` delay + `0.8 s` pacing) | Only missing enabled registers | Absorbs retained MQTT topics first, then issues a one-shot `/get` for remaining enabled registers so HA starts with complete state. |
| **4. Freshness-aware fallback polling** *(only when `has_migo_link = false`, or outdoor/hydraulic-only when `poll_outdoor_stats_with_gateway = true`)* | **Fast:** `fallback_poll_interval` (default `300 s`)<br>**Slow:** every `3600 s` (`1 h`) | **Only stale live registers** (`live_age >= interval × 0.85`) | **Fast:** live states, thermodynamics, energy counters, `RunDataBuildingCPumpPower`, `SubcoolingTemp`, `RunDataHighPressureSwitch`, and `VR 70`/`VR 71` probes.<br>**Slow:** configuration parameters, monthly sums, lifetime `RunStats*`, `RunDataFourWayValve`, `VR 70`/`VR 71` errors, active timer slots, and hourly safety-net rescue for the 6 `r9` refrigeration probes if `--pollinterval=0` (non-gateway).<br>Any register that already arrived fresh as a **live (non-retained)** frame via `r1`/`r9` or the gateway is **skipped automatically**. |
| **5. On-demand optional polling** *(disabled-by-default entities)* | **Live optional:** `fallback_poll_interval` (live-freshness guarded)<br>**Slow optional:** every `6 h` (live-freshness guarded) | **Zero while disabled** | **Live optional:** enabled solar probes/pump, optional hydraulic/storage probes, `BuildingPumpModulation`, `RunDataFan2Speed`, `RunDataLowPressure`, `RunDataSuperheatTarget`, `SubcoolingTargetTemp` (wire-mapped to `RunDataSubcoolingTarget` on `HMU`), `RunDataHeaterFlowTemp`, `RunDataBackupHeaterPower`.<br>**Slow optional (6 h):** enabled yearly/total controller energy counters, `SolarPumpHours`, `GlobalSystemOff`, `HwcEnabled` (`VRC 700`), `hw_scop_*` (circuit-filtered: `RunDataScop*` on `HMUX0`, `Cop*Month` on `HMU`/`HMU00`), `RunDataInverterCurrentLimit`, `RunStatsFan2Hours`/`Starts`, `RunStatsCrankCaseHeater*`, `RunStatsCompressorSafetyRelay*`, and `LpcNominalPowerRange`. |
| **6. Optional eBUSd TCP diagnostics (`8888`)** | Every `60 s` (localhost/LAN TCP only) | **Zero eBUS bus traffic** | Daemon metrics (`symbol_rate`, `reconnects`, `masters`, `arbitration_latency`, `missing_csv_devices`), serial extraction, CSV `find -f` Repair verification, and confirmed `write` commands with retries. |

---

## 2. Why Some Entities Are Disabled by Default

Disabled-by-default entities (`entity_registry_enabled_default = false`) keep the Home Assistant UI clean and generate **zero eBUS traffic** unless you enable them (or they auto-enable passively):

| Group | Entities | Reason Disabled by Default | Behavior When Enabled / Detected |
| :--- | :--- | :--- | :--- |
| **Auto-enabled optional probes** | `System Flow Temperature`, `Buffer Tank Temperature (Top/Bottom)`, `DHW Tank Temperature (Top/Bottom)` | Physically unpopulated on most single-circuit setups (controller returns IEEE 754 `NaN` → `None`). | **One-shot passive auto-enable:** automatically enables once if valid finite temperature telemetry arrives on the bus (never overrides manual user disables). If enabled manually without a gateway, polls on demand at `fallback_poll_interval`. |
| **Auto-enabled solar thermal** | `Solar Pump`, `Solar Collector / Yield / Storage Top & Bottom Temps`, `Solar Pump Hours`, `Solar Thermal Yield` | Only present on installations with a solar thermal collector. | **One-shot passive auto-enable** on valid live solar telemetry; polls on demand (live or 6 h) once enabled. |
| **Controller yearly / total energy & yield sums** | `PrEnergySum*` (`ThisYear`, `LastYear`, `Total`, `Cooling`) and `Yield*` (14 sensors) | Redundant when using HA's Energy Dashboard and avoids 14 extra startup/periodic `/get` queries. | Polled every **6 h** (freshness-guarded) only while enabled. |
| **Hardware EU Data Act / monthly SCOP & pump modulation** | `Heating/DHW SCOP (Month/Total, Hardware)`, `Building Pump Modulation` | Supported on newer monobloc firmware (`HMUX0`) and on `HMU00` (`CopHc`/`CopHwc` total + `CopHcMonth`/`CopHwcMonth` monthly). | Polled every **6 h** (`hw_scop_*`, circuit-filtered) or at `fallback_poll_interval` (`BuildingPumpModulation`) only while enabled. |
| **Advanced outdoor refrigeration & hardware diagnostics** | `Superheat Target`, `Subcooling Target`, `Inverter Current Limit`, `Crankcase Heater Hours/Switches`, `Compressor Safety Relay Hours/Switches`, `DHW Configured` (`VRC 700`) | Engineering/service diagnostics not needed for everyday dashboards; keeping them off avoids unnecessary eBUS traffic. | Polled on demand (`Superheat/Subcooling Target` at `fallback_poll_interval`; the other 5 outdoor counters + `HwcEnabled` every **6 h**) only while explicitly enabled. |
| **Backup heater & §14a EnWG LPC** | `Hydraulic Auxiliary Heater Flow Temp`, `Backup Heater Power`, `LPC Power Limit`, `LPC Nominal Max Power`, `Hydraulic Module Thermal Energy` | Only relevant on installations with an internal immersion heater or German §14a EnWG grid dimming. | `Hydraulic Auxiliary Heater Flow Temp` (finite probe reading), `Backup Heater Power` (`>= 100 W`), and `LPC Power Limit` (active `0 < W < 655350 W`) **auto-enable automatically** (one-shot) when live hardware telemetry arrives; `LPC Nominal Max Power` polls every 6 h when enabled. |
| **Dual-fan units (Fan 2)** | `Fan 2 Speed`, `Fan 2 Operating Hours`, `Fan 2 Total Starts` | Most single-fan heat pumps (e.g., 5–12 kW and single-fan 15 kW models) do not have a second fan. | **Auto-enabled automatically** (one-shot) on dual-fan models (`105/6`, `125/6`, etc.) when any Fan 2 speed/hours/starts reading `> 0` arrives; zero periodic polling traffic on single-fan units. |
| **Optional calendars & cooling slot** | `DHW Circulation Schedule`, `Silent Mode Schedule`, `Zone 1 Cooling Time Slot Active` | Avoids cluttering the Calendar view or diagnostics when circulation pump, silent schedule, or cooling are unused. | Zero extra bus traffic for calendars (projected from cached `b5 55` slots). |
| **Installer safety switch** | `Global System Off (Installer)` (`GlobalSystemOff`) | **Safety:** turning it ON shuts down **all** heating/cooling zones **and** DHW simultaneously (leaving only frost protection). Requires `install`/`*` access level in `ebusd`. | Polled every **6 h** only if explicitly enabled. |
| **eBUSd TCP diagnostics** | `Symbol Rate`, `Reconnects`, `Masters`, `Arbitration Latency`, `Missing CSV Devices`, `Reload CSV`, `Restart Scan` | Automatically enabled when **eBUSd TCP** is configured and enabled; disabled otherwise. | Pure local TCP (`8888`), zero eBUS bus load. |
| **Secondary mixer circuits & extra VR 71 probes** | `VR 70 MC2*`, `VR 71 MC3*`, `VR 71 Sensor S7–S11`, `Signal S12–S13 (PWM)` | Only created when VR 70 or VR 71 is enabled; higher-numbered circuits/probes stay disabled until needed. | Passive `uw` (`Mc*Operation`) or part of existing `SensorData1`/`SensorData2` frames. |

---

## 3. Entity Catalog by Device

Legend for **Default** column:
- **Enabled** — active out of the box.
- **Disabled** — disabled by default (`entity_registry_enabled_default = false`).
- **Auto** — disabled by default, auto-enables once when valid passive telemetry arrives.
- **Conditional** — created/enabled only when the matching option (`heating_circuits`, `has_vr70`/`has_vr71`, `has_wireless_room_unit`, TCP, or `HMUX0`) is active.

---

### 3.1 Outdoor Unit (`08.hmux0` / `08.hmu*`)

#### Core Controls & Computed Thermodynamics (`sensor` / `number` / `select`)

| Entity | Platform | eBUS Source | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| Outdoor Unit Operating Status (Live Monitor) | `sensor` | `hmux0/HMUStatusCode` | Enabled | Live state code (`S.xxx` / `L.xxx` / `F.xxx`, 61 decoded states) translated into human-readable operating mode. |
| Active Error Diagnostics | `sensor` | `hmux0/Currenterror` | Enabled | Active outdoor fault code(s), or `OK` when clear. |
| Instantaneous Electric Power Consumption | `sensor` | `hmux0/RunDataElectricPowerConsumption` *(fb: `PowerStatus`)* | Enabled | Live outdoor electrical draw (W). |
| Instantaneous Thermal Power (Calculated) | `sensor` | `calculated` | Enabled | Real-time heat/cool output: $\text{Flow} \times \Delta T \times 1.163$ (W). |
| Primary Temperature Delta ($\Delta T$) | `sensor` | `calculated` | Enabled | Primary flow minus return temperature (`°C`). |
| Live Instantaneous COP / EER | `sensor` | `calculated` | Enabled | Thermal output / total electrical draw (guarded during defrost/transients). |
| Historical Heating / DHW COP & Cooling EER | `sensor` | `calculated` | Enabled | 3 separate sensors: cumulative seasonal COP (heating, DHW) and EER (cooling). |
| Historical Global Efficiency (COP/EER) | `sensor` | `calculated` | Enabled | Combined system-wide efficiency across all modes. |
| Total System / Heating / DHW Electrical Energy | `sensor` | `calculated` | Enabled | 3 Energy Dashboard sensors combining outdoor compressor + indoor hydraulic module Wh. |
| Total Cooling Electrical Energy | `sensor` | `hmux0/PrEnergyElectricCool` | Conditional (`HMUX0`) | Cumulative cooling electrical consumption (Wh). |
| Total Heating / DHW / Cooling Thermal Energy | `sensor` | `hmux0/PrEnergyThermal*` *(fb: `Yield*`)* | Enabled | 3 sensors: cumulative thermal energy delivered per mode (Wh). |
| Heating / DHW / Cooling Environmental Yield | `sensor` | `hmux0/PrEnergyEnvYield*` *(fb: `Yield*`)* | Enabled | 3 sensors: free energy extracted from outdoor air per mode (Wh). |
| Compressor Silent Operation Level | `number` | `hmux0/CompressorSilentOperationLevel` | Enabled (Config) | Compressor power cap (`%`) during Silent Mode. |
| DHW Charging Mode | `select` | `hmux0/HwcOperatingMode` | Enabled (Config) | DHW charging profile (`eco`, `normal`, `balance`). |

#### Live Hydraulics & Refrigeration Circuit (`sensor`)

| Entity | eBUS Source | Default | Description |
| :--- | :--- | :--- | :--- |
| Primary Flow / Return Temperature (High Precision) | `hmux0/RunDataFlowTemp`, `RunDataReturnTemp` *(fb: `Status01`)* | Enabled | High-resolution primary water temperatures (`0.0625 °C`). |
| Primary Circuit Water Flow Rate | `hmux0/RunDataFlowRate` | Enabled | Vortex flow sensor reading (`L/h`). |
| Building Circuit Pump Power | `hmux0/RunDataBuildingCPumpPower` | Enabled | Primary circulation pump PWM speed (`%`). |
| Outdoor Air Inlet Temperature | `hmux0/RunDataAirInletTemp` | Enabled | Air temperature entering the outdoor evaporator (`°C`). |
| R290 Refrigerant High Pressure | `hmux0/RunDataHighPressure` | Enabled | High-side refrigerant circuit pressure (`bar`). |
| R290 Refrigerant Low Pressure | `hmux0/RunDataLowPressure` | Disabled (Diag) | Low-side / suction refrigerant circuit pressure (`bar`, D.522; polled on demand only when enabled). |
| Compressor Suction / Discharge (Hot Gas) / EEV Outlet / Condenser Outlet Temp | `hmux0/RunDataCompressorInletTemp`, `CompressorOutletTemp`, `EEVOutletTemp`, `CondenserOutTemp` | Enabled | 4 refrigerant-side probe temperatures (`°C`). |
| Evaporation / Condensation / Condenser Liquid Outlet Temp | `hmux0/RunDataEvaporationTemp`, `CondensationTemp`, `CondensateTemp` | Enabled | 3 phase-change temperatures used for superheat and subcooling (`°C`). |
| Suction Line Superheat & Condenser Subcooling | `hmux0/RunDataSuperheat`, `calculated/Subcooling` (`SubcoolingTemp` priority) | Enabled | 2 refrigerant-cycle efficiency indicators (`°C` / K). |
| Compressor Energy Integral | `hmux0/RunDataEnergyIntegral` *(fb: `EnergyIntegral`)* | Enabled | Hysteresis energy integral (`°min`) governing compressor start/stop. |
| Compressor Target Flow Temperature | `hmux0/RunDataFlowTempDesired` | Enabled | Effective target flow temperature inside the outdoor unit (`°C`). |
| Internal Water Heat Output | `hmux0/RunDataHeatOutput` | Enabled | Heat pump's internal water-side thermal power estimate (`kW`). |
| Compressor Frequency (RPS) & Modulation (%) | `hmux0/RunDataCompressorSpeed`, `StateCompressor` | Enabled | Live inverter speed (`rps`) and modulation (`%`). |
| Fan 1 Speed / Fan 2 Speed | `hmux0/RunDataFan1Speed`, `RunDataFan2Speed` | Fan 1 Enabled · Fan 2 Disabled | Outdoor fan speed (`rpm`). |
| EEV Absolute Step Position | `hmux0/RunDataEEVPositionAbs` | Enabled | Electronic expansion valve opening (`steps`). |
| Requested Heat Pump Flow Setpoint & Mode (`SetMode`) | `hmux0/SetMode` | Enabled | Passive view of the exact setpoint and mode sent by the controller to the heat pump. |

#### Outdoor Binary Sensors, Diagnostics, Lifetime Stats & eBUSd Health

| Entity | Platform | eBUS Source | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| Compressor Running | `binary_sensor` | `hmux0/StateCompressor` | Enabled | `on` while compressor is actively running. |
| DHW Circulation Pump | `binary_sensor` | `hmux0/StatusCirPump` | Enabled | `on` while the controller's DHW circulation relay command (`b5 12 00`) is active (reports the bus command whenever `MultiRelaySetting=circulation`, even if no physical pump is wired; stays `on` continuously when `HwcOpMode=day`). |
| Defrost Active | `binary_sensor` | `hmux0/HMUStatusCode` | Enabled | `on` during active outdoor defrost (`S.516` / `PowerStatus` mode 4). |
| Energy Integration Active | `binary_sensor` | `hmux0/PowerStatus` | Enabled | `on` while heat pump is actively heating, cooling, making DHW, or defrosting. |
| 4-Way Reversing Valve | `binary_sensor` | `hmux0/RunDataFourWayValve` | Enabled (Diag) | Live state of the reversing valve (cooling / core defrost phase). |
| High Pressure Cutout | `binary_sensor` | `hmux0/RunDataHighPressureSwitch` | Enabled (Diag) | Safety problem indicator (NC switch: `off`/OK when closed, `on`/Problem if tripped). |
| Active System Fault | `binary_sensor` | Aggregated `Currenterror` + `HMUStatusCode` | Enabled (Diag) | `on` if any board (outdoor, controller, hydraulic, VR 70/71) reports an active fault. |
| System Health Alert | `binary_sensor` | `calculated/SystemHealthAlert` | Enabled (Diag) | Aggregated alert (faults, low/high pressure, or eBUS offline > 90 s debounce). |
| Outdoor Unit Heating / DHW Electrical Energy | `sensor` | `hmux0/PrEnergyElectricHc`, `PrEnergyElectricHwc` | Conditional (`HMUX0`, Diag) | Outdoor-only electrical Wh counters (separate from combined system totals). |
| Lifetime `RunStats*` Counters (26 sensors) | `sensor` | `hmux0/RunStats*` *(fb: `Compressor*`)* | Enabled (Diag) · Fan 2, Crankcase Heater & Safety Relay Disabled | Operating hours & start/switch counts for HMU, compressor (total + HC/HWC/Cool), heating/DHW/cooling modes, 3-way valve, 4-way valve, primary pump, Fan 1/2, condensate tray heater, D.074 aux heater switches, plus optional crankcase heater and compressor safety relay hours/switches (6 h optional poll when enabled). |
| Superheat Target & Subcooling Target | `sensor` | `hmux0/RunDataSuperheatTarget`, `SubcoolingTargetTemp` *(wire: `RunDataSubcoolingTarget` on `HMU`)* | Disabled (Diag) | 2 refrigerant-cycle target setpoints (`°C`), polled on demand at `fallback_poll_interval` only when enabled. |
| Inverter Current Limit | `sensor` | `hmux0/RunDataInverterCurrentLimit` | Disabled (Diag) | Active outdoor inverter current ceiling (`A`), polled every 6 h only when enabled. |
| Building Pump Modulation | `sensor` | `hmux0/BuildingPumpModulation` | Disabled (Diag) | Fine primary pump modulation (`%`, `HMUX0`). |
| Heating / DHW SCOP (Month & Total, Hardware) | `sensor` | `hmux0/RunDataScop*` *(fb: `CopHcMonth`/`CopHwcMonth`, `CopHc`/`CopHwc`)* | Disabled (Diag) | 4 hardware-calculated SCOP counters (`HMUX0` + monthly/total fallbacks on `HMU00`). Firmware reports `1.0` as a "no data" sentinel for modes that have never produced (e.g. a unit without DHW). |
| eBUS Signal & ebusd Daemon Status | `binary_sensor` | `global/signal`, `global/running` | Enabled (Diag) | Physical bus signal presence and `ebusd` daemon state. |
| eBUS Bus Health & eBUS Communication Problem | `sensor`, `binary_sensor` | `global/ebus_bus_health` (passive watchdog) | Enabled (Diag) | Zero-traffic RX/TX communication health (`ok`, `tx_degraded`, `rx_stalled`, `no_signal`, `daemon_offline`) + `problem` alert with TX error counts, RX/TX ages, `max_symbol_latency_ms`, and `max_arbitration_us`. |
| ebusd Uptime / Version / Scan Status | `sensor` | `global/uptime`, `version`, `scan` | Enabled (Diag) | Basic `ebusd` MQTT daemon metadata. |
| eBUS Symbol Rate / Reconnects / Masters / Arbitration Latency / Symbol Latency / Missing CSV Devices | `sensor` | TCP `info` (`global/*`) | Conditional (TCP, Diag) | 6 physical bus diagnostics populated when eBUSd TCP is enabled (`Arbitration Latency` reports 2-decimal `ms` + `max_arbitration_us`/`max_symbol_latency_ms` attributes; `Symbol Latency` exposes `max symbol latency` in `ms`). |
| Reload eBUSd CSV Files & Restart eBUSd Device Scan | `button` | TCP `reload` / `scan config` | Conditional (TCP, Diag) | 2 maintenance action buttons when eBUSd TCP is enabled. |

---

### 3.2 Climate Controller (`15.*` — `sensoCOMFORT 720` / `MiPro Sense`)

#### Primary Comfort & Control Entities

| Entity | Platform | eBUS Source | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| Zone 1 Climate | `climate` | `bass3/Z1*` + Cooling Double-Lock | Enabled | Main room thermostat: `off`/`heat`/`cool`/`auto`, presets (`comfort`, `eco`, `boost`, `away`), sentinel filtering, Heating & persistent Cooling Quick Veto. |
| Domestic Hot Water (DHW) | `water_heater` | `bass3/Hwc*` | Enabled | DHW control (`off`, `eco`/auto, `performance`/continuous, `boost` with smart latch & restore). |
| One-Time DHW Charge (Boost) | `switch` | `bass3/HwcSFMode` + latch | Enabled | Triggers a forced one-time DHW charge and restores prior setpoint automatically. |
| Cooling Season Authorization (Lock 1) | `switch` | `bass3/CoolingStartDate` / `EndDate` | Enabled | Opens/closes Hardware Cooling Lock 1 (date window). |
| Away Mode | `switch` | `bass3/Holiday*` | Enabled | Activates/cancels Holiday mode using configured dates. |
| Intensive Ventilation Boost (30 min) | `switch` | `bass3/Z1SFMode` (`ventilation`) | Enabled | Runs 30-minute intensive ventilation boost with countdown. |
| Zone 1 Heating / Cooling / DHW Operation Mode | `select` | `bass3/Z1OpMode`, `Z1OpModeCooling`, `HwcOpMode` | Enabled | Direct mode selectors (`off`, `auto`, `day`, `night`). |
| Away Mode & Cooling Start/End Dates | `datetime` | `bass3/Holiday*`, `Cooling*Date` | Enabled | 4 date/time pickers for Holiday and Cooling season windows. |
| Anti-Legionella Protection Day & Time | `select` / `time` | `bass3/HwcLegionellaDay`, `HwcLegionellaTime` | Enabled (Config) | Weekly thermal disinfection schedule. |
| Zone 1 Setpoints & Quick Veto Tuning | `number` | `bass3/Z1*`, `HwcTempDesired`, `HolidayTemp` | Enabled | Night/Manual heating & cooling setpoints, Quick Veto temp/duration, Heating & Cooling Quick Veto Boost Delta (`±K`), DHW target, Holiday temp. |
| Heating Curve & Installer Tuning Parameters (19 numbers, 4 selects/switches) | `number` / `select` / `switch` | `bass3/Hc1*`, `Hwc*`, `Bivalence*`, `DewPoint*`, `BufferChargeOffset`, etc. | Enabled (Config) | Heating curve, `ExcessTemp`, min/max flow limits, summer limit, bivalence points, cylinder hysteresis/offset/max time/lock time, dew-point offset & monitoring, adaptive curve, parallel loading, room modulation, night lowering mode, outside temp calibration, continuous heating, frost override. |
| Global System Off (Installer) | `switch` | `bass3/GlobalSystemOff` | Disabled (Config) | **Caution:** switches the entire system (all zones + DHW) OFF. |

#### Controller Telemetry, Schedules, Optional Probes & Solar (`sensor` / `binary_sensor` / `calendar`)

| Entity | Platform | eBUS Source | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| System Operating State & Active Error Diagnostics | `sensor` | `bass3/SystemOperatingState`, `Currenterror` | Enabled | Global controller operating state and controller fault diagnostics. |
| System Water Pressure | `sensor` | `bass3/WaterPressure` *(fb: `08/FlowPressure`, `08/RunDataWaterPressure`, `08/Status07`, `76.vwzio`)* | Enabled | Hydraulic circuit water pressure (`bar`). |
| Displayed & 24h Average Outside Temperature | `sensor` | `bass3/DisplayedOutsideTemp`, `OutsideTempAvg` *(fb: `broadcast/OutsideTempAvg`)* | Enabled | Live and 24-hour rolling outdoor temperature (`°C`). |
| Zone 1 Room Temp, Humidity & Effective Setpoint | `sensor` | `bass3/Z1RoomTemp`, `Z1RoomHumidity`, `Z1ActualRoomTempDesired` | Enabled | Current room climate and sentinel-filtered active target (`°C` / `%`). |
| Circuit 1 Flow Temp & Calculated Flow Setpoint | `sensor` | `bass3/Hc1FlowTemp`, `Hc1ActualFlowTempDesired` | Enabled | Actual Circuit 1 flow temperature and curve-calculated setpoint (`°C`). |
| DHW Tank Temp (SP1) & DHW Flow Temp | `sensor` | `bass3/HwcStorageTemp`, `HwcFlowTemp` | Enabled | Primary DHW cylinder sensor and DHW flow target (`°C`). |
| System Flow Temp, Buffer Tank (Top/Bottom) & DHW Tank (Top/Bottom) | `sensor` | `bass3/SystemFlowTemp`, `HcStorageTempTop/Bottom`, `HwcStorageTempTop/Bottom` | **Auto** | 5 optional NTC probes (`VF1`, heating buffer tank, stratified DHW cylinder); auto-enable passively when a physical probe reports a finite value. |
| Zone 1 / DHW Status & Hydraulic Scheme | `sensor` | `bass3/Z1Status`, `HwcStatus`, `HydraulicScheme` | Enabled | Circuit states and active hydraulic scheme code (e.g. `8`, `11`). |
| Remaining Duration Counters (4 sensors) | `sensor` | `HolidayEndDate`, `CoolingEndDate`, `calculated` | Enabled | Days remaining for Holiday/Cooling; minutes remaining for Quick Veto and Intensive Ventilation. |
| Circuit 1 Pump Status, Zone 1 Heating Demand, Cooling Lock 1, Broadcast Cooling, Heating/Cooling Time Slot | `binary_sensor` | `bass3/Hc1PumpStatus`, `Z1HeatingState`, `CoolingReleaseStatus`, `broadcast/CoolingStatus`, `Z1*TimeSlotActive` | Enabled · Cooling Slot Disabled | Real-time Circuit 1 pump running state, demand, hardware cooling release, and active schedule slot indicators. |
| Maintenance Due & Next Maintenance Date | `binary_sensor` / `sensor` | `bass3/MaintenanceDue`, `MaintenanceDate` | Enabled (Diag) | Maintenance reminder flag (with `next_maintenance_date` attribute) and localized date sensor. |
| Internet Gateway Connection | `binary_sensor` | `bass3/GatewayLpcSignal` *(fb: `AppSessionStatus`)* | Enabled (Diag) | Indicates active cloud/EEBUS gateway presence (`lpc_signal` attribute). |
| DHW Configured (`VRC 700` / `MiPro`) | `binary_sensor` | `700/HwcEnabled` *(or `b7s/HwcEnabled`)* | Conditional (`VRC 700`, Disabled Diag) | Reports whether DHW cylinder configuration is enabled in `VRC 700` / `MiPro` / `MiPro R` (6 h optional poll only when enabled). |
| Controller Diagnostics (Circuit Type, Curve Adaptation, Mixer Movement, Multi-Relay/Input) | `sensor` | `bass3/Hc1CircuitType`, `Hc1HeatCurveAdaption`, `Hc1MixerMovement`, `MultiRelaySetting`, `MultiInputSetting` | Enabled (Diag) | Hardware configuration readouts from the controller (`MultiRelaySetting` covers `circulation`, `dryer`, `zone`, `legiopump`, `not_connected`, and `cool`). |
| Weekly Schedule Summaries (5 sensors) | `sensor` | `bass3/*Timer_*` | Enabled | Human-readable active schedule strings for Zone 1 Heating, DHW, Cooling, Circulation, and Silent Mode. |
| Schedule Calendars (5 calendars) | `calendar` | Cached `b5 55` / `b5 24` slots | Heating/DHW/Cooling Enabled · Circulation/Silent Disabled | Read-only Home Assistant Calendar projections (zero extra bus traffic). |
| Controller Monthly & Total Energy Counters (6 enabled + 14 disabled) | `sensor` | `bass3/PrEnergySum*`, `Yield*` | HC/HWC This/Last Month & Total Enabled · Yearly/Total/Cooling/Yield Disabled | Controller-reported energy and environmental yield summaries (disabled ones poll every 6 h on demand). |
| Solar Thermal Entities (7 entities) | `binary_sensor` / `sensor` | `bass3/Solar*` | **Auto** | Solar pump, collector/yield/storage top & bottom temps, pump hours, and solar yield; auto-enable passively if solar telemetry arrives. |

---

### 3.3 Multi-Zone Extensions (Zones 2 & 3)

Created **only** when **Heating Circuits** is set to `2` or `3` in setup/reconfigure (zero entities and zero bus traffic on 1-zone setups). Each secondary zone (`n = 2` or `3`) adds:
- **1 `climate`**: `Zone {n} Climate` (heating/cooling modes, presets, Heating & persistent Cooling Quick Veto).
- **12 `sensor`**: room temp, humidity, effective setpoint, circuit flow temp & setpoint, zone/circuit status, circuit type, room-zone mapping, curve adaptation, mixer movement, Quick Veto remaining time, plus **2 weekly schedule summary sensors** (heating & cooling).
- **4 `binary_sensor`**: `Hc{n}PumpStatus`, `Z{n}HeatingDemand`, `Z{n}TimeSlotActive`, `Z{n}CoolingTimeSlotActive` (disabled by default).
- **13 `number`**: heating curve, `ExcessTemp`, min/max heating & min cooling flow, summer limit, dew-point offset, night/manual heating & cooling setpoints, Quick Veto temp & duration.
- **4 `select`**: heating/cooling op mode, night lowering mode, room temp modulation.
- **2 `switch`**: dew-point monitoring, cooling enabled.
- **2 `calendar`**: Zone `{n}` Heating & Cooling schedules (when schedule calendars are enabled).

---

### 3.4 Hydraulic Interface (`76.vwzio*` / `76.vwz`)

| Entity | Platform | eBUS Source | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| Secondary Circuit Status & DHW Status | `sensor` | `vwzio/SecondaryCircuitStatus` *(fb: `Status01`)* | Enabled | Live hydraulic module operating mode (`standby`, `heating`, `cooling`, `dhw`, etc.) decoded from `pump_mode` & `valve_mode` (passive 10 s `b512 0f`). |
| Secondary Circuit Pump (MA1) | `binary_sensor` | `vwzio/SecondaryCircuitStatus` (`pump_mode` bit 0) | Enabled | Live state of the hydraulic module secondary circuit pump output (`MA1`, e.g., system separator / buffer pump). |
| DHW 3-Way Diverter Valve (UV1) | `binary_sensor` | `vwzio/SecondaryCircuitStatus` (`valve_mode`) | Enabled | Live state of the hydraulic module 3-way diverter valve (`UV1`: `on` = DHW charging `valve_mode=2`, `off` = heating `valve_mode=1`). |
| SG Ready / EVU Status | `sensor` | `vwzio/SecondaryCircuitStatus` | Enabled | Grid contact state (`normal`, `pv_boost`, `evu_lock`, `evu_lock_pv_boost`); omitted/neutral on Split `VWZ00`. |
| Active Error Diagnostics | `sensor` | `vwzio/Currenterror` | Enabled | Hydraulic board fault code(s), or `OK`. |
| Instantaneous Electric Power Consumption | `sensor` | `vwzio/PowerStatus` | Enabled | Hydraulic board + backup heater live electrical draw (W). Note: `VWZIO` boards normally report a constant `~3 W` standby draw (`~72 Wh/day`, `~26 kWh/year`) that also accumulates into `PrEnergyElectricHc` and `RunStatsHeaterEnergy` even when the backup immersion heater has never activated. |
| Hydraulic Auxiliary Heater Electric Energy | `sensor` | `vwzio/RunStatsHeaterEnergy` | Enabled | Immersion heater accumulated electric energy counter (`kWh`). |
| Hydraulic Auxiliary Heater Flow Temp | `sensor` | `vwzio/RunDataHeaterFlowTemp` | Disabled *(auto-enabled on live probe)* | Immersion heater outlet flow temperature (`°C`); automatically enabled once a physical probe reports a finite reading (stays disabled on modules without a backup heater such as `HPIM 7` / `VWZ AI`). |
| Hydraulic Module Heating / DHW Electrical Energy | `sensor` | `vwzio/PrEnergyElectricHc`, `PrEnergyElectricHwc` | Enabled (Diag) | Hydraulic module electrical Wh counters (summed into system totals). |
| Hydraulic Auxiliary Heater Hours & Starts (Heating / DHW) | `sensor` | `vwzio/RunStatsHeaterHc`, `RunStatsHeaterHwc` | Enabled (Diag) | 4 diagnostic counters for immersion heater runtime and cycles. |
| Backup Heater Power | `sensor` | `vwzio/RunDataBackupHeaterPower` | Disabled (Diag, auto-enabled on probe or `>= 100 W`) | Live immersion heater power stage (`W`); auto-enabled alongside `vwzio_heater_flow_temp` when a physical heater probe is detected, or independently once real heating power (`>= 100 W`) is observed (ignores `0 W` idle and `5 W` `HW=0504` board standby). |
| Hydraulic Module Heating / DHW Thermal Energy | `sensor` | `vwzio/PrEnergyThermalHc`, `PrEnergyThermalHwc` | Disabled (Diag) | Internal thermal Wh counters from the hydraulic board. |
| LPC Power Limit & Nominal Max Power (§14a EnWG) | `sensor` | Aggregated `vwzio` + `hmux0/hmu` `LpcPowerLimit`, `LpcNominalPowerRange` | Disabled (Diag, `LPC Power Limit` auto-enabled on active limit) | 2 aggregated §14a EnWG dimming limit & nominal ceiling sensors (`W`, filtering `655350 W` inactive sentinel; `LPC Power Limit` auto-enables one-shot when an active limit `0 < W < 655350 W` arrives). |

---

### 3.5 Wireless Room Thermostat (`04.netx3` / `f6.netx3` / `broadcast`)

Created **only** when **Wireless Room Unit** is enabled (disabling it later in Reconfigure removes the `04_*` wireless entities and unused device while re-parenting `Broadcast Outside Temperature` and `Broadcast eBUS System Date & Time` onto the Climate Controller to preserve entity IDs and recorder history):

| Entity | Platform | eBUS Source | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| Wireless Thermostat Dial Setting | `sensor` | `04/RoomTempDial` | Enabled | Raw rotary dial reading broadcast by the wireless thermostat (`°C`). |
| Wireless Thermostat Target Setpoint | `sensor` | `bass3/Z1ManualTemp` | Enabled | Stable mirror of the effective manual setpoint (`°C`). |
| Broadcast Outside Temperature | `sensor` | `broadcast/Outsidetemp` | Enabled | Raw outside temperature broadcast on the bus (`°C`). |
| Broadcast eBUS System Date & Time | `sensor` | `broadcast/Vdatetime` *(fb: `Datetime`)* | Enabled | System clock broadcast by the master controller. |

---

### 3.6 Mixer Module (`52.vr_70` / `26.vr_71`)

Created **only** when **VR 70** or **VR 71** is selected in setup/reconfigure:

| Entity | Platform | eBUS Source | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| VR 70 Sensors S1–S6 | `sensor` | `vr_70/SensorData` | Enabled (`VR 70`) | 6 NTC temperature probes (`°C`). |
| VR 71 Sensors S1–S6 / S7–S11 | `sensor` | `vr_71/SensorData1`, `SensorData2` | S1–S6 Enabled · S7–S11 Disabled (`VR 71`) | Up to 11 NTC temperature probes (`°C`), automatically filtering disconnected-probe null sentinels. |
| VR 71 Signals S12–S13 (PWM) | `sensor` | `vr_71/SensorData2` (`s12`, `s13`) | Disabled (`VR 71`) | PWM signal duty cycle (`%`; `100 %` = connected & off, `0 %` = disconnected) with `connection_status` attribute (`off` / `on` / `not_configured`). |
| Mixer Circuit Target Flow Temp & Mixer Position | `sensor` | `vr_70/Mc1–2Operation`, `vr_71/Mc1–3Operation` | MC1 (VR 70) & MC1–2 (VR 71) Enabled · MC2 (VR 70) & MC3 (VR 71) Disabled | Per-mixer-circuit flow setpoint (`°C`) and valve opening (`%`). |
| Mixer Circuit Circulation Pump | `binary_sensor` | `vr_70/Mc1–2Operation`, `vr_71/Mc1–3Operation` | Same as above | Live secondary mixer pump state (`on`/`off`). |
| VR 70 / VR 71 Active Error | `sensor` | `vr_70/Currenterror`, `vr_71/Currenterror` | Enabled (Diag) | Mixer module fault code(s), or `OK` (also feeds `Active System Fault` and `System Health Alert`). |

---

### 3.7 eBUS DHW Cylinder (`a2.big00`)

Created **only** when **eBUS DHW cylinder installed (`uniSTOR exclusive / BIG00, a2`)** is enabled in setup/reconfigure (zero overhead when disabled):

| Entity | Platform | eBUS Source | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| Top Temperature | `sensor` | `big00/StorageTemps.top` | Enabled (`BIG00`) | Upper cylinder temperature sensor (`°C`, `b5 04 10`). |
| Bottom Temperature | `sensor` | `big00/StorageTemps.bottom` | Enabled (`BIG00`) | Lower cylinder temperature sensor (`°C`, matches tank display). |
| Energy Level | `sensor` | `big00/EnergyLevel.level` | Enabled (`BIG00`) | Stored energy level (`%`, `b5 09 29 0c 00`, matches the tank display dots). |

> **Discovery & polling notes:** `BIG00` (`a2`) is a passive slave that does not answer eBUSd's normal broadcast startup scan and is not polled by the controller or cloud gateway. When eBUSd TCP is enabled alongside this option, the integration automatically runs a targeted `scan a2` after eBUSd startup/reload (with cooldown) and polls `StorageTemps` + `EnergyLevel` every `fallback_poll_interval` seconds (default `300 s`, skipped if fresh telemetry already arrived). In MQTT-only mode, run `ebusctl scan a2` after eBUSd startup/reload to load `vaillant/a2.big00.csv`.
