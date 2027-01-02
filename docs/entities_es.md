# Catálogo de Entidades, Arquitectura de Sondeo y Entidades Deshabilitadas

[Read in English](entities.md)

Esta guía documenta todas las entidades que crea **aroTHERM & GeniaAir (eBUS)** organizadas por dispositivo en Home Assistant, explica exactamente cómo se sondea cada nivel de telemetría en el bus eBUS a 2.400 baudios y detalla por qué ciertas entidades opcionales nacen deshabilitadas por defecto.

---

## 1. Cómo funciona el sondeo y la actualización de datos

El bus físico eBUS opera a **2.400 baudios half-duplex**, por lo que la integración emplea una estrategia **pasiva primero (*push-first*)** y resistente a colisiones que se adapta automáticamente según tengas o no pasarela cloud de Vaillant/Saunier (`MiGo Link` / `sensoNET`) conectada al bus:

| Mecanismo | Frecuencia | Tráfico en bus | A qué aplica |
| :--- | :--- | :--- | :--- |
| **1. Escucha pasiva (`u` / `uw` / `broadcast`)** | Por eventos (cada 5–30 s en el bus) | **Cero tráfico extra** | `SetMode`, `StatusCirPump`, `SecondaryCircuitStatus`, `Mc*Operation`, `GatewayLpcSignal`, `LpcPowerLimit`, `RoomTempDial`, `broadcast/*` y cualquier registro que ya consulte la pasarela cloud (`f1`). |
| **2. Sondeo interno de `ebusd` (`r1` / `r2` / `r9`)** | Controlado por `ebusd --pollinterval` (por defecto `5 s`) | Gestionado nativamente por `ebusd` | Temperaturas primarias, caudal, potencia eléctrica, presiones/temperaturas frigoríficas, `Z1RoomTemp`, `Hc1FlowTemp`, `HwcStorageTemp`. |
| **3. Hidratación escalonada al arrancar** | Una sola vez al iniciar HA (espera `5,0 s` + pausa `0,8 s`) | Solo registros habilitados faltantes | Absorbe primero todos los topics MQTT retenidos y pide un único `/get` solo por los registros habilitados que sigan vacíos al arrancar. |
| **4. Sondeo de respaldo con filtro por frescura** *(solo si `has_migo_link = false`, o solo exterior/hidráulica si `poll_outdoor_stats_with_gateway = true`)* | **Rápido:** `fallback_poll_interval` (defecto `300 s`)<br>**Lento:** cada `3600 s` (`1 h`) | **Solo registros en vivo caducados** (`antigüedad_en_vivo >= intervalo × 0,85`) | **Rápido:** estados en vivo, termodinámica, contadores de energía, `RunDataBuildingCPumpPower`, `SubcoolingTemp`, `RunDataHighPressureSwitch` y sondas `VR 70`/`VR 71`.<br>**Lento:** ajustes de instalación, acumulados mensuales, `RunStats*`, `RunDataFourWayValve`, errores `VR 70`/`VR 71`, ranuras horarias activas y red de seguridad horaria para las 6 sondas frigoríficas `r9` si `--pollinterval=0` (sin pasarela).<br>Cualquier registro que ya haya llegado fresco como trama **en vivo (no retenida)** vía `r1`/`r9` o por la pasarela **se omite automáticamente**. |
| **5. Sondeo opcional bajo demanda** *(entidades deshabilitadas por defecto)* | **Opcional en vivo:** `fallback_poll_interval` (frescura en vivo)<br>**Opcional lento:** cada `6 h` (frescura en vivo) | **Cero mientras estén deshabilitadas** | **Opcional en vivo:** solar térmica, sondas opcionales de inercia/sistema/ACS, `BuildingPumpModulation`, `RunDataFan2Speed`, `RunDataLowPressure`, `RunDataSuperheatTarget`, `SubcoolingTargetTemp` (traducido a `RunDataSubcoolingTarget` en `HMU`), `RunDataHeaterFlowTemp`, `RunDataBackupHeaterPower`.<br>**Opcional lento (6 h):** contadores anuales/totales del regulador, `SolarPumpHours`, `GlobalSystemOff`, `HwcEnabled` (`VRC 700`), `hw_scop_*` (filtrado por circuito: `RunDataScop*` en `HMUX0`, `Cop*Month` en `HMU`/`HMU00`), `RunDataInverterCurrentLimit`, `RunStatsFan2Hours`/`Starts`, `RunStatsCrankCaseHeater*`, `RunStatsCompressorSafetyRelay*` y `LpcNominalPowerRange`. |
| **6. Diagnóstico TCP opcional a `ebusd` (`8888`)** | Cada `60 s` (solo red local/localhost TCP) | **Cero tráfico en bus eBUS** | Métricas del demonio (`symbol_rate`, `reconnects`, `masters`, `arbitration_latency`, `missing_csv_devices`), números de serie, verificación de CSVs `find -f` (Repairs) y escrituras `write` confirmadas con reintentos. |

---

## 2. Por qué hay entidades deshabilitadas por defecto

Las entidades deshabilitadas por defecto (`entity_registry_enabled_default = false`) mantienen limpia la interfaz de Home Assistant y generan **cero tráfico eBUS** mientras no las necesites (o hasta que se detecten solas):

