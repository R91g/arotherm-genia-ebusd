<p align="center">
  <img src="https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/custom_components/arotherm_genia_ebusd/brand/icon.png" alt="aroTHERM & GeniaAir (eBUS)" width="150">
</p>

# aroTHERM & GeniaAir (eBUS) - Home Assistant Integration

[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg?style=for-the-badge)](https://github.com/hacs/default)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2024.12%2B-41BDF5.svg?style=for-the-badge)](https://www.home-assistant.io/)
[![IoT Class](https://img.shields.io/badge/IoT%20Class-local__push-00B050.svg?style=for-the-badge)](https://www.home-assistant.io/blog/2016/02/12/classifying-the-internet-of-things/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](https://github.com/R91g/arotherm-genia-ebusd/blob/main/LICENSE)
[![GitHub Sponsors](https://img.shields.io/badge/Sponsor-GitHub-EA4AAA.svg?style=for-the-badge&logo=githubsponsors&logoColor=white)](https://github.com/sponsors/R91g)
[![PayPal](https://img.shields.io/badge/Donate-PayPal-00457C.svg?style=for-the-badge&logo=paypal&logoColor=white)](https://paypal.me/RGomezTebar)

**🇬🇧 English** | [🇪🇸 Leer en Español](README_es.md)

---

**aroTHERM & GeniaAir (eBUS)** (`arotherm_genia_ebusd`) is a Home Assistant custom integration for **Vaillant** and **Saunier Duval** R290 air-to-water heat pumps managed by `sensoCOMFORT` (`VRC 720`) / `MiPro Sense` (`SRC 720`) or `multiMATIC` (`VRC 700`) / `MiPro` / `MiPro R` system controllers. It communicates with the heating system locally through [ebusd](https://github.com/john30/ebusd) over MQTT; no cloud account is required.

ebusd's default register definitions predate these R290 heat pump boards and do not cover most of their messages, so this project ships its own 24 CSV definitions for the outdoor unit (`08.hmux0` / `08.hmu` / `08.hmu.HW5103`), climate controller (`15.720` / `15.bass3` / `15.bass2` / `15.basv3` / `15.basv2` / `15.ctlv2` / `15.ctlv3` / `15.ctls2` / `15.ctls3` / `15.700` / `15.b7s`), hydraulic module (`76.vwzio` / `76.vwzio.HW0504` / `76.vwz`), optional mixer/solar expansion module (`52.vr_70` / `26.vr_71`), optional eBUS DHW cylinder (`a2.big00`), and wireless receiver / gateway (`04.netx3` / `f6.netx3` / `f6.netx2`). On top of that decoded telemetry it adds typed entities grouped by physical device and local control: setpoints, operating modes, weekly schedules, quick veto, holiday mode and bus diagnostics.

## Features

- Local push over ebusd's MQTT JSON output; no ebusd MQTT auto-discovery entities in Home Assistant.
- Passive bus listening combined with ebusd's scheduled reads (`r1` for electric power, `r2` for core flow/return/flow rate); the integration adds a gentle fallback polling loop only when no official cloud gateway is present.
- Multi-zone climate control (Zones 1–3, opt-in with zero extra bus traffic for single-zone setups): heat / cool / off with presets (scheduled, continuous manual, eco, quick veto, intensive ventilation, holiday), firmware sentinel filtering, automatic cooling double-lock calendar handling and holiday priority over cooling.
- Domestic hot water with one-time boost that temporarily raises the setpoint to work around the factory charging hysteresis, plus weekly anti-legionella day/time control.
- Weekly schedule calendars, summary sensors and writing for heating, cooling, DHW, circulation and silent mode (on `VRC 720` `b5 55`: up to 12 slots/day for heating, cooling and silent mode, up to 3 slots/day for DHW and circulation, 1-minute resolution on `BASS3`/`BASV3`/`CTLV3`/`CTLS3` and 10-minute grid on `720`/`CTLV2`/`CTLS2`/`BASS2`/`BASV2`; on `VRC 700` `b5 24`: up to 3 slots/day in 10-minute steps with global setpoints across all programs including circulation and silent mode), plus `read_time_program` / `write_time_program` actions for visual schedule editing with **[citoki/ebusd-time-program](https://github.com/citoki/ebusd-time-program)** (`source: arotherm_genia_ebusd`).
- Native heating quick veto, persistent timed cooling quick veto, 30-minute intensive ventilation boost, and full date/time holiday scheduling with unified remaining-duration sensors across restarts.
- Wh-resolution energy counters per mode, computed thermal power and COP/EER, ready for the Energy Dashboard.
- Built-in preset support in **[Sturmi77/heatpump-hydraulic-card](https://github.com/Sturmi77/heatpump-hydraulic-card)** (`preset: arotherm_ebusd`) for an auto-detected animated hydraulic and refrigerant-circuit diagram with live COP, power flows and quick controls.
- Aggregated **System Health Alert** (`system_health_alert`) monitoring board faults (`Currenterror` / `HMUStatusCode`), water pressure bounds, and sustained eBUS loss (`90 s` debounce), paired with one-click automation blueprints.
- Optional ebusd TCP diagnostics (`info` and CSV `find` verification), automatic outdated/missing-CSV Repairs, anonymized dumps and symbolic register read/write actions.
- UI in English, Spanish, German, French, Italian and Portuguese.

## Screenshots

<p align="center">
  <img src="docs/images/screenshot_devices.png" alt="Devices grouped by physical hardware in Home Assistant" width="850"><br>
  <em>Devices grouped cleanly by physical hardware (Outdoor Unit, Hydraulic Interface, Climate Controller, and optional Wireless Thermostat).</em>
</p>

<table>
  <tr>
    <td align="center" valign="top" width="52%">
      <img src="docs/images/screenshot_hydraulic_card.png" alt="Animated hydraulic diagram with heatpump-hydraulic-card" width="420"><br>
      <em>Live animated hydraulic diagram &amp; COP using <a href="https://github.com/Sturmi77/heatpump-hydraulic-card">heatpump-hydraulic-card</a> (<code>preset: arotherm_ebusd</code>).</em>
    </td>
    <td align="center" valign="top" width="48%">
      <img src="docs/images/screenshot_schedule_card_es.png" alt="Visual weekly schedule editor with ebusd-time-program-card" width="380"><br>
      <em>Visual weekly schedule editor using <a href="https://github.com/citoki/ebusd-time-program">ebusd-time-program-card</a> (<code>source: arotherm_genia_ebusd</code>).</em>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/images/screenshot_energy_dashboard_es.png" alt="Home Assistant Energy Dashboard per-mode heat pump consumption" width="850"><br>
  <em>Home Assistant Energy Dashboard tracking per-mode heat pump consumption (Heating, DHW, and Cooling) with Wh-resolution counters.</em>
</p>

## Supported Hardware

The integration covers the Vaillant `aroTHERM plus` / `pro` & Saunier Duval `GeniaAir Max` R290 families (current `/7.1`, `/8.1` and previous `/6` generations), the `76.vwzio` hydraulic modules and towers (`VWZ MEH/MH`, `VWZ AI`, `uniTOWER`, `HPIM 7`, `GeniaSet`) including SG Ready / EVU, MA1/UV1, and §14a EnWG LPC diagnostics, the `VRC 720` / `SRC 720` system controllers (Gen 1 `72000`, `/2` and `/3` wired & RF variants) and `multiMATIC VRC 700` / `MiPro` / `MiPro R` (`15.700` / `15.b7s`), the optional `52.vr_70` / `26.vr_71` mixer/solar expansion modules (`VR 70` / `FM3` / `RED-3` and `VR 71` / `FM5` / `RED-5`), the optional `a2.big00` eBUS DHW cylinder (`uniSTOR exclusive`), and the optional wireless room thermostat and cloud gateway.

The full model tables and the per-board validation status (which boards are verified on the developer's own hardware and which rely on register maps and community reports) are in **[docs/hardware.md](docs/hardware.md)**.

## Quick Start

[![Open in Home Assistant Marketplace / HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=R91g&repository=arotherm-genia-ebusd&category=integration)

1. **Deploy the ebusd CSV files** from [`ebusd-configuration/`](ebusd-configuration/) using the one-line installer/updater (`curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh`) or manually, and start ebusd with `--mqttjson`.
2. **Install the integration** using the button above, or from **Settings → Marketplace** (Home Assistant 2026.11+) / **HACS** default catalog (older versions), or copy `custom_components/arotherm_genia_ebusd` manually, and restart Home Assistant.
3. **Add the integration** under **Settings → Devices & Services**, pick your manufacturer and hardware models, and wait about a minute for initial hydration.

The full guide, including wiring, ebusd startup flags and first-run verification, is in **[docs/installation.md](docs/installation.md)**.

## Official Automation Blueprints

Import ready-to-use Home Assistant automations in one click:

| Blueprint | Purpose | Import |
| :--- | :--- | :--- |
| [System Health & Fault Alerts](blueprints/automation/system_health_alerts.yaml) | Notifies on active faults (`Currenterror` / `HMUStatusCode`), low/high water pressure, eBUS loss, or maintenance due | [![Open your Home Assistant instance and show the blueprint import dialog with a specific blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FR91g%2Farotherm-genia-ebusd%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsystem_health_alerts.yaml) |
| [PV Solar Surplus DHW Boost](blueprints/automation/pv_surplus_dhw_boost.yaml) | Triggers `force_dhw_boost` automatically when sustained solar export surplus is available | [![Open your Home Assistant instance and show the blueprint import dialog with a specific blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FR91g%2Farotherm-genia-ebusd%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fpv_surplus_dhw_boost.yaml) |
| [Automatic eBUSd CSV Updater](blueprints/automation/ebusd_csv_auto_update.yaml) | Runs `shell_command.update_ebusd_csvs` after each HACS integration update and notifies with the script output (requires `shell_command` from [Installation Option C](docs/installation.md#option-c-optional-automatic-csv-updates-after-each-hacs-update-shell_command)) | [![Open your Home Assistant instance and show the blueprint import dialog with a specific blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FR91g%2Farotherm-genia-ebusd%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Febusd_csv_auto_update.yaml) |
| [eBUS Bus Watchdog & Auto-Recovery](blueprints/automation/ebus_watchdog_recovery.yaml) | Monitors **`eBUS Bus Health`** (`tx_degraded`, `rx_stalled`, `no_signal`, `daemon_offline`) and runs a cooldown-guarded recovery sequence: optional adapter reboot action ([`rest_command` example](docs/installation.md#6-optional-ebus-bus-watchdog--auto-recovery-blueprint)) followed by `hassio.addon_restart` if needed | [![Open your Home Assistant instance and show the blueprint import dialog with a specific blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FR91g%2Farotherm-genia-ebusd%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Febus_watchdog_recovery.yaml) |

## Documentation

| Document | Contents |
| :--- | :--- |
| [Supported Hardware](docs/hardware.md) ([ES](docs/hardware_es.md)) | Full model tables and per-board validation status |
| [Installation](docs/installation.md) ([ES](docs/installation_es.md)) | Prerequisites, wiring, ebusd CSV deployment, HACS/manual install, first-run checks |
| [Configuration](docs/configuration.md) ([ES](docs/configuration_es.md)) | Reconfiguration, runtime options, everyday use, Energy Dashboard setup |
| [Entities & Polling](docs/entities.md) ([ES](docs/entities_es.md)) | Full entity catalog by device, polling architecture, and disabled-by-default entities |
| [Actions (Services)](docs/services.md) ([ES](docs/services_es.md)) | All `arotherm_genia_ebusd.*` actions with parameters and YAML examples |
| [Troubleshooting & FAQ](docs/troubleshooting.md) ([ES](docs/troubleshooting_es.md)) | Diagnostics, common questions, how to report an issue |
| [Technical Reference](docs/technical_reference.md) ([ES](docs/technical_reference_es.md)) | Reverse-engineered eBUS protocol: frames, registers, timers, locks |
| [Changelog](CHANGELOG.md) | Release history |

## Development & Testing

The repository includes an offline unit test suite (no live Home Assistant required) and GitHub Actions workflows for Hassfest, HACS validation, Ruff and Pyright:

```bash
python -m unittest discover tests -v
ruff check .
ruff format --check .
```

## Acknowledgements

- **[john30/ebusd](https://github.com/john30/ebusd) & [ebusd-configuration](https://github.com/john30/ebusd-configuration):** the eBUS daemon, protocol specifications and community register database that make local communication possible.
- **[signalkraft/ebusd-vaillant-component](https://github.com/signalkraft/ebusd-vaillant-component):** inspiration for the diagnostic dump and live topic recording services.
- **[MarkBovee/vaillant-ebus](https://github.com/MarkBovee/vaillant-ebus):** exploration of Vaillant controller registers and real-world capture fixtures.
- **[citoki/ebusd-time-program](https://github.com/citoki/ebusd-time-program):** companion Lovelace card for visual weekly schedule editing (`source: arotherm_genia_ebusd`).
- **[Sturmi77/heatpump-hydraulic-card](https://github.com/Sturmi77/heatpump-hydraulic-card):** companion Lovelace hydraulic diagram card with native auto-detected preset (`preset: arotherm_ebusd`).

## Support This Project

This integration and its eBUSd CSV definitions are completely free and open-source. If they help you run your Vaillant or Saunier Duval heat pump locally in Home Assistant and you'd like to buy me a coffee or support ongoing maintenance and protocol research:

[![Sponsor on GitHub](https://img.shields.io/badge/Sponsor-GitHub%20Sponsors-EA4AAA.svg?style=for-the-badge&logo=githubsponsors&logoColor=white)](https://github.com/sponsors/R91g)
[![Donate via PayPal](https://img.shields.io/badge/Donate-PayPal-00457C.svg?style=for-the-badge&logo=paypal&logoColor=white)](https://paypal.me/RGomezTebar)

## License & Disclaimer

Distributed under the **[MIT License](LICENSE)** - Copyright (c) 2026 [@R91g](https://github.com/R91g).

This is an independent open-source community project, not affiliated with, endorsed by, or supported by **Vaillant GmbH** or **Saunier Duval**. Use at your own responsibility; only modify installer-level hydraulic or bivalence parameters if you understand your heating system design.
