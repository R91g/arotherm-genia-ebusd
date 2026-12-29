# Supported Hardware

**🇬🇧 English** | [🇪🇸 Versión en Español](hardware_es.md)

Vaillant and Saunier Duval aerothermal heat pumps share the same eBUS electronic boards and register maps. During setup (or later via **Reconfigure**) you select the manufacturer so device names and model labels match your installation.

## Validation Status

The developer's reference installation is a `15.bass3` controller with an `08.hmux0` outdoor unit, `76.vwzio` hydraulic module and `04.netx3` / `f6.netx3` wireless receiver; those CSV definitions are exercised daily on that live hardware. The remaining boards (`15.720`, `15.bass2`, `15.basv3`, `15.basv2`, `15.ctlv2`, `15.ctlv3`, `15.ctls2`, `15.ctls3`, `15.700`, `15.b7s`, `08.hmu`, `08.hmu.HW5103`, `76.vwzio.HW0504`, `76.vwz`, `52.vr_70`, `26.vr_71`, `a2.big00`, `f6.netx2`) are supported from their register maps and from community tester reports, and their definitions track the reference ones register by register. If you run any of these variants and something does not decode correctly, please open an issue with an anonymized [`dump_mqtt_values`](services.md#8-arotherm_genia_ebusddump_mqtt_values) capture.

## Outdoor Units - Heat Pumps (`08.hmux0` / `08.hmu` / `08.hmu.HW5103`)

| Series / Generation | Vaillant Models | Saunier Duval Models |
| :--- | :--- | :--- |
| **`aroTHERM plus ES` (`/7.1 A`) / `GeniaAir Max ES`** | `aroTHERM plus ES VWL 55/7.1 A 230V`<br>`aroTHERM plus ES VWL 85/7.1 A 230V`<br>`aroTHERM plus ES VWL 125/7.1 A 230V`<br>`aroTHERM plus ES VWL 125/7.1 A 400V`<br>`aroTHERM plus ES VWL 155/7.1 A 230V`<br>`aroTHERM plus ES VWL 155/7.1 A 400V` | `GeniaAir Max ES 5`<br>`GeniaAir Max ES 8`<br>`GeniaAir Max ES 12`<br>`GeniaAir Max ES 15`<br>`GeniaAir Iso ES` |
| **`aroTHERM pro` (`/7.1 A`)** | `aroTHERM pro VWL 35/7.1 A 230V`<br>`aroTHERM pro VWL 55/7.1 A 230V`<br>`aroTHERM pro VWL 75/7.1 A 230V`<br>`aroTHERM pro VWL 85/7.1 A 230V`<br>`aroTHERM pro VWL 125/7.1 A 230V`<br>`aroTHERM pro VWL 125/7.1 A 400V`<br>`aroTHERM pro VWL 155/7.1 A 230V`<br>`aroTHERM pro VWL 155/7.1 A 400V` | — |
| **`aroTHERM plus` (`/8.1 A`)** | `aroTHERM plus VWL 35/8.1 A 230V`<br>`aroTHERM plus VWL 55/8.1 A 230V`<br>`aroTHERM plus VWL 75/8.1 A 230V`<br>`aroTHERM plus VWL 105/8.1 A 230V`<br>`aroTHERM plus VWL 105/8.1 A 400V`<br>`aroTHERM plus VWL 125/8.1 A 230V`<br>`aroTHERM plus VWL 125/8.1 A 400V` | — |
| **`aroTHERM plus` (`/6 A`) / `GeniaAir Max`** | `aroTHERM plus VWL 35/6 A 230V`<br>`aroTHERM plus VWL 55/6 A 230V`<br>`aroTHERM plus VWL 75/6 A 230V`<br>`aroTHERM plus VWL 105/6 A 230V`<br>`aroTHERM plus VWL 125/6 A 230V`<br>`aroTHERM plus VWL 125/6 A` | `GeniaAir Max 4`<br>`GeniaAir Max 6`<br>`GeniaAir Max 8`<br>`GeniaAir Max 11`<br>`GeniaAir Max 15` |
| **`aroTHERM Split` (`/5 AS`) / `GeniaAir Split`** | `aroTHERM Split VWL 35/5 AS 230V`<br>`aroTHERM Split VWL 55/5 AS 230V`<br>`aroTHERM Split VWL 75/5 AS 230V`<br>`aroTHERM Split VWL 105/5 AS`<br>`aroTHERM Split VWL 125/5 AS` | `GeniaAir Split 4`<br>`GeniaAir Split 6`<br>`GeniaAir Split 8`<br>`GeniaAir Split 12` |