| Grupo | Entidades | Motivo de estar deshabilitadas | Qué ocurre al habilitarlas o detectarse |
| :--- | :--- | :--- | :--- |
| **Sondas opcionales con auto-habilitación** | `Temperatura de impulsión del sistema`, `Depósito de inercia (Superior/Inferior)`, `Depósito ACS (Superior/Inferior)` | En la mayoría de instalaciones de 1 circuito no hay sonda física conectada (el regulador devuelve IEEE 754 `NaN` → `None`). | **Auto-habilitación pasiva *one-shot*:** se activan automáticamente una sola vez si llega una temperatura finita válida por el bus (nunca pisan una deshabilitación manual del usuario). Si las habilitas a mano sin pasarela, entran en sondeo en vivo bajo demanda. |
| **Solar térmica con auto-habilitación** | `Bomba Solar`, `Temperaturas Colector / Aporte / Acumulador Superior e Inferior`, `Horas Bomba Solar`, `Rendimiento solar térmico` | Solo existen si la vivienda dispone de colector solar térmico conectado al regulador. | **Auto-habilitación pasiva *one-shot*** al detectar telemetría solar real; una vez habilitadas se sondean bajo demanda (en vivo o cada 6 h). |
| **Contadores anuales / totales y rendimiento del regulador** | `PrEnergySum*` (`Este año`, `Año pasado`, `Total`, `Refrigeración`) y `Rendimiento ambiental` (14 sensores) | Redundantes si ya usas el Panel de Energía de HA y evitan 14 `/get` extra al arrancar y periódicamente. | Si habilitas alguno, se sondea cada **6 h** (con filtro de frescura). |
| **EU Data Act / SCOP hardware y modulación de bomba** | `SCOP calefacción/ACS (mes/total, bomba)`, `Modulación bomba primaria` | Soportados en firmwares monobloc recientes (`HMUX0`) y en `HMU00` (`CopHc`/`CopHwc` totales + `CopHcMonth`/`CopHwcMonth` mensuales). | Sondeo cada **6 h** (`hw_scop_*`, filtrado por circuito) o en vivo (`BuildingPumpModulation`) solo mientras estén habilitados. |
| **Diagnóstico avanzado frigorífico y de hardware** | `Recalentamiento objetivo`, `Subenfriamiento objetivo`, `Límite de corriente del inversor`, `Horas/Conmutaciones resistencia de cárter`, `Horas/Conmutaciones relé de seguridad del compresor`, `ACS habilitado` (`VRC 700`) | Diagnósticos técnicos no necesarios en paneles cotidianos; dejarlos ocultos evita tráfico innecesario en el bus eBUS. | Sondeo bajo demanda (`Recalentamiento/Subenfriamiento objetivo` a `fallback_poll_interval`; los otros 5 contadores exteriores + `HwcEnabled` cada **6 h**) solo mientras estén habilitados manualmente. |
| **Resistencia de apoyo y LPC §14a EnWG** | `Temp. impulsión resistencia de apoyo`, `Potencia resistencia de apoyo`, `Límite de potencia LPC`, `Potencia nominal máx. LPC`, `Energía térmica módulo hidráulico` | Solo útiles en instalaciones con resistencia eléctrica interna o control de potencia de red §14a EnWG. | `Temp. impulsión resistencia` (lectura finita de sonda), `Potencia resistencia de apoyo` (`>= 100 W`) y `Límite de potencia LPC` (limitación activa `0 < W < 655350 W`) se **autohabilitan automáticamente** (*one-shot*) si llega telemetría real en vivo; `Potencia nominal máx. LPC` sondea cada 6 h si se activa. |
| **Unidades de doble ventilador (Ventilador 2)** | `Velocidad ventilador 2`, `Horas ventilador 2`, `Arranques ventilador 2` | La mayoría de unidades (5–12 kW y 15 kW monoventilador) solo llevan 1 ventilador. | Se **autohabilitan automáticamente** (*one-shot*) las 3 a la vez en modelos de doble ventilador (`105/6`, `125/6`…) si llega cualquier lectura `> 0`; cero tráfico periódico en unidades de 1 ventilador. |
| **Calendarios opcionales y franja de frío** | `Calendario Circulación ACS`, `Calendario Modo Silencioso`, `Franja horaria de refrigeración Zona 1 activa` | Evitan saturar el panel de Calendarios o diagnósticos si no tienes bomba de recirculación, modo silencioso o refrigeración. | Los calendarios no añaden tráfico extra (se proyectan desde la caché `b5 55`). |
| **Interruptor de instalador por seguridad** | `Apagado global del sistema (Instalador)` (`GlobalSystemOff`) | **Seguridad:** activarlo apaga de golpe **todas** las zonas de calefacción/refrigeración **y el ACS**, dejando solo antihielo. Exige nivel `install`/`*` en `ebusd`. | Sondeo cada **6 h** solo si el usuario lo habilita expresamente. |
| **Diagnósticos TCP de `ebusd`** | `Tasa de símbolos`, `Reconexiones`, `Maestros`, `Latencia arbitraje`, `CSV pendiente`, `Recargar CSV`, `Reiniciar escaneo` | Se habilitan automáticamente cuando activas **eBUSd TCP**; permanecen ocultos si usas solo MQTT. | Tráfico local TCP (`8888`), cero carga en el bus eBUS. |
| **Circuitos mezcladores extra y sondas VR 71** | `VR 70 MC2*`, `VR 71 MC3*`, `VR 71 Sonda S7–S11`, `Señal S12–S13 (PWM)` | Solo se crean si activas VR 70 o VR 71; las sondas/circuitos secundarios se dejan ocultos hasta que los necesites. | Pasivos `uw` (`Mc*Operation`) o dentro de las mismas tramas `SensorData1`/`SensorData2`. |

---

## 3. Catálogo de Entidades por Dispositivo

