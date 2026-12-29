# Configuración y Opciones en Caliente

[🇬🇧 Read in English](configuration.md) | **🇪🇸 Español**

---

## Reconfigurar Hardware, Marca o eBUSd TCP

Para cambiar el modelo de bomba de calor, cambiar las etiquetas de marca, seleccionar la familia de regulador climático (`sensoCOMFORT VRC 720 / MiPro Sense` frente a `multiMATIC VRC 700 / MiPro / MiPro R`), configurar el número de circuitos de calefacción (`1`–`3`), seleccionar el módulo mezclador opcional (`VR 70 / FM3 / RED-3` o `VR 71 / FM5 / RED-5`), activar/desactivar el depósito ACS con eBUS (`uniSTOR exclusive / BIG00`), el termostato inalámbrico o la pasarela cloud, o ajustar la conexión opcional eBUSd TCP tras la instalación:

- Ve a **Ajustes → Dispositivos y Servicios → aroTHERM & GeniaAir (eBUS)**, abre el **menú de tres puntos (`⋮`)** de la entrada y selecciona **Reconfigurar**.
- El asistente recorre el fabricante, los modelos de hardware y familia de regulador (pre-detectando `VRC 700` vía `scan.15` / `15.700.csv`, circuitos activos vía `Hc2CircuitType`/`Hc3CircuitType` y módulos mezcladores vía `scan.52`/`scan.26` cuando eBUSd TCP es accesible) y el paso opcional de eBUSd TCP (autodetectando el add-on o demonio local si no estaba configurado y respetando hosts personalizados). También puedes cambiar eBUSd TCP en cualquier momento desde **Configurar**.
- Los títulos de los dispositivos y las especificaciones se actualizan preservando todos los IDs de entidad y las estadísticas históricas (deshabilitando de forma reversible las entidades exclusivas de la familia inactiva al cambiar `VRC 720 ↔ VRC 700` sin tocar nunca entidades deshabilitadas manualmente por el usuario, y limpiando automáticamente entidades/dispositivos de Zona 2/3 o mezclador si reduces la configuración). Los `unique_id` de las entidades son neutros respecto a la marca (`{entry_id}_{circuit}_{message}_{field}`), así que cambiar de fabricante o modelos nunca deja entidades huérfanas ni rompe el histórico de energía.

## Opciones en Caliente (`Configurar`)

Pulsa **Configurar** en la tarjeta de la integración para ajustar el comportamiento sin reiniciar Home Assistant:

