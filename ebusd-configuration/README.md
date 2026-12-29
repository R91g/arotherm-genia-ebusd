# Optimized eBUSd CSV Configuration — aroTHERM & GeniaAir (eBUS)

**🇬🇧 English** | [🇪🇸 Guía de instalación en Español](../docs/installation_es.md#2-desplegar-los-archivos-csv-de-ebusd) | [🇬🇧 Installation Guide](../docs/installation.md#2-deploy-the-ebusd-csv-configuration) | [🇬🇧 Main README](../README.md)

This directory contains **reverse-engineered and collision-free** eBUS message definitions (`.csv`) purpose-built for modern **Vaillant** and **Saunier Duval** R290 air-to-water heat pump installations (replacing upstream default `ebusd` CSVs, which target legacy boilers/controllers and are incompatible with these platforms):

- **Outdoor Heat Pumps (`08.hmux0` / `08.hmu` / `08.hmu.HW5103`):** Vaillant `aroTHERM plus ES` (`VWL 55–155/7.1 A`), `aroTHERM pro` (`VWL 55–155/7.1 A`), `aroTHERM plus` (`VWL 35–125/8.1 A` & `/6 A`) & Saunier Duval `GeniaAir Max ES` (`5–15`), `GeniaAir Iso ES`, `GeniaAir Max` (`4–15`).
- **System Climate Controllers (`15.720` / `15.bass3` / `15.bass2` / `15.basv3` / `15.basv2` / `15.ctlv2` / `15.ctlv3` / `15.ctls2` / `15.ctls3` / `15.700` / `15.b7s`):** Vaillant `sensoCOMFORT` (`VRC 720` Gen 1 `72000`, `VRC 720/2`, `VRC 720/3`, `VRC 720f/2`, `VRC 720f/3`), `multiMATIC` (`VRC 700`, `70000`, `b5 24`) & Saunier Duval `MiPro Sense` (`SRC 720/2`, `SRC 720/3`, `SRC 720f/2`, `SRC 720f/3`) / `MiPro` / `MiPro R` (`15.700` / `15.b7s`).
- **Indoor Hydraulic Modules & Towers (`76.vwzio` / `76.vwz`):** Vaillant `VWZ MEH 97/7`, `VWZ MH 97/7`, `VWZ AI` / `VWZ AI 7/230V`, `uniTOWER VIH QW 190/7` & Saunier Duval `HPIM 7 230V`, `HE 9-7 W`, `HA 12-5 WSB` (`VWZ00`), `GeniaSet FEW/FIW 200-7`.
- **Mixer / Solar Expansion Modules (Optional, `52.vr_70` / `26.vr_71`):** Vaillant `VR 70` (`FM3`) / `VR 71` (`FM5`) & Saunier Duval `RED-3` / `RED-5` (temperature probes S1–S11, PWM signals S12–S13 on VR 71, mixer circuits MC1–MC3 valves, flow targets, pumps, and active error).
- **eBUS DHW Cylinders (Optional, `a2.big00`):** Vaillant `uniSTOR exclusive` (`VIH RW 300/3 MR R1`, slave `a2` / `BIG00` — top/bottom tank temperatures and energy level).
- **Wireless Room Thermostats (`04.netx3` / `f6.netx3`):** Vaillant `sensoCOMFORT RF` (`VRC 720f`) & Saunier Duval `MiPro Sense RF` (`SRC 720f`).
- **Official Cloud Gateways (Optional, eBUS `f1`):** Vaillant `myVAILLANT connect` (`VR 940f`) / `sensoNET` (`VR 921`) & Saunier Duval `MiGo Link` (`SR 940f`).

---

## File Map & eBUS Device Addresses

| File | eBUS Address | Physical Component | Primary Function |
| :--- | :---: | :--- | :--- |
| **`broadcast.csv`** | `broadcast` / `FE` | Global bus | Broadcast outdoor temperature, eBUS system date/time, active cooling broadcast status. |
| **`vaillant/08.hmux0.csv`** | `08` (`HMUX0`) | Outdoor unit PCB | Compressor telemetry, R290 high & low pressure, flow rate, instantaneous power, live `r9;u` energy integral, IEEE 754 (`EXP`) energy counters, runtime hours/starts, D.500/D.516/D.527 diagnostics, and 60+ `HMUStatusCode` states. |
| **`vaillant/08.hmu.csv`** | `08` (`HMU` / `HMU00`) | Outdoor unit PCB (alt) | Definition for international/German Vaillant `aroTHERM plus` units (`ID=HMU00`), including `b5 16` Wh energy counters (`PrEnergy*`) alongside `b5 1a` telemetry. |
| **`vaillant/08.hmu.HW5103.csv`** | `08` (`HMU` HW=5103) | Outdoor unit PCB (HW 5103) | Dedicated hardware profile for `HMU00` units with `HW=5103`. Byte-for-byte aligned with `08.hmu.csv`. |
| **`vaillant/15.700.csv`** | `15` (`700` / `70000`) | `multiMATIC VRC 700` / `MiPro` | Upstream-compatible `b5 24` definition for `VRC 700` / `MiPro` (`Z1..Z3DayTemp`, `Z1..Z3CoolingTemp`, `ManualCooling`, `HolidayStartPeriod`/`EndPeriod`, `RoomHumidity`, `SystemOperatingState`, `Z1..Z3Status`, `HwcEnabled`, verified `020101ff0d00` `HwcSFMode` and `0401ff01` `HwcTimer_*` / `CcTimer_*` / `NoiseReductionTimer_*` writes, variable-length `STR:*` names, plus passive `Hc2`/`Hc3` and `GatewayLpcSignal`). |
| **`vaillant/15.b7s.csv`** | `15` (`B7S` / `B7S00`) | Saunier Duval `MiPro R` | Byte-for-byte twin of `15.700.csv` for Saunier Duval `MiPro R` (`ID=B7S00`) controllers. |
| **`vaillant/15.720.csv`** | `15` (`720` / `72000`) | `sensoCOMFORT` Gen 1 (`VRC 720`) | Twin definition of `15.bass3.csv` for Gen 1 Vaillant `sensoCOMFORT VRC 720` controllers scanning as `ID=72000`. |
| **`vaillant/15.bass3.csv`** | `15` (`BASS3`) | `MiPro Sense` RF (`SRC 720f/3`) | Multi-zone (Zones 1–3) day/night/cooling setpoints, heating curves, DHW control & hysteresis, Cooling Double-Lock dates, service energy totals, and `b5 55` weekly timers (HC2/HC3 in pure `r;u` with zero auto-polling). |
| **`vaillant/15.bass2.csv`** | `15` (`BASS2`) | `MiPro Sense` RF (`SRC 720f/2`) | Twin definition of `15.bass3.csv` for Saunier Duval `MiPro Sense` `/2` RF controllers (`ID=BASS2`). |
| **`vaillant/15.basv3.csv`** | `15` (`BASV3`) | `sensoCOMFORT` RF (`VRC 720f/3`) | Twin definition of `15.bass3.csv` for Vaillant `sensoCOMFORT` `/3` RF controllers (`ID=BASV3`). |
| **`vaillant/15.basv2.csv`** | `15` (`BASV2`) | `sensoCOMFORT` RF (`VRC 720f/2`) | Twin definition of `15.bass3.csv` for Vaillant `sensoCOMFORT` `/2` RF controllers (`ID=BASV2`). |
| **`vaillant/15.ctlv2.csv`** | `15` (`CTLV2`) | `sensoCOMFORT` wired (`VRC 720/2`) | Full modern definition for wired Vaillant `sensoCOMFORT` controllers (`ID=CTLV2`, e.g. `HW=1104`). |
| **`vaillant/15.ctlv3.csv`** | `15` (`CTLV3`) | `sensoCOMFORT` wired (`VRC 720/3`) | Full modern definition for wired Vaillant `sensoCOMFORT` controllers (`ID=CTLV3`). |
| **`vaillant/15.ctls2.csv`** | `15` (`CTLS2`) | `MiPro Sense` wired (`SRC 720/2`) | Twin definition of `15.bass3.csv` for wired Saunier Duval `MiPro Sense` `/2` controllers (`ID=CTLS2`). |
| **`vaillant/15.ctls3.csv`** | `15` (`CTLS3`) | `MiPro Sense` wired (`SRC 720/3`) | Twin definition of `15.bass3.csv` for wired Saunier Duval `MiPro Sense` `/3` controllers (`ID=CTLS3`). |
| **`vaillant/26.vr_71.csv`** | `26` (`VR_71`) | `VR 71` / `FM5` / `RED-5` mixer module *(optional)* | Up to 11 NTC temperature probes (`S1`–`S11`), 2 PWM signal terminals (`S12`–`S13` duty cycle & connection status), 3 mixed circuits (`MC1`/`MC2`/`MC3`) target flow temperatures, mixer valve positions, circulation pumps, 12 relays, and active error register. |
| **`vaillant/52.vr_70.csv`** | `52` (`VR_70`) | `VR 70` / `FM3` / `RED-3` mixer module *(optional)* | Up to 6 NTC temperature probes (`S1`–`S6`), mixed circuit 1 & 2 (`MC1`/`MC2`) target flow temperatures, mixer valve positions, circulation pumps, and active error register. |
| **`vaillant/76.vwzio.csv`** | `76` (`VWZIO`) | Hydraulic module / tower (`HW=5103` & fallback) | 3-way diverter valve, secondary circuit status, SG Ready / EVU contacts, §14a EnWG LPC (`b5 31`), `b5 16` Wh counters, and `HW=5103`-verified `b5 1a` / `b5 09` backup heater diagnostics & active error registers. |
| **`vaillant/76.vwzio.HW0504.csv`** | `76` (`VWZIO` HW=0504) | Hydraulic module / tower (`HW=0504`) | Hardware-scoped profile matching upstream eBUSd naming for `HW=0504` units (R290 `/7.1`, `/8.1`, GeniaAir Max ES) with `HW=0504` `b5 09` backup heater & 3-way valve registers. |
| **`vaillant/76.vwz.csv`** | `76` (`VWZ00`) | Hydraulic module (`HW=5103` Split / `HA *-5 WSB`, `VWZ00`) | Dedicated Split hydraulic station definition for `ID=VWZ00` (e.g. Saunier Duval GeniaAir Split `HA 12-5 WSB` and Vaillant aroTHERM Split `VWZ00`), aligned with `76.vwzio.csv` while decoding `SecondaryCircuitStatus` byte 2 as `secondary_pump_status`. |
| **`vaillant/a2.big00.csv`** | `a2` (`BIG00`) | `uniSTOR exclusive` DHW cylinder *(optional)* | Passive/on-demand (`r;u`) top/bottom cylinder temperature sensors (`StorageTemps`, `b5 04 10`) and display energy level (`EnergyLevel`, `b5 09 29 0c 00`). Requires targeted `scan a2` after eBUSd startup/reload (automated by the integration when TCP + DHW cylinder option are enabled). |
| **`vaillant/04.netx3.csv`** | `04` | Wireless RF receiver | Reference room dial temperature and zone target setpoint. |
| **`vaillant/f6.netx2.csv`** | `f6` (`NETX2`) | `sensoNET VR 921` gateway *(optional)* | Passive interface definition for `VR 921` (`ID=NETX2`) gateways so `ebusd` loads `f6` cleanly without scan errors. |
| **`vaillant/f6.netx3.csv`** | `f6` (`NETX3`) | Wireless RF receiver / `VR 940f` (alt) | Passive reception of wireless thermostat RF broadcast frames. |

---

## Deployment

### Quick Install / Update (One-Liner)

Works both for a fresh eBUSd add-on/Linux setup and for updating existing CSVs (automatically backs up changed files and preserves any unrelated CSVs):

```bash
# Home Assistant eBUSd Add-on (run from Terminal & SSH / Studio Code Server):
curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh

# Standalone Linux / Docker (use -d <path> for custom Docker volumes):
curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sudo sh -s -- -d /etc/ebusd/en
```

Pass `--main` to fetch unreleased fixes from `main`, `--version v1.6.0` for a specific tag, `--reload` to reload `ebusd` live over TCP, `--dry-run` to preview changes, or `--help` for all options.

### 1. Home Assistant eBUSd Add-on (`b4d7ad18_ebusd`)

1. Copy `broadcast.csv` → `/app_configs/b4d7ad18_ebusd/ebusd-configuration/en/broadcast.csv` *(or `/addon_configs/b4d7ad18_ebusd/...` on older HA / Advanced SSH)*
   > **Important:** `broadcast.csv` **must** be placed in the root `en/` directory, **never** inside `en/vaillant/`.
2. Copy `vaillant/*.csv` → `/app_configs/b4d7ad18_ebusd/ebusd-configuration/en/vaillant/` *(or `/addon_configs/b4d7ad18_ebusd/...`)*
3. In the Add-on **Configuration** tab:
   - **Disable "Seed HA MQTT integration config (only needed once)"** toggle (`seed_mqtt_cfg: false`). This prevents eBUSd from loading the legacy `mqtt-hassio.cfg` filter which triggers bus collisions and floods Home Assistant with raw MQTT entities.
   - In **commandline_options**, add the following arguments (one per entry):
     ```text
     --mqttjson
     --configpath=/config/ebusd-configuration/en
     --scanconfig
     --accesslevel=*
     --mqtttopic=ebusd/%circuit/%name
     --mqttvar=filter-direction=r|u|^w
     ```
     > **Note:** Adding `--mqttjson` explicitly is mandatory when `seed_mqtt_cfg` is disabled.
4. Restart the eBUSd add-on to load the updated CSV definitions.

### 2. Standalone Linux / Docker `ebusd`

1. Copy `broadcast.csv` to `/etc/ebusd/en/broadcast.csv`.
2. Copy `vaillant/*.csv` to `/etc/ebusd/en/vaillant/`.
3. Restart the service: `sudo systemctl restart ebusd` (or `docker compose restart ebusd`).

---

## License & Attribution

For full licensing details and legal notices, see [`LICENSE.md`](LICENSE.md).

- **GPL-3.0 Licensed Files:** Baseline templates and message definitions derived or adapted from [john30/ebusd-configuration](https://github.com/john30/ebusd-configuration) (including `broadcast.csv`, `15.700.csv`, and `15.b7s.csv`) are licensed under the **GNU General Public License v3.0 (GPL-3.0)**, Copyright (c) John30 and eBUSd contributors.
- **Dual-Licensed Files (MIT & GPL-3.0):** Original reverse-engineered message definitions developed specifically for this project (`08.hmux0.csv`, `08.hmu.csv`, `08.hmu.HW5103.csv`, `15.720.csv`, `15.bass3.csv`, `15.bass2.csv`, `15.basv3.csv`, `15.basv2.csv`, `15.ctlv2.csv`, `15.ctlv3.csv`, `15.ctls2.csv`, `15.ctls3.csv`, `26.vr_71.csv`, `52.vr_70.csv`, `76.vwz.csv`, `76.vwzio.csv`, `76.vwzio.HW0504.csv`, `a2.big00.csv`, `04.netx3.csv`, `f6.netx2.csv`, `f6.netx3.csv`) are dual-licensed under both the **MIT License** and **GPL-3.0** to allow seamless upstream contributions to the eBUSd project.
- **Upstream Community Credits:** Several register fixes and hardware discoveries incorporated into these CSVs originate from contributors in [john30/ebusd-configuration](https://github.com/john30/ebusd-configuration), including [@lars077](https://github.com/lars077) ([`#707`](https://github.com/john30/ebusd-configuration/pull/707) display-verified `HMUX0`/`VWZIO HW=0504`/`CTLV3` registers & hardware cross-checks, [`#715`](https://github.com/john30/ebusd-configuration/pull/715) passive dated `b516` energy decoding), [@MarcelT87](https://github.com/MarcelT87) (`#754` `HMUStatusCode` & `#707` `VWZIO HW=5103` compatibility checks), [@vinc91600](https://github.com/vinc91600) (`#740` BCD `Errorhistory`), [@lsteelandt](https://github.com/lsteelandt) (`#619` original `B7S00` `MiPro R` alias), [@rf-dev-lab](https://github.com/rf-dev-lab) (`#693`/`#760` `15.700` `STR:*` & `B7S00` `15.b7s.csv`), [@vsychov](https://github.com/vsychov) (`#773` `HwcEnabled`), [@pdailis](https://github.com/pdailis) (`#745` `HW5103` `B509`/`B51A` diagnostics), [@moozaad](https://github.com/moozaad) (`#775` `RegisterAvailability`), [@joltcoke](https://github.com/joltcoke) (`#708` `broadcast/OutsideTempAvg` `b516/04`), [@meierchen006](https://github.com/meierchen006) (`#710` `HMU` `BuildingPumpConfigHeating` `05ff3316`), [@oliof](https://github.com/oliof) ([`#669`](https://github.com/john30/ebusd-configuration/pull/669) `current_limit_active` typo fix), [@Styx85](https://github.com/Styx85) & [@TobiaszJ](https://github.com/TobiaszJ) ([`#725`](https://github.com/john30/ebusd-configuration/issues/725) `a2.big00.csv` `uniSTOR exclusive` DHW cylinder `StorageTemps` & `EnergyLevel`, plus `HMU00 SW=0901` verification), [@MXH-1098](https://github.com/MXH-1098) (`VR 71`/`VR 70` `Mc*Operation` field order & `VWZIO` `SecondaryCircuitStatus` bit mapping), and [@ChristianForstner](https://github.com/ChristianForstner) (`HMUX0` `RunDataLowPressure`/`D.500`–`D.527`/`S.91`/`S.278`/`RunDataEnergyIntegral` `r9;u` & `VR 71` `S12`/`S13` PWM decoding).