Leyenda de la columna **Por defecto**:
- **Activa** — habilitada de serie.
- **Deshabilitada** — deshabilitada por defecto (`entity_registry_enabled_default = false`).
- **Auto** — deshabilitada por defecto; se auto-habilita una vez si llega telemetría pasiva válida.
- **Condicional** — solo se crea/habilita si está activa la opción correspondiente (`heating_circuits`, `VR 70`/`VR 71`, termostato inalámbrico, TCP o `HMUX0`).

---

### 3.1 Unidad Exterior (`08.hmux0` / `08.hmu*`)

#### Control Principal y Termodinámica Calculada (`sensor` / `number` / `select`)

| Entidad | Plataforma | Origen eBUS | Por defecto | Descripción |
| :--- | :--- | :--- | :--- | :--- |
| Estado operativo unidad exterior (Live Monitor) | `sensor` | `hmux0/HMUStatusCode` | Activa | Código de estado en vivo (`S.xxx` / `L.xxx` / `F.xxx`, 61 estados decodificados) traducido a texto legible. |
| Diagnóstico de errores activos | `sensor` | `hmux0/Currenterror` | Activa | Código(s) de fallo activos en la unidad exterior, o `OK`. |
| Potencia eléctrica instantánea | `sensor` | `hmux0/RunDataElectricPowerConsumption` *(fb: `PowerStatus`)* | Activa | Consumo eléctrico en vivo de la unidad exterior (W). |
| Potencia térmica instantánea (Calculada) | `sensor` | `calculated` | Activa | Potencia térmica en vivo: $\text{Caudal} \times \Delta T \times 1{,}163$ (W). |
| Salto térmico primario ($\Delta T$) | `sensor` | `calculated` | Activa | Diferencia entre impulsión y retorno primarios (`°C`). |
| COP / EER instantáneo en vivo | `sensor` | `calculated` | Activa | Potencia térmica / consumo eléctrico total (con guardia en desescarche y transitorios). |
| COP histórico calefacción / ACS y EER histórico refrigeración | `sensor` | `calculated` | Activa | 3 sensores acumulados de rendimiento estacional por modo. |
| Rendimiento histórico global (COP/EER) | `sensor` | `calculated` | Activa | Eficiencia acumulada combinando todos los modos. |
| Consumo eléctrico total (Aerotermia / Calefacción / ACS) | `sensor` | `calculated` | Activa | 3 sensores listos para el Panel de Energía (suman compresor exterior + módulo hidráulico en Wh). |
| Consumo eléctrico total refrigeración | `sensor` | `hmux0/PrEnergyElectricCool` | Condicional (`HMUX0`) | Consumo eléctrico acumulado en refrigeración (Wh). |
| Energía térmica total (Calefacción / ACS / Refrigeración) | `sensor` | `hmux0/PrEnergyThermal*` *(fb: `Yield*`)* | Activa | 3 sensores de energía térmica total entregada por modo (Wh). |
| Energía ambiental captada (Calefacción / ACS / Refrigeración) | `sensor` | `hmux0/PrEnergyEnvYield*` *(fb: `Yield*`)* | Activa | 3 sensores de energía gratuita captada del aire exterior (Wh). |
| Nivel de modo silencioso del compresor | `number` | `hmux0/CompressorSilentOperationLevel` | Activa (Config) | Límite de potencia del compresor (`%`) durante el modo silencioso. |
| Modo de carga ACS | `select` | `hmux0/HwcOperatingMode` | Activa (Config) | Perfil de carga del acumulador (`eco`, `normal`, `balance`). |

#### Hidráulica Primaria y Circuito Frigorífico (`sensor`)

| Entidad | Origen eBUS | Por defecto | Descripción |
| :--- | :--- | :--- | :--- |
| Temperatura de impulsión y retorno primario (Alta precisión) | `hmux0/RunDataFlowTemp`, `RunDataReturnTemp` *(fb: `Status01`)* | Activa | Temperaturas del circuito primario con resolución `0,0625 °C`. |
| Caudal volumétrico circuito primario | `hmux0/RunDataFlowRate` | Activa | Lectura del caudalímetro vórtex (`L/h`). |
| Potencia de la bomba del circuito | `hmux0/RunDataBuildingCPumpPower` | Activa | Velocidad PWM de la bomba primaria (`%`). |
| Temperatura de entrada de aire exterior | `hmux0/RunDataAirInletTemp` | Activa | Temperatura del aire en la batería exterior (`°C`). |
| Alta presión circuito frigorífico R290 | `hmux0/RunDataHighPressure` | Activa | Presión de alta del circuito frigorífico (`bar`). |
| Baja presión circuito frigorífico R290 | `hmux0/RunDataLowPressure` | Deshabilitada (Diag) | Presión de baja / aspiración del circuito frigorífico (`bar`, D.522; sondeada bajo demanda solo si se habilita). |
| Temperaturas de aspiración, descarga (gas caliente), salida EEV y salida condensador | `hmux0/RunDataCompressorInletTemp`, `CompressorOutletTemp`, `EEVOutletTemp`, `CondenserOutTemp` | Activa | 4 sondas clave del ciclo frigorífico (`°C`). |
| Temperaturas de evaporación, condensación y condensador líquido | `hmux0/RunDataEvaporationTemp`, `CondensationTemp`, `CondensateTemp` | Activa | 3 temperaturas de cambio de fase (`°C`). |
| Recalentamiento (*Superheat*) y Subenfriamiento (*Subcooling*) | `hmux0/RunDataSuperheat`, `calculated/Subcooling` (prioriza `SubcoolingTemp`) | Activa | 2 indicadores de salud del ciclo frigorífico (`°C`). |
| Integral de energía del compresor | `hmux0/RunDataEnergyIntegral` *(fb: `EnergyIntegral`)* | Activa | Integral térmica (`°min`) que gobierna arranques y paradas. |
| Consigna de impulsión del compresor | `hmux0/RunDataFlowTempDesired` | Activa | Temperatura objetivo efectiva en la unidad exterior (`°C`). |
| Potencia térmica interna lado agua | `hmux0/RunDataHeatOutput` | Activa | Potencia térmica estimada internamente por la bomba (`kW`). |
| Frecuencia (RPS) y Modulación del compresor (%) | `hmux0/RunDataCompressorSpeed`, `StateCompressor` | Activa | Régimen instantáneo del inverter (`rps` y `%`). |
| Velocidad ventilador 1 / Velocidad ventilador 2 | `hmux0/RunDataFan1Speed`, `RunDataFan2Speed` | Vent. 1 Activa · Vent. 2 Deshabilitada | Revoluciones del/los ventilador(es) (`rpm`). |
| Posición absoluta válvula de expansión (EEV) | `hmux0/RunDataEEVPositionAbs` | Activa | Apertura de la válvula de expansión electrónica (`steps`). |
| Consigna de impulsión y Modo solicitados (`SetMode`) | `hmux0/SetMode` | Activa | Vista pasiva de la consigna y modo enviados por el regulador a la bomba. |