## Indoor Hydraulic Modules, Interfaces & Towers (`76.vwzio` / `76.vwzio.HW0504` / `76.vwz`)

| Component Type | Vaillant Models | Saunier Duval Models |
| :--- | :--- | :--- |
| **Wall Hydraulic Module (with backup heater)** | `VWZ MEH 97/7`<br>`VWZ MEH 97/6` | `HPIM 7 230V`<br>`Hydraulic Module HE 9-7 W` |
| **Wall Hydraulic Module / Appliance Interface** | `VWZ MH 97/7`<br>`VWZ AI` / `VWZ AI 7/230V` | `HPIM 7 230V` |
| **All-in-One Hydraulic Tower (Integrated DHW)** | `uniTOWER VIH QW 190/7`<br>`uniTOWER VIH QW 190/6`<br>`uniTOWER Split VWL 58/5 IS` / `78/5 IS` / `128/5 IS` | `GeniaSet FEW/FIW 200-7`<br>`GeniaSet Split FEW 190-5` |
| **Split Wall Hydraulic Module (`ID=VWZ00`, `76.vwz.csv`)** | `Hydraulic Station VWL 57/5 IS`<br>`Hydraulic Station VWL 77/5 IS`<br>`Hydraulic Station VWL 127/5 IS` | `Hydraulic Module HA 4-5 / 6-5 WSB`<br>`Hydraulic Module HA 8-5 / 12-5 WSB` |

## System Controllers & Optional Accessories

| Component Role | Vaillant Models | Saunier Duval Models | eBUS Address |
| :--- | :--- | :--- | :---: |
| **System Climate Controller (Required)** | `sensoCOMFORT VRC 720` (Gen 1 `72000`, `720/2`, `720/3`) | `MiPro Sense SRC 720` (`720/2`, `720/3`) | `15` (`720` / `BASS3` / `BASS2` / `BASV3` / `BASV2` / `CTLV3` / `CTLV2` / `CTLS3` / `CTLS2`) |
| **System Climate Controller — `b5 24` Family** | `multiMATIC VRC 700` (`70000`, `700/2`–`700/6`) | `MiPro` (`70000`) / `MiPro R` (`B7S00`) | `15` (`700` / `B7S` · `vaillant/15.700.csv`, `vaillant/15.b7s.csv`) |
| **Mixer / Solar Expansion Module — 2 Circuits (Optional)** | `VR 70` (`FM3`) *(auto-detected via eBUSd TCP or selectable in Setup/Reconfigure)* | `RED-3` *(auto-detected via eBUSd TCP or selectable in Setup/Reconfigure)* | `52` (`VR_70`) |
| **Mixer / Solar Expansion Module — 3 Circuits (Optional)** | `VR 71` (`FM5`) *(auto-detected via eBUSd TCP or selectable in Setup/Reconfigure)* | `RED-5` *(auto-detected via eBUSd TCP or selectable in Setup/Reconfigure)* | `26` (`VR_71`) |
| **eBUS DHW Cylinder (Optional)** | `uniSTOR exclusive` (`VIH RW 300/3 MR R1` · `BIG00`, opt-in in Setup/Reconfigure) | *(Vaillant `BIG00` compatible)* | `a2` (`BIG00` · `vaillant/a2.big00.csv`) |
| **Wireless Room Thermostat / RF Receiver (Optional)** | `sensoCOMFORT RF VRC 720f` (`NETX3` / `NETX2`) | `MiPro Sense RF SRC 720f` (`NETX3` / `NETX2`) | `04` / `f6` |
| **Official Cloud Gateway (Optional)** | `myVAILLANT connect VR 940f` / `sensoNET VR 921` | `MiGo Link SR 940f` | Master `f1` |

## `multiMATIC VRC 700` / `MiPro` / `MiPro R` (`15.700` / `15.b7s` · `b5 24`)

