<p align="center">
  <img src="https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/custom_components/arotherm_genia_ebusd/brand/icon.png" alt="aroTHERM & GeniaAir (eBUS)" width="150">
</p>

# aroTHERM & GeniaAir (eBUS) - Integración para Home Assistant

[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg?style=for-the-badge)](https://github.com/hacs/default)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2024.12%2B-41BDF5.svg?style=for-the-badge)](https://www.home-assistant.io/)
[![IoT Class](https://img.shields.io/badge/IoT%20Class-local__push-00B050.svg?style=for-the-badge)](https://www.home-assistant.io/blog/2016/02/12/classifying-the-internet-of-things/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](https://github.com/R91g/arotherm-genia-ebusd/blob/main/LICENSE)
[![GitHub Sponsors](https://img.shields.io/badge/Sponsor-GitHub-EA4AAA.svg?style=for-the-badge&logo=githubsponsors&logoColor=white)](https://github.com/sponsors/R91g)
[![PayPal](https://img.shields.io/badge/Donar-PayPal-00457C.svg?style=for-the-badge&logo=paypal&logoColor=white)](https://paypal.me/RGomezTebar)

[🇬🇧 Read in English](README.md) | **🇪🇸 Español**

---

**aroTHERM & GeniaAir (eBUS)** (`arotherm_genia_ebusd`) es una integración personalizada de Home Assistant para bombas de calor aire-agua R290 de **Vaillant** y **Saunier Duval** gobernadas por reguladores `sensoCOMFORT` (`VRC 720`) / `MiPro Sense` (`SRC 720`) o `multiMATIC` (`VRC 700`) / `MiPro` / `MiPro R`. Se comunica con la instalación localmente a través de [ebusd](https://github.com/john30/ebusd) por MQTT, sin necesidad de cuenta ni pasarela cloud.

Las definiciones de registros que `ebusd` incluye por defecto son anteriores a estas placas R290 y no cubren la mayoría de sus mensajes, por lo que este proyecto aporta sus propios 24 archivos CSV para la unidad exterior (`08.hmux0` / `08.hmu` / `08.hmu.HW5103`), el regulador climático (`15.720` / `15.bass3` / `15.bass2` / `15.basv3` / `15.basv2` / `15.ctlv2` / `15.ctlv3` / `15.ctls2` / `15.ctls3` / `15.700` / `15.b7s`), el módulo hidráulico (`76.vwzio` / `76.vwzio.HW0504` / `76.vwz`), el módulo mezclador/expansión solar opcional (`52.vr_70` / `26.vr_71`), el depósito ACS eBUS opcional (`a2.big00`) y el receptor inalámbrico / pasarela (`04.netx3` / `f6.netx3` / `f6.netx2`). Sobre esa telemetría decodificada añade entidades tipadas agrupadas por dispositivo físico y control local: consignas, modos de funcionamiento, programaciones horarias, quick veto, modo vacaciones y diagnóstico del bus.

## Características

- Local push sobre la salida JSON MQTT de `ebusd`; sin entidades de autodescubrimiento de `ebusd` en Home Assistant.
- Escucha pasiva del bus combinada con las lecturas programadas del propio `ebusd` (`r1` para potencia eléctrica, `r2` para impulsión/retorno/caudal); la integración añade un sondeo `/get` de respaldo suave solo cuando no hay pasarela cloud oficial.
- Climatización multi-zona (Zonas 1–3, opcional y con cero tráfico extra en el bus para sistemas de 1 zona): calor / frío / apagado con presets (programado, manual continuo, eco, quick veto, ventilación intensiva, vacaciones), filtrado de valores centinela del firmware, gestión automática del calendario del doble bloqueo de refrigeración y prioridad del modo vacaciones sobre el frío.
- ACS con carga puntual (boost) que eleva temporalmente la consigna para sortear la histéresis de carga de fábrica, además de control semanal de día y hora antilegionella.
- Calendarios de programación semanal, sensores resumen y escritura de horarios de calefacción, refrigeración, ACS, circulación y modo silencioso (en `VRC 720` `b5 55`: hasta 12 franjas/día en calefacción, refrigeración y modo silencioso, hasta 3 franjas/día en ACS y circulación, resolución de 1 minuto en `BASS3`/`BASV3`/`CTLV3`/`CTLS3` y rejilla de 10 minutos en `720`/`CTLV2`/`CTLS2`/`BASS2`/`BASV2`; en `VRC 700` `b5 24`: hasta 3 franjas/día en pasos de 10 minutos con consignas globales en todos los programas incluidos circulación y modo silencioso), además de las acciones `read_time_program` / `write_time_program` para editarlos visualmente con **[citoki/ebusd-time-program](https://github.com/citoki/ebusd-time-program)** (`source: arotherm_genia_ebusd`).
- Quick veto nativo en calefacción, quick veto temporal persistente en refrigeración, refuerzo de ventilación intensiva (30 minutos) y programación de vacaciones con fecha y hora y sensores unificados de tiempo restante entre reinicios.
- Contadores de energía por modo con resolución de Wh, potencia térmica y COP/EER calculados, listos para el Panel de Energía.
- Soporte con preset nativo en **[Sturmi77/heatpump-hydraulic-card](https://github.com/Sturmi77/heatpump-hydraulic-card)** (`preset: arotherm_ebusd`) para mostrar automáticamente un diagrama hidráulico y frigorífico animado con COP en vivo, flujos de potencia y controles rápidos.
- **Alerta de salud del sistema** agregada (`system_health_alert`) que vigila fallos de placa (`Currenterror` / `HMUStatusCode`), límites de presión de agua y pérdida sostenida del bus eBUS (debounce de `90 s`), acompañada de blueprints oficiales en un clic.
- Diagnóstico TCP opcional de `ebusd` (`info` y verificación CSV `find`), avisos Repair automáticos de CSV ausentes o desactualizados, volcados anonimizados y acciones de lectura/escritura simbólica de registros.
- Interfaz en inglés, español, alemán, francés, italiano y portugués.

## Capturas

<p align="center">
  <img src="docs/images/screenshot_devices_es.png" alt="Dispositivos agrupados por hardware físico en Home Assistant" width="850"><br>
  <em>Dispositivos agrupados de forma nativa por hardware físico (Unidad Exterior, Interfaz Hidráulica, Regulador Climático y Termostato Inalámbrico opcional).</em>
</p>

<table>
  <tr>
    <td align="center" valign="top" width="52%">
      <img src="docs/images/screenshot_hydraulic_card.png" alt="Diagrama hidráulico animado con heatpump-hydraulic-card" width="420"><br>
      <em>Diagrama hidráulico animado y COP en vivo con <a href="https://github.com/Sturmi77/heatpump-hydraulic-card">heatpump-hydraulic-card</a> (<code>preset: arotherm_ebusd</code>).</em>
    </td>
    <td align="center" valign="top" width="48%">
      <img src="docs/images/screenshot_schedule_card_es.png" alt="Editor visual de programación semanal con ebusd-time-program-card" width="380"><br>
      <em>Editor visual de programación semanal con <a href="https://github.com/citoki/ebusd-time-program">ebusd-time-program-card</a> (<code>source: arotherm_genia_ebusd</code>).</em>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/images/screenshot_energy_dashboard_es.png" alt="Panel de Energía de Home Assistant con consumo por modo de la aerotermia" width="850"><br>
  <em>Panel de Energía de Home Assistant desglosando el consumo de la aerotermia por modo (Calefacción, ACS y Refrigeración) con contadores en resolución de Wh.</em>
</p>

## Hardware Compatible

La integración cubre las familias R290 Vaillant `aroTHERM plus` / `pro` y Saunier Duval `GeniaAir Max` (generaciones actuales `/7.1`, `/8.1` y anteriores `/6`), los módulos hidráulicos y torres `76.vwzio` (`VWZ MEH/MH`, `VWZ AI`, `uniTOWER`, `HPIM 7`, `GeniaSet`) con diagnóstico SG Ready / EVU, MA1/UV1 y LPC (§14a EnWG), los reguladores `VRC 720` / `SRC 720` (variantes Gen 1 `72000`, `/2` y `/3` cableadas e inalámbricas) y `multiMATIC VRC 700` / `MiPro` / `MiPro R` (`15.700` / `15.b7s`), los módulos mezcladores/expansión solar opcionales `52.vr_70` / `26.vr_71` (`VR 70` / `FM3` / `RED-3` y `VR 71` / `FM5` / `RED-5`), el depósito ACS eBUS opcional `a2.big00` (`uniSTOR exclusive`), y el termostato inalámbrico y la pasarela cloud opcionales.

Las tablas completas de modelos y el estado de validación de cada placa (cuáles están verificadas en el hardware del propio desarrollador y cuáles dependen de mapas de registros e informes de la comunidad) están en **[docs/hardware_es.md](docs/hardware_es.md)**.

## Inicio Rápido

[![Abrir en Home Assistant Marketplace / HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=R91g&repository=arotherm-genia-ebusd&category=integration)

1. **Despliega los archivos CSV de `ebusd`** desde [`ebusd-configuration/`](ebusd-configuration/) con el instalador/actualizador en 1 línea (`curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh`) o manualmente, y arranca `ebusd` con `--mqttjson`.
2. **Instala la integración** con el botón superior, o desde **Ajustes → Marketplace** (Home Assistant 2026.11+) / catálogo por defecto de **HACS** (versiones anteriores), o copia `custom_components/arotherm_genia_ebusd` manualmente, y reinicia Home Assistant.
3. **Añade la integración** en **Ajustes → Dispositivos y Servicios**, elige fabricante y modelos de hardware, y espera aproximadamente un minuto a la hidratación inicial.

La guía completa, con cableado, flags de arranque de `ebusd` y verificación inicial, está en **[docs/installation_es.md](docs/installation_es.md)**.

## Blueprints Oficiales de Automatización

Importa automatizaciones listas para usar en Home Assistant con un clic:

| Blueprint | Función | Importar |
| :--- | :--- | :--- |
| [Alertas de Salud y Averías](blueprints/automation/system_health_alerts.yaml) | Notifica ante fallos activos (`Currenterror` / `HMUStatusCode`), presión de agua baja/alta, pérdida de eBUS o mantenimiento pendiente | [![Importar Blueprint en Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FR91g%2Farotherm-genia-ebusd%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsystem_health_alerts.yaml) |
| [Boost de ACS con Excedentes Solares](blueprints/automation/pv_surplus_dhw_boost.yaml) | Lanza `force_dhw_boost` automáticamente cuando hay excedente fotovoltaico sostenido | [![Importar Blueprint en Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FR91g%2Farotherm-genia-ebusd%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fpv_surplus_dhw_boost.yaml) |
| [Actualizador Automático de CSV de eBUSd](blueprints/automation/ebusd_csv_auto_update.yaml) | Ejecuta `shell_command.update_ebusd_csvs` tras cada actualización de HACS y notifica el resultado del script (requiere `shell_command` de [Instalación Opción C](docs/installation_es.md#opción-c-opcional-actualización-automática-de-csv-tras-cada-actualización-de-hacs-shell_command)) | [![Importar Blueprint en Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FR91g%2Farotherm-genia-ebusd%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Febusd_csv_auto_update.yaml) |
| [Watchdog y Auto-Recuperación del Bus eBUS](blueprints/automation/ebus_watchdog_recovery.yaml) | Vigila **`Estado de salud del bus eBUS`** (`tx_degraded`, `rx_stalled`, `no_signal`, `daemon_offline`) y ejecuta una recuperación escalonada con *cooldown*: acción opcional de reinicio del adaptador ([ejemplo `rest_command`](docs/installation_es.md#6-opcional-blueprint-de-watchdog-y-auto-recuperación-del-bus-ebus)) y `hassio.addon_restart` si sigue degradado | [![Importar Blueprint en Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FR91g%2Farotherm-genia-ebusd%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Febus_watchdog_recovery.yaml) |

## Documentación

| Documento | Contenido |
| :--- | :--- |
| [Hardware Compatible](docs/hardware_es.md) ([EN](docs/hardware.md)) | Tablas completas de modelos y estado de validación por placa |
| [Instalación](docs/installation_es.md) ([EN](docs/installation.md)) | Requisitos, cableado, despliegue de CSV en ebusd, instalación HACS/manual, verificación inicial |
| [Configuración](docs/configuration_es.md) ([EN](docs/configuration.md)) | Reconfiguración, opciones en caliente, uso diario, Panel de Energía |
| [Entidades y Sondeo](docs/entities_es.md) ([EN](docs/entities.md)) | Catálogo completo de entidades por dispositivo, arquitectura de sondeo y entidades deshabilitadas |
| [Acciones (Servicios)](docs/services_es.md) ([EN](docs/services.md)) | Todas las acciones `arotherm_genia_ebusd.*` con parámetros y ejemplos YAML |
| [Solución de Problemas y FAQ](docs/troubleshooting_es.md) ([EN](docs/troubleshooting.md)) | Diagnósticos, preguntas frecuentes, cómo reportar un issue |
| [Referencia Técnica](docs/technical_reference_es.md) ([EN](docs/technical_reference.md)) | Protocolo eBUS obtenido por ingeniería inversa: tramas, registros, temporizadores, bloqueos |
| [Changelog](CHANGELOG.md) | Historial de versiones |

## Desarrollo y Pruebas

El repositorio incluye una suite de tests unitarios offline (sin necesidad de un Home Assistant en ejecución) y workflows de GitHub Actions para Hassfest, validación HACS, Ruff y Pyright:

```bash
python -m unittest discover tests -v
ruff check .
ruff format --check .
```

## Agradecimientos

- **[john30/ebusd](https://github.com/john30/ebusd) y [ebusd-configuration](https://github.com/john30/ebusd-configuration):** el demonio eBUS, las especificaciones del protocolo y la base de datos comunitaria de registros que hacen posible la comunicación local.
- **[signalkraft/ebusd-vaillant-component](https://github.com/signalkraft/ebusd-vaillant-component):** inspiración para los servicios de volcado de diagnóstico y grabación de topics en vivo.
- **[MarkBovee/vaillant-ebus](https://github.com/MarkBovee/vaillant-ebus):** exploración de registros de reguladores Vaillant y capturas reales de la comunidad.
- **[citoki/ebusd-time-program](https://github.com/citoki/ebusd-time-program):** tarjeta Lovelace complementaria para la edición visual de la programación semanal (`source: arotherm_genia_ebusd`).
- **[Sturmi77/heatpump-hydraulic-card](https://github.com/Sturmi77/heatpump-hydraulic-card):** tarjeta Lovelace complementaria de diagrama hidráulico con preset nativo autodetectado (`preset: arotherm_ebusd`).

## Apoya Este Proyecto

Esta integración y sus definiciones CSV para `ebusd` son totalmente gratuitas y de código abierto. Si te resultan útiles para controlar tu bomba de calor Vaillant o Saunier Duval en local desde Home Assistant y te apetece invitarme a un café o apoyar el mantenimiento y la investigación del protocolo:

[![Patrocinar en GitHub](https://img.shields.io/badge/Patrocinar-GitHub%20Sponsors-EA4AAA.svg?style=for-the-badge&logo=githubsponsors&logoColor=white)](https://github.com/sponsors/R91g)
[![Donar con PayPal](https://img.shields.io/badge/Donar-PayPal-00457C.svg?style=for-the-badge&logo=paypal&logoColor=white)](https://paypal.me/RGomezTebar)

## Licencia y Aviso Legal

Distribuido bajo la **[Licencia MIT](LICENSE)** - Copyright (c) 2026 [@R91g](https://github.com/R91g).

Este es un proyecto comunitario de código abierto independiente, no afiliado, respaldado ni soportado por **Vaillant GmbH** o **Saunier Duval**. Úsalo bajo tu propia responsabilidad; modifica los parámetros hidráulicos o de bivalencia de nivel instalador solo si comprendes el diseño de tu sistema de calefacción.