#### Sensores Binarios, Estadísticas de Vida y Salud de `ebusd`

| Entidad | Plataforma | Origen eBUS | Por defecto | Descripción |
| :--- | :--- | :--- | :--- | :--- |
| Compresor en marcha | `binary_sensor` | `hmux0/StateCompressor` | Activa | `on` mientras el compresor está activo. |
| Bomba de recirculación ACS | `binary_sensor` | `hmux0/StatusCirPump` | Activa | `on` mientras está activa la orden del regulador al relé de recirculación ACS (`b5 12 00`); refleja la orden en bus siempre que `MultiRelaySetting=circulation`, aunque no haya bomba física conectada (permanece `on` de forma continua si `HwcOpMode=day`). |
| Desescarche activo (Defrost) | `binary_sensor` | `hmux0/HMUStatusCode` | Activa | `on` durante el desescarche (`S.516` / `PowerStatus` modo 4). |
| Integración de energía activa | `binary_sensor` | `hmux0/PowerStatus` | Activa | `on` durante ciclos activos de calor, frío, ACS o desescarche. |
| Válvula inversora de 4 vías | `binary_sensor` | `hmux0/RunDataFourWayValve` | Activa (Diag) | Estado en vivo de la válvula inversora (refrigeración / desescarche). |
| Corte por alta presión | `binary_sensor` | `hmux0/RunDataHighPressureSwitch` | Activa (Diag) | Presostato de seguridad NC (`off`/OK cerrado; `on`/Problema si salta el corte). |
| Fallo activo del sistema | `binary_sensor` | `Currenterror` + `HMUStatusCode` agregados | Activa (Diag) | `on` si cualquier placa (exterior, regulador, hidráulica, VR 70/71) reporta fallo. |
| Alerta de salud del sistema | `binary_sensor` | `calculated/SystemHealthAlert` | Activa (Diag) | Alerta unificada (fallos, presión fuera de rango o caída eBUS > 90 s). |
| Consumo eléctrico calefacción / ACS (Unidad exterior) | `sensor` | `hmux0/PrEnergyElectricHc`, `PrEnergyElectricHwc` | Condicional (`HMUX0`, Diag) | Contadores Wh exclusivos de la unidad exterior. |
| Contadores de vida útil `RunStats*` (26 sensores) | `sensor` | `hmux0/RunStats*` *(fb: `Compressor*`)* | Activa (Diag) · Vent. 2, Cárter y Relé seguridad Deshabilitados | Horas y arranques/conmutaciones de unidad exterior, compresor (total y por modo), modos calefacción/ACS/refrigeración, válvula 3 vías, válvula 4 vías, bomba primaria, ventiladores 1/2, bandeja de condensados, resistencia auxiliar (`D.074`), más contadores opcionales de resistencia de cárter y relé de seguridad del compresor (sondeo opcional cada 6 h si se habilitan). |
| Recalentamiento objetivo y Subenfriamiento objetivo | `sensor` | `hmux0/RunDataSuperheatTarget`, `SubcoolingTargetTemp` *(en `HMU`: `RunDataSubcoolingTarget`)* | Deshabilitada (Diag) | 2 consignas objetivo del ciclo frigorífico (`°C`), sondeadas en vivo bajo demanda solo si se habilitan. |
| Límite de corriente del inversor | `sensor` | `hmux0/RunDataInverterCurrentLimit` | Deshabilitada (Diag) | Límite de intensidad del inversor exterior (`A`), sondeado cada 6 h solo si se habilita. |
| Modulación bomba primaria | `sensor` | `hmux0/BuildingPumpModulation` | Deshabilitada (Diag) | Modulación fina de la bomba primaria (`%`, `HMUX0`). |
| SCOP calefacción / ACS (mes y total, bomba) | `sensor` | `hmux0/RunDataScop*` *(fb: `CopHcMonth`/`CopHwcMonth`, `CopHc`/`CopHwc`)* | Deshabilitada (Diag) | 4 contadores SCOP calculados en hardware (`HMUX0` + fallback mensual/total en `HMU00`). El firmware devuelve `1.0` como valor centinela «sin datos» en modos que nunca han producido (p. ej. una máquina sin ACS). |
| Señal del bus eBUS y Estado del servicio `ebusd` | `binary_sensor` | `global/signal`, `global/running` | Activa (Diag) | Presencia de señal física en el bus y estado del demonio `ebusd`. |
| Estado de salud del bus eBUS y Problema de comunicación eBUS | `sensor`, `binary_sensor` | `global/ebus_bus_health` (watchdog pasivo) | Activa (Diag) | Salud RX/TX sin tráfico extra (`ok`, `tx_degraded`, `rx_stalled`, `no_signal`, `daemon_offline`) + alerta `problem` con contadores de error TX, antigüedad RX/TX, `max_symbol_latency_ms` y `max_arbitration_us`. |
| Tiempo activo / Versión / Estado de escaneo `ebusd` | `sensor` | `global/uptime`, `version`, `scan` | Activa (Diag) | Metadatos básicos MQTT del servicio `ebusd`. |
| Tasa de símbolos / Reconexiones / Maestros / Latencia arbitraje / Latencia símbolo / CSV pendiente | `sensor` | TCP `info` (`global/*`) | Condicional (TCP, Diag) | 6 métricas físicas del bus cuando eBUSd TCP está habilitado (`Latencia de arbitraje` muestra `ms` con 2 decimales + atributos `max_arbitration_us`/`max_symbol_latency_ms`; `Latencia de símbolo` expone `max symbol latency` en `ms`). |
| Recargar archivos CSV y Reiniciar escaneo de dispositivos | `button` | TCP `reload` / `scan config` | Condicional (TCP, Diag) | 2 botones de mantenimiento cuando eBUSd TCP está habilitado. |