Select **Controller Family → `multiMATIC VRC 700` / `MiPro` / `MiPro R`** during Setup or **Reconfigure** (auto-detected when eBUSd TCP is enabled) and deploy the bundled CSVs:

- **Supported features:** Full telemetry (including `RoomHumidity` on Zone 1, `PrEnergySum` total energy alias, and `RunDataWaterPressure` / `Status07.pressure` fallback), seasonal winter-safe climate control (`OFF`/`HEAT`/`COOL`, `Z{n}DayTemp`, single `Z{n}CoolingTemp`, `ManualCooling` days), DHW boost (`HwcSFMode`, up to `70 °C`), date-only Holiday Mode (`HolidayStartPeriod`/`EndPeriod`, up to `30 °C`), 6.0 h Quick Veto (with live-verified short duration support), and **native `b5 24` weekly schedules** (calendars, summary sensors, `read_time_program`, `write_time_program`, and `set_weekly_timer` — up to 3 slots/day in 10-minute steps, global setpoints without per-slot temperature, full read/write support across all 9 programs: Heating `Z1`/`Z2`/`Z3`, DHW, Cooling `Z1..Z3`, Circulation `CcTimer`, and Silent Mode `NoiseReductionTimer`).
- **Hardware differences:** `VRC 720`-only registers (`VentilationBoost`, `CoolingStartDate`/`EndDate`, `Z{n}HeatingState`, `Z{2..3}RoomHumidity`, `Z{n}QuickVetoDuration`, and the 13 extended annual/monthly energy/yield counters) do not exist on `VRC 700` hardware and are omitted automatically.

## Multi-Zone / Multi-Circuit Systems (Zones 1–3)

Installations with **2 or 3 heating/cooling circuits** (for example, radiators + underfloor heating managed by a `VR 70` / `FM3` / `RED-3` or `VR 71` / `FM5` / `RED-5`) are supported opt-in during Setup or **Reconfigure**:

- **Heating circuits (`1`–`3`, default `1`):** Enables dedicated `climate`, `sensor`, `number`, `select`, `switch`, and `calendar` entities for Zone 2 and Zone 3 (including full heating/cooling Quick Veto, `Hc2`/`Hc3` flow/pump/mixer/curve telemetry, and 12-slot `Z2Timer`/`Z3Timer`/`Z2CoolingTimer`/`Z3CoolingTimer` weekly schedules). Zones without a dedicated room thermostat (weather-compensated only) are fully supported.
- **Mixer module (`none`, `VR 70 / FM3 / RED-3`, `VR 71 / FM5 / RED-5`):** Creates a dedicated Mixer Module device exposing NTC temperature probes (`S1`–`S6` on `VR 70`, `S1`–`S11` on `VR 71`, with disconnected probes safely reporting `Unknown`), PWM signal duty cycle & connection status (`S12`–`S13` on `VR 71`, disabled by default), mixer circuit valve/pump/target telemetry (`MC1`–`MC2` or `MC1`–`MC3`), relays, and active errors.
- **Zero overhead for single-zone setups:** When configured with `1` heating circuit and no mixer module, no secondary zone or mixer entities are created and zero extra eBUS traffic is generated. If eBUSd TCP is enabled, both the active circuit count (`Hc2CircuitType`/`Hc3CircuitType`) and mixer module (`scan.52`/`scan.26`) are pre-detected automatically.

## Cloud Gateway Coexistence

An official gateway (`myVAILLANT connect` / `MiGo Link`) is **not required**. The integration combines passive listening with the scheduled reads that `ebusd` itself performs for the outdoor CSV registers marked `r1` (`RunDataElectricPowerConsumption`, with `PowerStatus` as fallback) and `r2` (`RunDataFlowTemp`, `RunDataReturnTemp`, `RunDataFlowRate`). On top of that: if a gateway is installed, the integration passively captures the telemetry it generates (and offers an opt-in **Poll outdoor statistics & refrigerant telemetry with cloud gateway** toggle under **Configure** for gateways such as `VR 940f` that skip outdoor `b5 09`/`b5 16` registers); if none is installed, disable the gateway toggle during setup and the integration adds a gentle fallback `/get` polling loop for core registers at a configurable interval (default `300 s`).