| Opción | Por defecto | Rango | Descripción |
| :--- | :---: | :---: | :--- |
| **Activar ACS Boost Forzado Inteligente** (`force_dhw_boost`) | `True` | On / Off | Eleva dinámicamente `HwcTempDesired` a `T_actual + Histéresis + 1,5 °C` cuando `ΔT < Histéresis` durante un boost de ACS puntual, restaurando la consigna original al terminar. |
| **Abrir Bloqueo 1 de Refrigeración automáticamente** (`auto_cooling_lock_bypass`) | `True` | On / Off | *(Solo `VRC 720` / `MiPro Sense`; oculto en `VRC 700`)* Establece `CoolingStartDate = 01;01;26` y `CoolingEndDate = 01;01;99` al pasar Zona 1 a refrigeración (`Cool`), y bloquea de nuevo a `01;01;19` en calefacción o apagado. |
| **Intervalo de sondeo `/get` de respaldo** (`fallback_poll_interval`) | `300 s` | `60` - `3600 s` | Intervalo del sondeo activo suave cuando no hay pasarela cloud (`f1`), o del sondeo suplementario exterior/hidráulico si está activa `poll_outdoor_stats_with_gateway`. |
| **Sondear estadísticas y refrigerante con pasarela en nube** (`poll_outdoor_stats_with_gateway`) | `False` | On / Off | Sondeo suplementario opt-in para instalaciones cuya pasarela en nube (p. ej. `VR 940f` / `sensoNET`) no refresca registros exteriores `b5 09`/`b5 16` (ventilador, temperaturas frigoríficas, contadores Wh para COP histórico, arranques/horas, EEV). Sondea solo los `r;u` exteriores/hidráulicos ausentes sin duplicar `r1`/`r2`/`r9` de `ebusd` ni horarios del regulador. |
| **Activar Diagnóstico TCP de eBUSd** (`enable_ebusd_tcp`) | `False` | On / Off | Habilita consultas TCP asíncronas directas a `ebusd` (`ebusctl`, puerto `8888`) para métricas físicas del bus, estado del escaneo, verificación de CSV (`find`), avisos de CSV ausentes y botones de control del demonio. |
| **Host TCP de eBUSd** (`ebusd_tcp_host`) | `127.0.0.1` | Hostname / IP | Equipo donde se ejecuta `ebusd` (p. ej. `127.0.0.1`, `b4d7ad18-ebusd`, `2ad9b828-ebusd` o `ebusd`). |
| **Puerto TCP de eBUSd** (`ebusd_tcp_port`) | `8888` | `1` - `65535` | Puerto TCP donde `ebusd` acepta comandos. |
| **Activar Comando HEX Directo** (`enable_send_hex`) | `False` | On / Off | Opt-in de seguridad que desbloquea la acción de diagnóstico `send_hex_command`. Desactivado por defecto; ver la [referencia de acciones](services_es.md#10-arotherm_genia_ebusdsend_hex_command). |
| **Activar Calendarios de Programación Semanal** (`enable_schedule_calendars`) | `True` | On / Off | Expone entidades `calendar` de solo lectura que proyectan los horarios semanales del regulador (Calefacción Zona 1, ACS y Refrigeración activados por defecto; Recirculación y Modo Silencioso ocultos por defecto). |

## Uso Diario

> **Nota sobre los IDs de entidad:** Home Assistant antepone el nombre del dispositivo o regulador configurado al `entity_id` y lo genera en el idioma de tu interfaz (por ejemplo, `climate.mipro_sense_src_720_climatizacion_zona_1`). A continuación se indican los nombres visibles de cada entidad y su sufijo de clave interna.

- **Climatización Zonas 1–3** (`zone_1_climate`, más `zone_2_climate` / `zone_3_climate` cuando `heating_circuits` es `2` o `3`): modos **Apagado / Calefacción / Refrigeración** y presets **Programado (Confort)**, **Manual continuo**, **Eco (Reducción nocturna)**, **Anulación rápida (Quick Veto)**, **Ventilación intensiva** (Zona 1) y **Ausente / Vacaciones**. Cambiar la temperatura objetivo escribe en la consigna del modo activo; con la refrigeración en modo programado dispara un quick veto temporal persistente (ver [`quick_veto`](services_es.md#6-arotherm_genia_ebusdquick_veto)). El atributo `active_preset_remaining` muestra la cuenta atrás formateada cuando están activos **Quick Veto**, **Ventilación intensiva** o **Vacaciones** con fecha fin.
- **Agua Caliente Sanitaria** (`water_heater`): modos **Apagado**, **Programación horaria**, **Continuo (24h)** y **Boost**. El boost también se inicia desde **ACS Puntual (Boost)** o con la acción [`force_dhw_boost`](services_es.md#2-arotherm_genia_ebusdforce_dhw_boost).
- **Modo Vacaciones / Ausencia:** el interruptor **Modo Ausencia** con sus entidades `datetime` de **Fecha y hora de inicio / fin de ausencia**, o la acción [`set_holiday_mode`](services_es.md#4-arotherm_genia_ebusdset_holiday_mode).
- **Ventilación Intensiva (`VentilationBoost`):** activa el interruptor **Ventilación intensiva (30 min)** (`ventilation_boost_switch`), selecciona el preset **Ventilación intensiva** (`ventilation`) en **Climatización Zona 1** o llama a [`start_ventilation_boost`](services_es.md#13-arotherm_genia_ebusdstart_ventilation_boost) / [`cancel_ventilation_boost`](services_es.md#14-arotherm_genia_ebusdcancel_ventilation_boost). Pausa la calefacción durante **30 minutos** (manteniendo activas la protección antihielo, el ACS y la circulación) y reanuda automáticamente el modo anterior al expirar los 30 minutos o al cancelarla manualmente.
- **Programaciones horarias:** los **5 sensores resumen de programación semanal** y las **entidades de calendario de solo lectura** (`heating`, `dhw`, `cooling`, `circulation` y `silent`) muestran los programas vigentes; los cambios pueden escribirse desde automatizaciones con [`set_weekly_timer`](services_es.md#1-arotherm_genia_ebusdset_weekly_timer) / [`write_time_program`](services_es.md#16-arotherm_genia_ebusdwrite_time_program), o editarse visualmente desde un panel usando la tarjeta **[eBUSd Time Program Card](https://github.com/citoki/ebusd-time-program)** con `source: arotherm_genia_ebusd` (ver [Tarjeta visual para editar la programación semanal](services_es.md#tarjeta-visual-para-editar-la-programación-semanal)).
- **Modo silencioso:** **Nivel de modo silencioso del compresor** (`compressor_silent_operation_level`, `30–60 %`) fija el límite de reducción sonora del compresor, y la programación `silent` de `set_weekly_timer` decide cuándo se aplica.
- **Sensores unificados de tiempo restante:** `quick_veto_remaining_time` (`min`), `ventilation_remaining_time` (`min`), `holiday_duration_remaining` (`d`) y `cooling_duration_remaining` (`d`) son sensores numéricos estándar (`DURATION`, devuelven `0` cuando están inactivos o `Desconocido` con `is_open_ended: true` en atributos si no hay fecha fin), e incluyen atributos detallados como `remaining_hours`, `remaining_minutes`, `remaining_formatted` y las horas/fechas de inicio y fin cuando aplica.
- **Alerta de salud del sistema (`system_health_alert`):** sensor binario de diagnóstico (`problem`) que agrupa averías de placas (`Currenterror` en unidad exterior, regulador, módulo hidráulico y `VR 70` / `VR 71` opcional), códigos de fallo en `HMUStatusCode` (`S.252+`), presión de agua fuera de rango (`< 0,8` o `> 2,8 bar`) y pérdida sostenida del bus eBUS (con debounce de `90 s` para filtrar microcortes Wi-Fi del adaptador). Se integra directamente con el [Blueprint oficial de Alertas de Salud y Averías](../blueprints/automation/system_health_alerts.yaml).
- **Salud del bus eBUS (`ebus_bus_health` y `ebus_bus_problem`):** sensor enumerado (`ok`, `tx_degraded`, `rx_stalled`, `no_signal`, `daemon_offline`) y binario `problem` sin tráfico extra que detectan tanto congelación en RX como bloqueos/errores en TX (p. ej. `SYN`/`arbitration lost` en adaptadores Wi-Fi), junto con `max_symbol_latency_ms` y `max_arbitration_us`. Se integra directamente con el [Blueprint oficial de Watchdog y Auto-Recuperación del Bus eBUS](../blueprints/automation/ebus_watchdog_recovery.yaml).
- **Control de red — SG Ready / EVU y LPC (§14a EnWG):** `sg_ready_status` en la Interfaz Hidráulica muestra en vivo y de forma pasiva los contactos SG Ready / EVU (`normal`, `pv_boost`, `evu_lock`, `evu_lock_pv_boost`). Para instalaciones con limitación de potencia §14a EnWG / EEBUS, la Interfaz Hidráulica incluye dos sensores diagnósticos desactivados por defecto — **`Límite de potencia LPC (§14a EnWG)`** (`lpc_power_limit`, pasivo `uw`, filtrando el centinela inactivo `655350 W`) y **`Potencia nominal máx. LPC (§14a EnWG)`** (`lpc_nominal_max_power`, sondeado cada 6 h solo si está habilitado) — que pueden activarse desde la página del dispositivo con cero tráfico extra cuando no se usan.

## Entidades de Ajuste del Quick Veto

Dos entidades numéricas en el Regulador Climático ajustan cómo calcula [`quick_veto`](services_es.md#6-arotherm_genia_ebusdquick_veto) la consigna temporal cuando no se indica una temperatura explícita:

- **Incremento de temperatura Quick Veto Zona 1** (`z1_quick_veto_boost_delta`): grados añadidos sobre la consigna actual al activar un veto de calefacción sin temperatura explícita (por defecto `+3,0 °C`).
- **Reducción de temperatura Quick Veto Refrigeración Zona 1** (`z1_cooling_quick_veto_boost_delta`): grados restados de la consigna actual al activar un veto de refrigeración sin temperatura explícita (por defecto `-2,0 °C`).

La duración por defecto del veto se lee del registro propio del regulador **Duración temporal Quick Veto Zona 1** (`z1_quick_veto_duration`, valor de fábrica `3,0 h`, rango `0,5–12,0 h`).

## Entidades de Programación Antilegionela

El ciclo semanal de desinfección térmica se expone en el dispositivo Regulador Climático:

- **Día de protección antilegionela** (`select`, clave `hwc_legionella_day`): desactivado (`off`) o de lunes a domingo.
- **Hora de protección antilegionela** (`time`, clave `hwc_legionella_time`): hora de ejecución (`HH:MM`).

La misma programación puede establecerse desde automatizaciones con la acción [`set_legionella_protection`](services_es.md#3-arotherm_genia_ebusdset_legionella_protection).

## Comportamiento del Clima de Zona 1 y Vigilancia (*Watchdogs*)

Conviene conocer cuatro reglas operativas de la entidad de clima y del coordinador antes de montar automatizaciones sobre ellas:

- **Filtrado de centinelas:** el regulador reporta `5,0 °C` como temperatura ambiente deseada cuando la calefacción está apagada (protección antihielo) y `99,0 °C` cuando la refrigeración está apagada. La integración filtra ambos valores y conserva de forma independiente tus consignas reales de calefacción y refrigeración entre reinicios de Home Assistant (`RestoreEntity`), de modo que la interfaz nunca salta a esos extremos.
- **Doble bloqueo de refrigeración:** el regulador protege la refrigeración activa mediante la Compuerta 1 (ventana de calendario `CoolingStartDate`–`CoolingEndDate` junto a `CoolingOutsideTempThreshold`) y la Compuerta 2 (`Z1OpModeCooling`). Al activar el modo frío se abren ambas (con `auto_cooling_lock_bypass`, la Compuerta 1 se abre indefinidamente salvo que fijes fechas propias con **Fecha de inicio / fin de refrigeración**); al volver a calefacción o apagado se cierra la Compuerta 1 (`01;01;19`) y se restaura la consigna de calefacción.
- **Prioridad del Modo Vacaciones sobre la refrigeración:** `HolidayTemp` (`5,0–24,0 °C` en `VRC 720`, `5,0–30,0 °C` en `VRC 700`, por defecto `15,0 °C`) es una consigna antihielo exclusiva para calefacción. Mientras el modo Ausencia / Vacaciones está activo (`holidayaway`), se bloquea la activación de la refrigeración y del quick veto de frío (y se cancela cualquier veto de frío activo) para evitar refrigerar innecesariamente una vivienda vacía.
- **Vigilancia de comunicaciones (*watchdog*):** si dejan de llegar datos del bus eBUS durante `10 minutos` (`600 s`, o `2 × fallback_poll_interval`), las entidades de control pasan de forma segura a `no disponible` (*unavailable*) manteniendo intactos los contadores históricos.

Todas las entidades `number` usan campos numéricos con botones `+`/`-` (`NumberMode.BOX`) en lugar de deslizadores para evitar cambios accidentales al hacer scroll desde el móvil.

## Panel de Energía de Home Assistant

La integración expone sensores de energía acumulada `TOTAL_INCREASING` con resolución de Wh (IEEE 754) que combinan la unidad exterior (`08.hmux0`) y el módulo hidráulico (`76.vwzio`), estructurados para la jerarquía de **Dispositivos Individuales** del Panel de Energía (anidado padre/hijo de modo que `Padre == Calefacción + ACS + Refrigeración` sin doble conteo):

1. Abre **Ajustes → Paneles → Energía → Dispositivos individuales** y pulsa **Añadir dispositivo**.
2. **Añade el sensor padre (bomba de calor total):**
   - Selecciona **Consumo eléctrico total aerotermia** (`calculated_system_total_energy`, en `Wh`, en el dispositivo Unidad Exterior).
   - Dale un nombre amigable (p. ej. `Bomba de Calor (Total)`).
3. **Añade los 3 sensores hijos anidados** (marcando **Incluido en** → `Consumo eléctrico total aerotermia` en cada uno):
   - **Calefacción:** `Consumo eléctrico total calefacción` (`calculated_heating_total_energy`).
   - **Agua Caliente Sanitaria:** `Consumo eléctrico total ACS` (`calculated_dhw_total_energy`).
   - **Refrigeración:** `Consumo eléctrico total refrigeración` (`energy_electric_cool`).

Home Assistant calcula deltas horarios, diarios, mensuales y anuales a partir de estos contadores hardware con resolución de Wh y muestra un desglose expandible de **Calefacción vs. ACS vs. Refrigeración** sin contar ni un vatio-hora dos veces. Los contadores por componente `08.hmux0` frente a `76.vwzio` siguen disponibles como sensores de diagnóstico si quieres inspeccionar por separado el consumo del compresor y del módulo hidráulico.

> **Nota sobre unidades `HMU` / `HMU00` (`HW5103`):** las placas `HMU00 (HW5103)` con soporte `b5 16` reactivan automáticamente los 3 sensores eléctricos exteriores por modo en Wh y calculan totales y COP/EER con precisión nativa en Wh. En firmwares `HMU` antiguos sin ranuras EEPROM `b5 16`, la integración recurre automáticamente a los contadores `PrEnergySum*` (`kWh`) del regulador y a `Yield*` / `TotalEnergyUsage` (`ULG`) de la unidad exterior, desactivando en el registro de entidades esos 3 sensores exteriores exclusivos del Monobloc.

### Potencia Instantánea y Cálculos Termodinámicos

La potencia eléctrica instantánea prioriza `RunDataElectricPowerConsumption` (`r1;u`) mientras sea reciente (`<= 180 s`), recurre dinámicamente a `PowerStatus` como respaldo si caduca, y marca tanto la potencia en vivo como el COP instantáneo como `no disponible` (*unavailable*) tras `600 s` (`10 min`) sin actualizaciones:

```text
ΔT primario (°C)               = T_impulsión (RunDataFlowTemp) - T_retorno (RunDataReturnTemp)
Potencia térmica instantánea   = Caudal (L/h) × |ΔT| (°C) × 1,163    [Vatios]
COP / EER instantáneo          = Potencia_térmica (W) / Potencia_eléctrica (W)
COP / EER por modo y global    = (Térmica_HMUX0_Wh + Térmica_VWZIO_Wh) / (Eléctrica_HMUX0_Wh + Eléctrica_VWZIO_Wh)
Energía total del sistema (Wh) = Calefacción_Wh + ACS_Wh + Refrigeración_Wh
```

Los valores se fijan a cero durante los desescarches y las paradas del compresor para que el caudal residual de la bomba de circulación no produzca picos de COP ficticios.