---

### 3.2 Regulador de Clima (`15.*` — `MiPro Sense` / `sensoCOMFORT 720`)

#### Confort y Control Principal

| Entidad | Plataforma | Origen eBUS | Por defecto | Descripción |
| :--- | :--- | :--- | :--- | :--- |
| Climatización Zona 1 | `climate` | `bass3/Z1*` + doble cerrojo frío | Activa | Termostato principal: `off`/`heat`/`cool`/`auto`, presets (`comfort`, `eco`, `boost`, `away`), filtro de centinelas y Quick Veto de calor y frío persistido. |
| Agua Caliente Sanitaria (ACS) | `water_heater` | `bass3/Hwc*` | Activa | Control de ACS (`off`, `eco`/auto, `performance`/continuo, `boost` inteligente con restauración automática). |
| ACS Puntual (Boost) | `switch` | `bass3/HwcSFMode` + *latch* | Activa | Lanza una carga puntual forzada de ACS y restaura la consigna previa al acabar. |
| Autorización temporada de frío (Cerrojo 1) | `switch` | `bass3/CoolingStartDate` / `EndDate` | Activa | Abre o cierra el Cerrojo 1 hardware (ventana de fechas de refrigeración). |
| Modo Ausencia | `switch` | `bass3/Holiday*` | Activa | Activa o cancela el modo vacaciones con las fechas configuradas. |
| Ventilación intensiva (30 min) | `switch` | `bass3/Z1SFMode` (`ventilation`) | Activa | Activa la función de ventilación intensiva durante 30 min con cuenta atrás. |
| Modos de operación (Calefacción Z1 / Refrigeración Z1 / ACS) | `select` | `bass3/Z1OpMode`, `Z1OpModeCooling`, `HwcOpMode` | Activa | Selectores directos (`off`, `auto`, `day`, `night`). |
| Fechas de inicio y fin (Ausencia y Refrigeración) | `datetime` | `bass3/Holiday*`, `Cooling*Date` | Activa | 4 selectores de fecha/hora para vacaciones y temporada de frío. |
| Día y hora de protección antilegionela | `select` / `time` | `bass3/HwcLegionellaDay`, `HwcLegionellaTime` | Activa (Config) | Programación semanal de desinfección térmica. |
| Consignas de Zona 1 y ajuste de Quick Veto | `number` | `bass3/Z1*`, `HwcTempDesired`, `HolidayTemp` | Activa | Consignas noche/manual de calor y frío, temperatura/duración de Quick Veto, deltas de incremento/reducción Quick Veto (`±K`), consigna ACS y ausencia. |
| Curva de calefacción y ajustes de instalador (19 `number`, 4 `select`/`switch`) | `number` / `select` / `switch` | `bass3/Hc1*`, `Hwc*`, `Bivalence*`, `DewPoint*`, `BufferChargeOffset`, etc. | Activa (Config) | Curva de calefacción, `ExcessTemp`, límites mín./máx. de impulsión, límite verano, puntos de bivalencia, histéresis/offset/tiempo máx./bloqueo ACS, punto de rocío, curva adaptativa, carga paralela, control por temp. ambiente, reducción nocturna, offset sonda exterior, calefacción continua y antihielo. |
| Apagado global del sistema (Instalador) | `switch` | `bass3/GlobalSystemOff` | Deshabilitada (Config) | **Precaución:** apaga toda la instalación (todas las zonas + ACS). |

#### Telemetría del Regulador, Horarios, Sondas Opcionales y Solar (`sensor` / `binary_sensor` / `calendar`)

