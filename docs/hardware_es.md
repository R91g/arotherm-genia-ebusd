# Hardware Compatible

[🇬🇧 Read in English](hardware.md) | **🇪🇸 Español**

Las bombas aerotérmicas de Vaillant y Saunier Duval comparten las mismas placas electrónicas eBUS y mapas de registros. Durante la configuración (o más tarde mediante **Reconfigurar**) eliges el fabricante para que los nombres de dispositivo y las etiquetas de modelo coincidan con tu instalación.

## Estado de Validación

La instalación de referencia del desarrollador es un regulador `15.bass3` con unidad exterior `08.hmux0`, módulo hidráulico `76.vwzio` y receptor inalámbrico `04.netx3` / `f6.netx3`; esas definiciones CSV se ejercitan a diario sobre ese hardware real. El resto de placas (`15.720`, `15.bass2`, `15.basv3`, `15.basv2`, `15.ctlv2`, `15.ctlv3`, `15.ctls2`, `15.ctls3`, `15.700`, `15.b7s`, `08.hmu`, `08.hmu.HW5103`, `76.vwzio.HW0504`, `76.vwz`, `52.vr_70`, `26.vr_71`, `a2.big00`, `f6.netx2`) se soportan a partir de sus mapas de registros y de los informes de testers de la comunidad, y sus definiciones siguen registro a registro a las de referencia. Si usas alguna de estas variantes y algo no decodifica bien, abre un issue con una captura anonimizada de [`dump_mqtt_values`](services_es.md#8-arotherm_genia_ebusddump_mqtt_values).

## Unidades Exteriores - Bombas de Calor (`08.hmux0` / `08.hmu` / `08.hmu.HW5103`)

| Serie / Generación | Modelos Vaillant | Modelos Saunier Duval |
| :--- | :--- | :--- |
| **`aroTHERM plus ES` (`/7.1 A`) / `GeniaAir Max ES`** | `aroTHERM plus ES VWL 55/7.1 A 230V`<br>`aroTHERM plus ES VWL 85/7.1 A 230V`<br>`aroTHERM plus ES VWL 125/7.1 A 230V`<br>`aroTHERM plus ES VWL 125/7.1 A 400V`<br>`aroTHERM plus ES VWL 155/7.1 A 230V`<br>`aroTHERM plus ES VWL 155/7.1 A 400V` | `GeniaAir Max ES 5`<br>`GeniaAir Max ES 8`<br>`GeniaAir Max ES 12`<br>`GeniaAir Max ES 15`<br>`GeniaAir Iso ES` |
| **`aroTHERM pro` (`/7.1 A`)** | `aroTHERM pro VWL 35/7.1 A 230V`<br>`aroTHERM pro VWL 55/7.1 A 230V`<br>`aroTHERM pro VWL 75/7.1 A 230V`<br>`aroTHERM pro VWL 85/7.1 A 230V`<br>`aroTHERM pro VWL 125/7.1 A 230V`<br>`aroTHERM pro VWL 125/7.1 A 400V`<br>`aroTHERM pro VWL 155/7.1 A 230V`<br>`aroTHERM pro VWL 155/7.1 A 400V` | — |
| **`aroTHERM plus` (`/8.1 A`)** | `aroTHERM plus VWL 35/8.1 A 230V`<br>`aroTHERM plus VWL 55/8.1 A 230V`<br>`aroTHERM plus VWL 75/8.1 A 230V`<br>`aroTHERM plus VWL 105/8.1 A 230V`<br>`aroTHERM plus VWL 105/8.1 A 400V`<br>`aroTHERM plus VWL 125/8.1 A 230V`<br>`aroTHERM plus VWL 125/8.1 A 400V` | — |
| **`aroTHERM plus` (`/6 A`) / `GeniaAir Max`** | `aroTHERM plus VWL 35/6 A 230V`<br>`aroTHERM plus VWL 55/6 A 230V`<br>`aroTHERM plus VWL 75/6 A 230V`<br>`aroTHERM plus VWL 105/6 A 230V`<br>`aroTHERM plus VWL 125/6 A 230V`<br>`aroTHERM plus VWL 125/6 A` | `GeniaAir Max 4`<br>`GeniaAir Max 6`<br>`GeniaAir Max 8`<br>`GeniaAir Max 11`<br>`GeniaAir Max 15` |
| **`aroTHERM Split` (`/5 AS`) / `GeniaAir Split`** | `aroTHERM Split VWL 35/5 AS 230V`<br>`aroTHERM Split VWL 55/5 AS 230V`<br>`aroTHERM Split VWL 75/5 AS 230V`<br>`aroTHERM Split VWL 105/5 AS`<br>`aroTHERM Split VWL 125/5 AS` | `GeniaAir Split 4`<br>`GeniaAir Split 6`<br>`GeniaAir Split 8`<br>`GeniaAir Split 12` |

## Módulos Hidráulicos Interiores, Interfaces y Torres (`76.vwzio` / `76.vwzio.HW0504` / `76.vwz`)

| Tipo de Componente | Modelos Vaillant | Modelos Saunier Duval |
| :--- | :--- | :--- |
| **Módulo Hidráulico Mural (con resistencia de apoyo)** | `VWZ MEH 97/7`<br>`VWZ MEH 97/6` | `HPIM 7 230V`<br>`Módulo Hidráulico HE 9-7 W` |
| **Módulo Hidráulico Mural / Interfaz** | `VWZ MH 97/7`<br>`VWZ AI` / `VWZ AI 7/230V` | `HPIM 7 230V` |
| **Torre Hidráulica Todo-en-Uno (ACS integrada)** | `uniTOWER VIH QW 190/7`<br>`uniTOWER VIH QW 190/6`<br>`uniTOWER Split VWL 58/5 IS` / `78/5 IS` / `128/5 IS` | `GeniaSet FEW/FIW 200-7`<br>`GeniaSet Split FEW 190-5` |
| **Módulo Hidráulico Mural Split (`ID=VWZ00`, `76.vwz.csv`)** | `Estación Hidráulica VWL 57/5 IS`<br>`Estación Hidráulica VWL 77/5 IS`<br>`Estación Hidráulica VWL 127/5 IS` | `Módulo Hidráulico HA 4-5 / 6-5 WSB`<br>`Módulo Hidráulico HA 8-5 / 12-5 WSB` |

## Reguladores del Sistema y Accesorios Opcionales

| Rol del Componente | Modelos Vaillant | Modelos Saunier Duval | Dirección eBUS |
| :--- | :--- | :--- | :---: |
| **Regulador Climático (Obligatorio)** | `sensoCOMFORT VRC 720` (Gen 1 `72000`, `720/2`, `720/3`) | `MiPro Sense SRC 720` (`720/2`, `720/3`) | `15` (`720` / `BASS3` / `BASS2` / `BASV3` / `BASV2` / `CTLV3` / `CTLV2` / `CTLS3` / `CTLS2`) |
| **Regulador Climático — Familia `b5 24`** | `multiMATIC VRC 700` (`70000`, `700/2`–`700/6`) | `MiPro` (`70000`) / `MiPro R` (`B7S00`) | `15` (`700` / `B7S` · `vaillant/15.700.csv`, `vaillant/15.b7s.csv`) |
| **Módulo Mezclador / Expansión Solar — 2 Circuitos (Opcional)** | `VR 70` (`FM3`) *(autodetectado vía eBUSd TCP o seleccionable en Configuración/Reconfigurar)* | `RED-3` *(autodetectado vía eBUSd TCP o seleccionable en Configuración/Reconfigurar)* | `52` (`VR_70`) |
| **Módulo Mezclador / Expansión Solar — 3 Circuitos (Opcional)** | `VR 71` (`FM5`) *(autodetectado vía eBUSd TCP o seleccionable en Configuración/Reconfigurar)* | `RED-5` *(autodetectado vía eBUSd TCP o seleccionable en Configuración/Reconfigurar)* | `26` (`VR_71`) |
| **Depósito ACS con eBUS (Opcional)** | `uniSTOR exclusive` (`VIH RW 300/3 MR R1` · `BIG00`, opt-in en Configuración/Reconfigurar) | *(compatible con Vaillant `BIG00`)* | `a2` (`BIG00` · `vaillant/a2.big00.csv`) |
| **Termostato Ambiente Inalámbrico / Receptor RF (Opcional)** | `sensoCOMFORT RF VRC 720f` (`NETX3` / `NETX2`) | `MiPro Sense RF SRC 720f` (`NETX3` / `NETX2`) | `04` / `f6` |
| **Pasarela Cloud Oficial (Opcional)** | `myVAILLANT connect VR 940f` / `sensoNET VR 921` | `MiGo Link SR 940f` | Maestro `f1` |

## `multiMATIC VRC 700` / `MiPro` / `MiPro R` (`15.700` / `15.b7s` · `b5 24`)

Selecciona **Familia de regulador → `multiMATIC VRC 700` / `MiPro` / `MiPro R`** durante la configuración o en **Reconfigurar** (pre-detectado automáticamente cuando eBUSd TCP está activo) y despliega los CSV incluidos:

- **Funciones soportadas:** Telemetría completa (incluida `RoomHumidity` en Zona 1, alias de energía total `PrEnergySum` y respaldo de presión `RunDataWaterPressure` / `Status07.pressure`), climatización con regla estacional segura en invierno (`OFF`/`HEAT`/`COOL`, `Z{n}DayTemp`, consigna única `Z{n}CoolingTemp`, días `ManualCooling`), boost ACS (`HwcSFMode`, hasta `70 °C`), modo vacaciones por fechas (`HolidayStartPeriod`/`EndPeriod`, hasta `30 °C`), Quick Veto de 6,0 h (con soporte verificado en vivo para duraciones más cortas) y **horarios semanales nativos `b5 24`** (calendarios, sensores resumen y acciones `read_time_program` / `write_time_program` / `set_weekly_timer` — hasta 3 franjas/día en pasos de 10 minutos, consignas globales sin temperatura por franja, lectura y escritura completas en los 9 programas: Calefacción `Z1`/`Z2`/`Z3`, ACS, Refrigeración `Z1..Z3`, Recirculación `CcTimer` y Modo Silencioso `NoiseReductionTimer`).
- **Diferencias hardware:** Los registros exclusivos de `VRC 720` (`VentilationBoost`, `CoolingStartDate`/`EndDate`, `Z{n}HeatingState`, `Z{2..3}RoomHumidity`, `Z{n}QuickVetoDuration` y los 13 contadores anuales/mensuales extendidos de energía/rendimiento) no existen en hardware `VRC 700` y se omiten automáticamente.

## Sistemas Multi-Zona / Multicircuito (Zonas 1–3)

Las instalaciones con **2 o 3 circuitos de calefacción/refrigeración** (por ejemplo, radiadores + suelo radiante gestionados con un `VR 70` / `FM3` / `RED-3` o `VR 71` / `FM5` / `RED-5`) están soportadas de forma opcional desde la configuración inicial o en **Reconfigurar**:

- **Circuitos de calefacción (`1`–`3`, por defecto `1`):** Crea entidades dedicadas de `climate`, `sensor`, `number`, `select`, `switch` y `calendar` para Zona 2 y Zona 3 (incluyendo Quick Veto completo en calor y frío, telemetría `Hc2`/`Hc3` de impulsión/bomba/mezcladora/curva, y programaciones semanales de 12 franjas `Z2Timer`/`Z3Timer`/`Z2CoolingTimer`/`Z3CoolingTimer`). Las zonas sin termostato ambiente propio (solo compensación climática) funcionan sin problema.
- **Módulo mezclador (`ninguno`, `VR 70 / FM3 / RED-3`, `VR 71 / FM5 / RED-5`):** Crea un dispositivo dedicado para el módulo mezclador con sondas NTC (`S1`–`S6` en `VR 70`, `S1`–`S11` en `VR 71`, mostrando `Desconocido` de forma segura si una sonda está desconectada), señales PWM (`S12`–`S13` en `VR 71`, deshabilitadas por defecto), telemetría de circuitos mezcladores (`MC1`–`MC2` o `MC1`–`MC3`), relés y errores activos.
- **Cero impacto en instalaciones de 1 zona:** Con `1` circuito y sin módulo mezclador no se crea ninguna entidad adicional ni se genera tráfico extra en el bus eBUS. Si eBUSd TCP está activo, tanto el número de circuitos activos (`Hc2CircuitType`/`Hc3CircuitType`) como el módulo mezclador (`scan.52`/`scan.26`) se pre-detectan automáticamente.

## Coexistencia con la Pasarela Cloud

Una pasarela oficial (`myVAILLANT connect` / `MiGo Link`) **no es necesaria**. La integración combina la escucha pasiva con las lecturas programadas que el propio `ebusd` realiza en la unidad exterior para los registros CSV marcados como `r1` (`RunDataElectricPowerConsumption`, con `PowerStatus` como respaldo) y `r2` (`RunDataFlowTemp`, `RunDataReturnTemp`, `RunDataFlowRate`). Además: si hay una pasarela instalada, la integración aprovecha pasivamente el tráfico que esta genera (y ofrece la opción opt-in **Sondear estadísticas y refrigerante de la unidad exterior con pasarela en nube** en **Configurar** para pasarelas como `VR 940f` que omiten los registros exteriores `b5 09`/`b5 16`); si no la hay, desactiva la opción de pasarela durante la configuración y la integración añade un sondeo `/get` de respaldo suave para los registros básicos con intervalo configurable (por defecto `300 s`).

