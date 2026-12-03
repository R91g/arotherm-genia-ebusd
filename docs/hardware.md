# Supported Hardware

**🇬🇧 English** | [🇪🇸 Versión en Español](hardware_es.md)

Vaillant and Saunier Duval aerothermal heat pumps share the same eBUS electronic boards and register maps. During setup (or later via **Reconfigure**) you select the manufacturer so device names and model labels match your installation.

## Validation Status

The developer's reference installation is a `15.bass3` controller with an `08.hmux0` outdoor unit, `76.vwzio` hydraulic module and `04.netx3` / `f6.netx3` wireless receiver; those CSV definitions are exercised daily on that live hardware. The remaining boards (`15.bass2`, `15.basv3`, `15.basv2`, `15.ctlv2`, `15.ctlv3`, `15.ctls2`, `15.ctls3`, `08.hmu`, `08.hmu.HW5103`, `76.vwzio.HW0504`, `52.vr_70`, `f6.netx2`) are supported from their register maps and from community tester reports, and their definitions track the reference ones register by register. If you run any of these variants and something does not decode correctly, please open an issue with an anonymized [`dump_mqtt_values`](services.md#8-arotherm_genia_ebusddump_mqtt_values) capture.

## Outdoor Units - Heat Pumps (`08.hmux0` / `08.hmu` / `08.hmu.HW5103`)

| Series / Generation | Vaillant Models | Saunier Duval Models |
| :--- | :--- | :--- |
| **`aroTHERM plus ES` (`/7.1 A`) / `GeniaAir Max ES`** | `aroTHERM plus ES VWL 55/7.1 A 230V`<br>`aroTHERM plus ES VWL 85/7.1 A 230V`<br>`aroTHERM plus ES VWL 125/7.1 A 230V`<br>`aroTHERM plus ES VWL 125/7.1 A 400V`<br>`aroTHERM plus ES VWL 155/7.1 A 230V`<br>`aroTHERM plus ES VWL 155/7.1 A 400V` | `GeniaAir Max ES 5`<br>`GeniaAir Max ES 8`<br>`GeniaAir Max ES 12`<br>`GeniaAir Max ES 15`<br>`GeniaAir Iso ES` |
| **`aroTHERM pro` (`/7.1 A`)** | `aroTHERM pro VWL 35/7.1 A 230V`<br>`aroTHERM pro VWL 55/7.1 A 230V`<br>`aroTHERM pro VWL 75/7.1 A 230V`<br>`aroTHERM pro VWL 85/7.1 A 230V`<br>`aroTHERM pro VWL 125/7.1 A 230V`<br>`aroTHERM pro VWL 125/7.1 A 400V`<br>`aroTHERM pro VWL 155/7.1 A 230V`<br>`aroTHERM pro VWL 155/7.1 A 400V` | — |
| **`aroTHERM plus` (`/8.1 A`)** | `aroTHERM plus VWL 35/8.1 A 230V`<br>`aroTHERM plus VWL 55/8.1 A 230V`<br>`aroTHERM plus VWL 75/8.1 A 230V`<br>`aroTHERM plus VWL 105/8.1 A 230V`<br>`aroTHERM plus VWL 105/8.1 A 400V`<br>`aroTHERM plus VWL 125/8.1 A 230V`<br>`aroTHERM plus VWL 125/8.1 A 400V` | — |
| **`aroTHERM plus` (`/6 A`) / `GeniaAir Max`** | `aroTHERM plus VWL 35/6 A 230V`<br>`aroTHERM plus VWL 55/6 A 230V`<br>`aroTHERM plus VWL 75/6 A 230V`<br>`aroTHERM plus VWL 105/6 A 230V`<br>`aroTHERM plus VWL 125/6 A 230V`<br>`aroTHERM plus VWL 125/6 A` | `GeniaAir Max 4`<br>`GeniaAir Max 6`<br>`GeniaAir Max 8`<br>`GeniaAir Max 11`<br>`GeniaAir Max 15` |

## Indoor Hydraulic Modules, Interfaces & Towers (`76.vwzio` / `76.vwzio.HW0504`)

| Component Type | Vaillant Models | Saunier Duval Models |
| :--- | :--- | :--- |
| **Wall Hydraulic Module (with backup heater)** | `VWZ MEH 97/7`<br>`VWZ MEH 97/6` | `HPIM 7 230V`<br>`Hydraulic Module HE 9-7 W` |
| **Wall Hydraulic Module / Appliance Interface** | `VWZ MH 97/7`<br>`VWZ AI 7/230V` | `HPIM 7 230V` |
| **All-in-One Hydraulic Tower (Integrated DHW)** | `uniTOWER VIH QW 190/7`<br>`uniTOWER VIH QW 190/6` | `GeniaSet FEW/FIW 200-7` |

## System Controllers & Optional Accessories

| Component Role | Vaillant Models | Saunier Duval Models | eBUS Address |
| :--- | :--- | :--- | :---: |
| **System Climate Controller (Required)** | `sensoCOMFORT VRC 720` (`720/2`, `720/3`) | `MiPro Sense SRC 720` (`720/2`, `720/3`) | `15` (`BASS3` / `BASS2` / `BASV3` / `BASV2` / `CTLV3` / `CTLV2` / `CTLS3` / `CTLS2`) |
| **Mixer / Solar Expansion Module (Optional)** | `VR 70` *(auto-detected via eBUSd TCP or toggle in Setup/Reconfigure)* | `RED-3` *(auto-detected via eBUSd TCP or toggle in Setup/Reconfigure)* | `52` (`VR_70`) |
| **Wireless Room Thermostat / RF Receiver (Optional)** | `sensoCOMFORT RF VRC 720f` (`NETX3` / `NETX2`) | `MiPro Sense RF SRC 720f` (`NETX3` / `NETX2`) | `04` / `f6` |
| **Official Cloud Gateway (Optional)** | `myVAILLANT connect VR 940f` / `sensoNET VR 921` | `MiGo Link SR 940f` | Master `f1` |

## Cloud Gateway Coexistence

An official gateway (`myVAILLANT connect` / `MiGo Link`) is **not required**. The integration combines passive listening with the scheduled reads that `ebusd` itself performs for the outdoor CSV registers marked `r1` (`RunDataElectricPowerConsumption`, with `PowerStatus` as fallback) and `r2` (`RunDataFlowTemp`, `RunDataReturnTemp`, `RunDataFlowRate`). On top of that: if a gateway is installed, the integration passively captures the telemetry it generates; if none is installed, disable the gateway toggle during setup and the integration adds a gentle fallback `/get` polling loop for core registers at a configurable interval (default `300 s`).