| Entidad | Plataforma | Origen eBUS | Por defecto | Descripción |
| :--- | :--- | :--- | :--- | :--- |
| Estado operativo del sistema y Diagnóstico de errores activos | `sensor` | `bass3/SystemOperatingState`, `Currenterror` | Activa | Estado global y errores activos del regulador. |
| Presión de agua del circuito | `sensor` | `bass3/WaterPressure` *(fb: `08/FlowPressure`, `08/RunDataWaterPressure`, `08/Status07`, `76.vwzio`)* | Activa | Presión hidráulica de la instalación (`bar`). |
| Temperatura exterior mostrada y media (24h) | `sensor` | `bass3/DisplayedOutsideTemp`, `OutsideTempAvg` *(fb: `broadcast/OutsideTempAvg`)* | Activa | Temperatura exterior instantánea y media móvil de 24 h (`°C`). |
| Temperatura ambiente, Humedad y Consigna efectiva Zona 1 | `sensor` | `bass3/Z1RoomTemp`, `Z1RoomHumidity`, `Z1ActualRoomTempDesired` | Activa | Clima de Zona 1 y consigna efectiva filtrada (`°C` / `%`). |
| Temperatura de impulsión y Consigna calculada Circuito 1 | `sensor` | `bass3/Hc1FlowTemp`, `Hc1ActualFlowTempDesired` | Activa | Impulsión real del circuito 1 y consigna de la curva (`°C`). |
| Temperatura depósito ACS (SP1) e impulsión ACS | `sensor` | `bass3/HwcStorageTemp`, `HwcFlowTemp` | Activa | Sonda principal del acumulador ACS y consigna de impulsión ACS (`°C`). |
| Impulsión del sistema, Depósito de inercia (Sup./Inf.) y Depósito ACS (Sup./Inf.) | `sensor` | `bass3/SystemFlowTemp`, `HcStorageTempTop/Bottom`, `HwcStorageTempTop/Bottom` | **Auto** | 5 sondas NTC opcionales (`VF1`, depósito de inercia, ACS estratificado); se auto-habilitan pasivamente si hay sonda conectada. |
| Estados de Zona 1 / ACS y Esquema hidráulico | `sensor` | `bass3/Z1Status`, `HwcStatus`, `HydraulicScheme` | Activa | Estados de circuito y código de esquema hidráulico activo (p. ej. `8`, `11`). |
| Contadores de tiempo restante (4 sensores) | `sensor` | `HolidayEndDate`, `CoolingEndDate`, `calculated` | Activa | Días restantes de Ausencia/Refrigeración; minutos restantes de Quick Veto y Ventilación intensiva. |
| Bomba Circuito 1, Demanda calor Z1, Cerrojo 1 frío, Ciclo frío broadcast y Franja horaria calor/frío | `binary_sensor` | `bass3/Hc1PumpStatus`, `Z1HeatingState`, `CoolingReleaseStatus`, `broadcast/CoolingStatus`, `Z1*TimeSlotActive` | Activa · Franja frío Deshabilitada | Indicadores en vivo de bomba de circuito 1 en marcha, demanda, autorización de frío y franja horaria activa. |
| Mantenimiento pendiente y Fecha de próximo mantenimiento | `binary_sensor` / `sensor` | `bass3/MaintenanceDue`, `MaintenanceDate` | Activa (Diag) | Aviso de revisión (con atributo `next_maintenance_date`) y fecha localizada. |
| Conexión del gateway de internet | `binary_sensor` | `bass3/GatewayLpcSignal` *(fb: `AppSessionStatus`)* | Activa (Diag) | Presencia activa de pasarela cloud/EEBUS (atributo `lpc_signal`). |
| ACS habilitado (`VRC 700` / `MiPro`) | `binary_sensor` | `700/HwcEnabled` *(o `b7s/HwcEnabled`)* | Condicional (`VRC 700`, Diag Deshabilitada) | Indica si el acumulador de ACS está habilitado en la configuración de `VRC 700` / `MiPro` / `MiPro R` (sondeo opcional cada 6 h solo si se habilita). |
| Diagnósticos del regulador (Tipo circuito, Adaptación curva, Mezcladora, Relé/Entrada multifunción) | `sensor` | `bass3/Hc1CircuitType`, `Hc1HeatCurveAdaption`, `Hc1MixerMovement`, `MultiRelaySetting`, `MultiInputSetting` | Activa (Diag) | Parámetros de configuración detectados en la centralita (`MultiRelaySetting` cubre `circulation`, `dryer`, `zone`, `legiopump`, `not_connected` y `cool`). |
| Resúmenes de programación semanal (5 sensores) | `sensor` | `bass3/*Timer_*` | Activa | Resumen legible de los horarios de Calefacción Z1, ACS, Refrigeración, Recirculación y Modo Silencioso. |
| Calendarios de horarios (5 calendarios) | `calendar` | Caché local `b5 55` / `b5 24` | Calefacción/ACS/Frío Activos · Circulación/Silencio Deshabilitados | Proyección de solo lectura en Calendarios de HA (sin tráfico extra en el bus). |
| Contadores de energía del regulador (6 activos + 14 deshabilitados) | `sensor` | `bass3/PrEnergySum*`, `Yield*` | Mes actual/pasado y total HC/HWC Activos · Anuales/Totales/Frío/Ambiental Deshabilitados | Históricos internos del regulador (los deshabilitados se sondean cada 6 h bajo demanda). |
| Entidades de Solar Térmica (7 entidades) | `binary_sensor` / `sensor` | `bass3/Solar*` | **Auto** | Bomba solar, temperaturas (colector, aporte, acumulador sup./inf.), horas y rendimiento; se auto-habilitan si llega telemetría solar. |

---

### 3.3 Extensiones Multizona (Zonas 2 y 3)

Solo se crean cuando configuras **2 o 3 circuitos de calefacción** (`heating_circuits >= 2` — en 1 zona generan 0 entidades y 0 tráfico). Cada zona secundaria (`n = 2` o `3`) añade:
- **1 `climate`**: `Climatización Zona {n}` (calefacción/refrigeración, presets, Quick Veto calor y frío persistido).
- **12 `sensor`**: temperatura y humedad ambiente, consigna efectiva, impulsión y consigna calculada del circuito, estado zona/circuito, tipo de circuito, mapeo de zona, adaptación de curva, movimiento mezcladora, tiempo restante de Quick Veto, más **2 sensores resumen de horario** (calefacción y refrigeración).
- **4 `binary_sensor`**: `Hc{n}PumpStatus`, `Demanda calor Zona {n}`, `Franja horaria calefacción` y `Franja horaria refrigeración` (esta última deshabilitada por defecto).
- **13 `number`**: curva, `ExcessTemp`, mín./máx. impulsión calor y mín. frío, límite verano, offset rocío, consignas noche/manual calor y frío, temperatura y duración Quick Veto.
- **4 `select`**: modo calefacción/refrigeración, reducción nocturna y control por temp. ambiente.
- **2 `switch`**: vigilancia punto de rocío y refrigeración habilitada.
- **2 `calendar`**: Calendario Calefacción y Refrigeración de Zona `{n}` (si están activos los calendarios).

---

### 3.4 Interfaz Hidráulica (`76.vwzio*` / `76.vwz`)

| Entidad | Plataforma | Origen eBUS | Por defecto | Descripción |
| :--- | :--- | :--- | :--- | :--- |
| Estado circuito secundario y Estado en ACS | `sensor` | `vwzio/SecondaryCircuitStatus` *(fb: `Status01`)* | Activa | Modo operativo en vivo del módulo hidráulico (`standby`, `heating`, `cooling`, `dhw`, etc.) decodificado de `pump_mode` y `valve_mode` (`b512 0f` pasivo cada 10 s). |
| Bomba de circuito secundario (MA1) | `binary_sensor` | `vwzio/SecondaryCircuitStatus` (`pump_mode` bit 0) | Activa | Estado en vivo de la salida de bomba secundaria del módulo hidráulico (`MA1`, p. ej. bomba de intercambiador / inercia). |
| Válvula diversora ACS de 3 vías (UV1) | `binary_sensor` | `vwzio/SecondaryCircuitStatus` (`valve_mode`) | Activa | Estado en vivo de la válvula diversora de 3 vías (`UV1`: `on` = carga ACS `valve_mode=2`, `off` = calefacción `valve_mode=1`). |
| Estado SG Ready / EVU | `sensor` | `vwzio/SecondaryCircuitStatus` | Activa | Contactos de red eléctrica (`normal`, `pv_boost`, `evu_lock`, `evu_lock_pv_boost`); neutro en Split `VWZ00`. |
| Diagnóstico de errores activos | `sensor` | `vwzio/Currenterror` | Activa | Código(s) de error de la placa hidráulica, o `OK`. |
| Potencia eléctrica instantánea | `sensor` | `vwzio/PowerStatus` | Activa | Consumo instantáneo de la electrónica interior y resistencia de apoyo (W). Nota: las placas `VWZIO` suelen reportar un consumo fijo en reposo de `~3 W` (`~72 Wh/día`, `~26 kWh/año`) que también se acumula en `PrEnergyElectricHc` y `RunStatsHeaterEnergy` aunque la resistencia eléctrica no haya arrancado nunca. |
| Consumo eléctrico acumulado de resistencia de apoyo | `sensor` | `vwzio/RunStatsHeaterEnergy` | Activa | Energía eléctrica acumulada por la resistencia de apoyo (`kWh`). |
| Temperatura de impulsión de la resistencia de apoyo | `sensor` | `vwzio/RunDataHeaterFlowTemp` | Deshabilitada *(autoactivada si hay sonda)* | Temperatura de salida de la resistencia (`°C`); se habilita automáticamente si la sonda física devuelve una lectura finita (queda deshabilitada en módulos sin resistencia como `HPIM 7` / `VWZ AI`). |
| Consumo eléctrico calefacción / ACS (Módulo hidráulico) | `sensor` | `vwzio/PrEnergyElectricHc`, `PrEnergyElectricHwc` | Activa (Diag) | Contadores Wh del módulo hidráulico (sumados en los totales del sistema). |
| Horas y conmutaciones de resistencia de apoyo (Calefacción / ACS) | `sensor` | `vwzio/RunStatsHeaterHc`, `RunStatsHeaterHwc` | Activa (Diag) | 4 contadores diagnósticos de horas y ciclos de la resistencia eléctrica. |
| Potencia resistencia de apoyo | `sensor` | `vwzio/RunDataBackupHeaterPower` | Deshabilitada (Diag, autoactivada por sonda o `>= 100 W`) | Escalón de potencia eléctrica en vivo de la resistencia (`W`); se autohabilita junto con `vwzio_heater_flow_temp` si se detecta sonda física de resistencia, o de forma independiente si se observa potencia real (`>= 100 W`, ignorando `0 W` y los `5 W` en reposo de placas `HW=0504`). |
| Energía térmica calefacción / ACS (Módulo hidráulico) | `sensor` | `vwzio/PrEnergyThermalHc`, `PrEnergyThermalHwc` | Deshabilitada (Diag) | Contadores térmicos Wh internos del módulo hidráulico. |
| Límite de potencia y Potencia nominal máx. LPC (§14a EnWG) | `sensor` | Agregado `vwzio` + `hmux0/hmu` `LpcPowerLimit`, `LpcNominalPowerRange` | Deshabilitada (Diag, `Límite LPC` autoactivada si hay limitación activa) | 2 sensores agregados de limitación de potencia de red §14a EnWG (`W`, filtrando el centinela inactivo `655350 W`; `Límite de potencia LPC` se autohabilita *one-shot* si llega un recorte real `0 < W < 655350 W`). |

---

### 3.5 Termostato Inalámbrico (`04.netx3` / `f6.netx3` / `broadcast`)

Solo se crea cuando activas **Unidad de ambiente inalámbrica** (si se desactiva después en Reconfigurar, se eliminan las entidades `04_*` y el dispositivo sin uso, reasignando `Temperatura exterior difundida` y `Fecha y hora del sistema eBUS` al Controlador Climático para conservar sus `entity_id` e historial):

| Entidad | Plataforma | Origen eBUS | Por defecto | Descripción |
| :--- | :--- | :--- | :--- | :--- |
| Consigna en selector (Dial) del termostato inalámbrico | `sensor` | `04/RoomTempDial` | Activa | Lectura directa del dial giratorio difundida por el termostato (`°C`). |
| Consigna en termostato inalámbrico | `sensor` | `bass3/Z1ManualTemp` | Activa | Espejo estable de la consigna manual efectiva (`°C`). |
| Temperatura exterior difundida (Broadcast) | `sensor` | `broadcast/Outsidetemp` | Activa | Temperatura exterior en bruto del broadcast eBUS (`°C`). |
| Fecha y hora del sistema eBUS (Broadcast) | `sensor` | `broadcast/Vdatetime` *(fb: `Datetime`)* | Activa | Reloj maestro difundido en el bus. |

---

### 3.6 Módulo Mezclador (`52.vr_70` / `26.vr_71`)

Solo se crea cuando seleccionas **VR 70** o **VR 71** en la configuración:

| Entidad | Plataforma | Origen eBUS | Por defecto | Descripción |
| :--- | :--- | :--- | :--- | :--- |
| VR 70 Sondas S1–S6 | `sensor` | `vr_70/SensorData` | Activa (`VR 70`) | 6 sondas NTC de temperatura (`°C`). |
| VR 71 Sondas S1–S6 / S7–S11 | `sensor` | `vr_71/SensorData1`, `SensorData2` | S1–S6 Activas · S7–S11 Deshabilitadas (`VR 71`) | Hasta 11 sondas de temperatura NTC (`°C`), filtrando automáticamente sondas desconectadas. |
| VR 71 Señales S12–S13 (PWM) | `sensor` | `vr_71/SensorData2` (`s12`, `s13`) | Deshabilitadas (`VR 71`) | Ciclo de trabajo PWM (`%`; `100 %` = conectada y parada, `0 %` = desconectada) con atributo `connection_status` (`off` / `on` / `not_configured`). |
| Consigna Impulsión y Posición Mezcladora (MC1–MC3) | `sensor` | `vr_70/Mc1–2Operation`, `vr_71/Mc1–3Operation` | MC1 (VR 70) y MC1–2 (VR 71) Activas · MC2 (VR 70) y MC3 (VR 71) Deshabilitadas | Consigna de impulsión (`°C`) y posición de la válvula mezcladora (`%`) por circuito. |
| Bomba Circuito Mezclador (MC1–MC3) | `binary_sensor` | `vr_70/Mc1–2Operation`, `vr_71/Mc1–3Operation` | Igual que arriba | Estado en vivo (`on`/`off`) de cada bomba mezcladora. |
| VR 70 / VR 71 Error Activo | `sensor` | `vr_70/Currenterror`, `vr_71/Currenterror` | Activa (Diag) | Código(s) de fallo del mezclador, o `OK` (alimenta también `Fallo activo del sistema` y `Alerta de salud del sistema`). |

---

### 3.7 Depósito ACS con eBUS (`a2.big00`)

Solo se crea cuando activas **Depósito ACS con eBUS instalado (`uniSTOR exclusive / BIG00, a2`)** en la configuración o al reconfigurar (cero impacto si está desactivado):

| Entidad | Plataforma | Origen eBUS | Por defecto | Descripción |
| :--- | :--- | :--- | :--- | :--- |
| Temperatura superior | `sensor` | `big00/StorageTemps.top` | Activa (`BIG00`) | Sonda superior del depósito (`°C`, `b5 04 10`). |
| Temperatura inferior | `sensor` | `big00/StorageTemps.bottom` | Activa (`BIG00`) | Sonda inferior del depósito (`°C`, coincide con la pantalla del depósito). |
| Nivel de energía | `sensor` | `big00/EnergyLevel.level` | Activa (`BIG00`) | Nivel de energía almacenada (`%`, `b5 09 29 0c 00`, coincide con los puntos del display). |

> **Notas de detección y sondeo:** `BIG00` (`a2`) es un esclavo pasivo que no responde al escaneo broadcast inicial de eBUSd y no es sondeado ni por el regulador ni por la pasarela cloud. Con eBUSd TCP activo junto a esta opción, la integración ejecuta automáticamente un `scan a2` dirigido tras arrancar/recargar eBUSd (con cooldown) y sondea `StorageTemps` + `EnergyLevel` cada `fallback_poll_interval` segundos (por defecto `300 s`, omitido si ya llegó telemetría fresca). En modo solo MQTT, ejecuta `ebusctl scan a2` tras arrancar/recargar eBUSd para cargar `vaillant/a2.big00.csv`.
