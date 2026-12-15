# Guía de Instalación

[🇬🇧 Read in English](installation.md) | **🇪🇸 Español**

Esta guía cubre la instalación completa: adaptador físico, configuración de `ebusd`, instalación de la integración y verificación inicial. Reserva entre 30 y 45 minutos.

---

## 1. Requisitos Previos

1. **Adaptador eBUS físico** conectado en paralelo a los terminales eBUS de 2 hilos (`+`/`-`, insensible a la polaridad) de tu bomba de calor, módulo hidráulico o regulador de pared - por ejemplo, el [eBUS Adapter Shield v5 / C6](https://adapter.ebusd.eu/) (Ethernet, Wi-Fi o USB).
2. **Demonio `ebusd` (v23.2 o superior)** ejecutándose como el Add-on eBUSd de Home Assistant o como servicio Linux / contenedor Docker independiente, conectado a tu broker MQTT con `--mqttjson` activado.
3. **Home Assistant (`2024.12.0` o superior, la versión mínima declarada a HACS)** con la [integración MQTT](https://www.home-assistant.io/integrations/mqtt/) instalada y conectada al mismo broker MQTT que `ebusd`.

### Cableado Físico y Coexistencia

eBUS es un bus serie diferencial de 2 hilos y 24 V que conecta todos los equipos de calefacción en paralelo. Puedes conectar el adaptador en cualquier punto accesible del bus (estación hidráulica interior, unidad exterior o regulador de pared).

<p align="center">
  <img src="images/ebus_wiring_diagram_es.svg" alt="Diagrama de cableado eBUS" width="900">
</p>

> **Seguridad:** desconecta la alimentación eléctrica antes de abrir el armario eléctrico de cualquier unidad y sigue el manual de instalación de tu equipo. Si no tienes confianza para trabajar dentro de la unidad, deja que un instalador cualificado conecte el adaptador. El esquema de terminales descrito abajo está documentado sobre una placa interior Saunier Duval GeniaSet / Vaillant uniTOWER (ver foto); otros modelos pueden variar, así que comprueba el manual de tu unidad.

**Notas de cableado para la placa documentada:**

- **Terminal `BUS (+ / -)` (regleta roja):** destinado a accesorios del sistema; la pasarela cloud oficial (`myVAILLANT connect` / `MiGo Link`) suele conectarse aquí. Puedes conectar el adaptador eBUS en paralelo en este mismo puerto (crimpando dos hilos en el mismo terminal o con conectores de palanca WAGO 221).
- **Terminal `X25 (A / B)` (regleta naranja):** aquí llega la línea de comunicación de la unidad exterior. En la placa documentada, `BUS` y `X25` están interconectados en las pistas de la PCB; verifícalo en tu propia unidad antes de tratar los dos puertos como equivalentes.
- **Polaridad:** la especificación eBUS es insensible a la polaridad (los equipos rectifican la línea internamente), así que invertir `+`/`-` (o `A`/`B`) no daña el bus.
- **Coexistencia con la pasarela oficial:** si tienes `myVAILLANT connect` o `MiGo Link`, no la retires. La integración captura pasivamente la telemetría que solicita, lo que reduce la utilización del bus.

<details>
<summary>📸 <b>Fotografía de una Instalación Real (Placa Hidráulica Interior)</b></summary>
<br>

<p align="center">
  <img src="images/real_installation_pcb.jpg" alt="Foto de instalación real en la unidad interior" width="650">
  <br>
  <em>Instalación real dentro del armario eléctrico de un Saunier Duval GeniaSet / Vaillant uniTOWER. El eBUS Adapter C6 se alimenta por USB-C en la parte inferior, conectado en paralelo con la pasarela oficial MiGo Link en el terminal rojo <code>BUS</code>, mientras el bus de la unidad exterior entra por el conector naranja <code>X25 (A/B)</code>.</em>
</p>

</details>

---

## 2. Desplegar los Archivos CSV de ebusd

> **¿Por qué son obligatorios los CSV incluidos?**
> Las definiciones CSV que `ebusd` distribuye por defecto son anteriores a estas placas de bombas R290 y no incluyen la mayoría de sus mensajes. Los CSV de [`ebusd-configuration/`](../ebusd-configuration/) definen los registros de las placas `08.hmux0`/`08.hmu`/`08.hmu.HW5103`, `15.bass2`/`bass3`/`basv2`/`basv3`/`ctls2`/`ctls3`/`ctlv2`/`ctlv3`, `76.vwzio`/`76.vwzio.HW0504`, `52.vr_70` y `04.netx3`/`f6.netx3`/`f6.netx2`, y se apoyan principalmente en la captura pasiva de tramas para mantener bajo el tráfico del bus: el medio eBUS funciona a 2400 baudios y se comparte con el regulador de pared, así que cada registro sondeado activamente compite con el tráfico normal del sistema.

Copia los archivos CSV en el directorio de configuración de `ebusd` respetando exactamente esta estructura:

```text
<raiz-config-ebusd>/en/
├── broadcast.csv              <-- DEBE ir en la raíz de en/ (NUNCA dentro de vaillant/)
└── vaillant/
    ├── 04.netx3.csv           <-- Receptor del termostato inalámbrico (NETX3)
    ├── 08.hmu.csv             <-- Placa unidad exterior (variantes internacionales / HMU00)
    ├── 08.hmu.HW5103.csv      <-- Placa unidad exterior (prioridad para HW=5103)
    ├── 08.hmux0.csv           <-- Placa unidad exterior (aroTHERM plus / GeniaAir Max)
    ├── 15.720.csv             <-- Regulador climático (sensoCOMFORT Gen 1 VRC 720, ID=72000)
    ├── 15.bass2.csv           <-- Regulador climático (MiPro Sense RF SRC 720f/2)
    ├── 15.bass3.csv           <-- Regulador climático (MiPro Sense RF SRC 720f/3)
    ├── 15.basv2.csv           <-- Regulador climático (sensoCOMFORT RF VRC 720f/2)
    ├── 15.basv3.csv           <-- Regulador climático (sensoCOMFORT RF VRC 720f/3)
    ├── 15.ctls2.csv           <-- Regulador climático (MiPro Sense cableado SRC 720/2)
    ├── 15.ctls3.csv           <-- Regulador climático (MiPro Sense cableado SRC 720/3)
    ├── 15.ctlv2.csv           <-- Regulador climático (sensoCOMFORT cableado VRC 720/2)
    ├── 15.ctlv3.csv           <-- Regulador climático (sensoCOMFORT cableado VRC 720/3)
    ├── 26.vr_71.csv           <-- Módulo opcional mezclador / expansión solar VR 71 / FM5 / RED-5 (hasta 3 circuitos)
    ├── 52.vr_70.csv           <-- Módulo opcional mezclador / expansión solar VR 70 / FM3 / RED-3 (hasta 2 circuitos)
    ├── 76.vwzio.csv           <-- Módulo hidráulico / torre (HW=5103 y respaldo genérico)
    ├── 76.vwzio.HW0504.csv    <-- Módulo hidráulico / torre (prioridad para HW=0504)
    ├── f6.netx2.csv           <-- Tramas pasivas de la pasarela sensoNET VR 921 (NETX2)
    └── f6.netx3.csv           <-- Tramas RF pasivas del termostato inalámbrico / pasarela (NETX3)
```

### Opción A: Add-on eBUSd de Home Assistant ([LukasGrebe/ha-addons](https://github.com/LukasGrebe/ha-addons))

**Instalación / actualización rápida en 1 línea (recomendada):** ejecuta este comando desde **Terminal & SSH** o **Studio Code Server** en Home Assistant (detecta automáticamente `/app_configs/*_ebusd/ebusd-configuration/en` en HA 2026+ y `/addon_configs/*_ebusd/ebusd-configuration/en` en versiones anteriores o *Advanced SSH*, hace copia de seguridad de los archivos modificados y nunca toca otros CSV propios):

```bash
curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh
```

> Puedes ejecutar exactamente el mismo comando cuando salga una nueva versión con mejoras en los CSV. Usa `sh -s -- --main` para descargar cambios aún no publicados de `main`, o `sh -s -- --help` para ver todas las opciones (`--dir`, `--version`, `--dry-run`, `--reload`).

**O instalación manual:**

1. Copia `ebusd-configuration/broadcast.csv` a:
   `/app_configs/b4d7ad18_ebusd/ebusd-configuration/en/broadcast.csv` *(o `/addon_configs/b4d7ad18_ebusd/...` en HA anterior / Advanced SSH)*
2. Copia todos los archivos de `ebusd-configuration/vaillant/*.csv` a:
   `/app_configs/b4d7ad18_ebusd/ebusd-configuration/en/vaillant/` *(o `/addon_configs/b4d7ad18_ebusd/...`)*
3. Configura el add-on (**Ajustes → Add-ons → eBUSd → Configuración**):
   - **Desactiva el interruptor "Seed HA MQTT integration config (only needed once)"** (`seed_mqtt_cfg: false`).
     > Cuando está activo, el add-on inyecta su archivo `mqtt-hassio.cfg` con `filter-seen = 5`, que sondea un amplio conjunto de registros antiguos cada 16 minutos y crea un gran número de entidades MQTT sin gestionar en Home Assistant. Con el interruptor desactivado, el sondeo queda controlado exclusivamente por las definiciones CSV de este repositorio.
     >
     > Si el add-on ya funcionó antes con esta opción activada, borra los dispositivos `ebusd` huérfanos en **Ajustes → Dispositivos y Servicios → MQTT**.
   - **Añade estos argumentos de arranque en `commandline_options` (uno por entrada):**
     ```text
     --mqttjson
     --configpath=/config/ebusd-configuration/en
     --scanconfig
     --accesslevel=*
     --mqtttopic=ebusd/%circuit/%name
     --mqttvar=filter-direction=r|u|^w
     ```
     > **No olvides `--mqttjson` explícitamente.** El add-on solo lo añade automáticamente mientras el interruptor de seed está activado; al desactivarlo, debes añadirlo tú o `ebusd` publicará valores planos que la integración no puede interpretar.
     >
     > Qué hace cada flag:
     > - `--mqttjson`: publica los mensajes en JSON (`{"value": ...}`), requerido por el coordinador.
     > - `--configpath`: carga los CSV de este repositorio en lugar de los por defecto en línea.
     > - `--scanconfig`: sondea el bus al arrancar y vincula los circuitos (`08`, `15`, `76`, `52`, `26`, `04`, `f6`) con sus CSV.
     > - `--accesslevel=*`: permite leer y escribir parámetros de nivel instalador (curvas de calefacción, puntos de bivalencia, límites).
     > - `--mqtttopic=ebusd/%circuit/%name`: estructura los topics por circuito y mensaje (coincide con el formato por defecto de `ebusd`).
     > - `--mqttvar=filter-direction=r|u|^w`: habilita las escrituras (`^w`) para consignas, modos y curvas.
     >
     > `--pollinterval` se omite a propósito para que `ebusd` mantenga su ciclo por defecto de 5 segundos, que coincide con las prioridades de lectura de los CSV (`r1`/`r2`/`r9`). `--enablehex` solo es necesario si piensas usar la acción de diagnóstico opcional `send_hex_command`.
     >
     > **¿Usas un adaptador eBUS por Wi-Fi (`ens:`)?** `ebusd` aplica `--latency=10` ms por defecto en dispositivos de red, un margen demasiado justo ante el *jitter* de Wi-Fi en 2,4 GHz que puede provocar `ERR: read timeout`, `ERR: SYN received` o comandos descartados. Añade `--latency=50` en `commandline_options` (hasta `80`–`100` en redes Wi-Fi saturadas; mantén `--pollinterval` en su valor por defecto de 5 s). En adaptadores por Ethernet o USB no hace falta.

   <p align="center">
     <img src="images/ebusd_addon_config.png" alt="Configuración del add-on eBUSd en Home Assistant con seed_mqtt_cfg desactivado y commandline_options" width="750">
     <br>
     <em>Configuración de referencia en la interfaz del Add-on eBUSd: <b>Seed HA MQTT integration config</b> desactivado (en rojo) y flags necesarios en <b>Additional ebusd options</b> (más opciones opcionales de broker MQTT externo y registro SQLite de telegramas).</em>
   </p>

   - **Configuración equivalente en YAML** (**⋮ → Editar en YAML**):
     ```yaml
     network_device: ens:<IP_ADAPTADOR>:9999
     seed_mqtt_cfg: false
     commandline_options:
       - --mqttjson
       - --mqtthost=<IP_BROKER>        # Opcional: solo si usas un broker MQTT externo (sin espacios tras '=')
       - --mqttport=1883               # Opcional: puerto del broker MQTT externo
       - --mqttuser=<USUARIO_MQTT>     # Opcional: usuario del broker MQTT externo
       - --mqttpass=<CLAVE_MQTT>       # Opcional: contraseña del broker MQTT externo
       - --mqttvar=filter-direction=r|u|^w
       - --accesslevel=*
       - --configpath=/config/ebusd-configuration/en
       - --scanconfig
       - --latency=50                  # Recomendado para adaptadores por Wi-Fi (ens:); omitir en Ethernet/USB
       - --enablehex                   # Opcional: solo necesario para send_hex_command
     sqlite_db: /config/telegrams.db   # Opcional: guarda los telegramas eBUS para diagnóstico
     sqlite_retention_days: 10
     ```
     > Si usas el add-on local de Mosquitto de Home Assistant, `--mqtthost`, `--mqttport`, `--mqttuser` y `--mqttpass` se obtienen automáticamente del servicio MQTT del Supervisor y pueden omitirse. Si los indicas manualmente (por ejemplo para un broker externo), **no pongas espacios después del signo `=`**.
4. Reinicia el add-on `eBUSd` y comprueba en su registro que los circuitos `08.hmux0` (o `08.hmu`), `15.bass3` (o tu variante de regulador `15.720` / `15.bass2` / `15.basv2` / `15.basv3` / `15.ctls2` / `15.ctls3` / `15.ctlv2` / `15.ctlv3`), `76.vwzio` y (si existe) `52.vr_70` o `26.vr_71` se cargan tras el escaneo del bus.

### Opción B: ebusd independiente en Linux / Docker

**Instalación / actualización rápida en 1 línea (recomendada):**

```bash
# Detecta automáticamente /etc/ebusd/en (o pasa -d /ruta/a/tu/volumen/en):
curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sudo sh
```

**O instalación manual:**

1. Copia `ebusd-configuration/broadcast.csv` a `/etc/ebusd/en/broadcast.csv` (o tu volumen Docker mapeado).
2. Copia `ebusd-configuration/vaillant/*.csv` a `/etc/ebusd/en/vaillant/`.
3. Añade a `/etc/default/ebusd` (`EBUSD_OPTS`) o al comando de tu `docker-compose.yml` (mantén las comillas: sin ellas el intérprete de comandos interpreta `|` y `*`):
   ```text
   --configpath=/etc/ebusd/en --scanconfig '--accesslevel=*' --mqttjson '--mqtttopic=ebusd/%circuit/%name' '--mqttvar=filter-direction=r|u|^w' --mqtthost=<IP_BROKER> --mqttport=1883 --mqttuser=<USUARIO> --mqttpass=<CLAVE>
   ```
4. Reinicia `ebusd` (`sudo systemctl restart ebusd` o `docker compose restart ebusd`).

### Opción C (Opcional): Actualización Automática de CSV tras cada Actualización de HACS (`shell_command`)

Como las actualizaciones de HACS nunca sobrescriben archivos fuera de `custom_components/`, puedes automatizar la actualización de los CSV directamente desde Home Assistant para que `ebusd` quede sincronizado solo tras cada nueva versión:

- **Nota importante sobre contenedores en HAOS:** `shell_command` se ejecuta dentro del contenedor `homeassistant`, que tiene acceso a `/share` (y `/config`) pero **no** puede acceder a `/app_configs/b4d7ad18_ebusd` (`/addon_configs/b4d7ad18_ebusd`). El add-on de eBUSd (`LukasGrebe/ha-addons`) monta `/share` con lectura/escritura, así que guardar los CSV en `/share/ebusd-configuration/en` permite que **tanto Home Assistant como eBUSd** compartan la carpeta directamente sin usar SSH.
  1. Ejecuta una vez el instalador apuntando a `/share/ebusd-configuration/en`:
     ```bash
     curl -fsSL https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/main/scripts/install_ebusd_csvs.sh | sh -s -- -d /share/ebusd-configuration/en
     ```
  2. En las `commandline_options` del add-on de eBUSd, apunta `--configpath` a `/share/ebusd-configuration/en` y reinicia el add-on una vez.
  3. Añade un `shell_command` en `configuration.yaml` (el script detecta `/share/ebusd-configuration/en`, prueba automáticamente el hostname de tu add-on de eBUSd como `b4d7ad18-ebusd` o `2ad9b828-ebusd` para recargar en caliente sin reiniciar, y funciona tanto con versiones estables como con betas de HACS gracias a la plantilla opcional `{{ tag }}`):
     ```yaml
     shell_command:
       update_ebusd_csvs: >-
         sh -c 'curl -fsSL "https://raw.githubusercontent.com/R91g/arotherm-genia-ebusd/${1:-main}/scripts/install_ebusd_csvs.sh"
         | sh -s -- -d /share/ebusd-configuration/en --reload ${1:+-v "$1"}' _ '{{ tag | default("", true) }}'
     ```
  4. Importa en un clic el **[Blueprint oficial de Actualización Automática de CSV](../blueprints/automation/ebusd_csv_auto_update.yaml)** (sin escribir YAML de automatización; incluye notificación persistente, acciones personalizadas para móvil/Telegram y paso opcional de `{{ tag }}` para betas):

     [![Abre tu instancia de Home Assistant y muestra el diálogo de importación del blueprint.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FR91g%2Farotherm-genia-ebusd%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Febusd_csv_auto_update.yaml)

     *(O si prefieres configurarlo manualmente en YAML en lugar del blueprint:)*
     ```yaml
     alias: "eBUSd: Actualizar CSV automáticamente tras actualizar la integración"
     trigger:
       - trigger: state
         entity_id: update.arotherm_geniaair_ebus_update
         from: "on"
         to: "off"
     action:
       - action: shell_command.update_ebusd_csvs
         response_variable: csv_result
       - action: persistent_notification.create
         data:
           title: >-
             {{ "CSV de eBUSd actualizados" if csv_result.returncode == 0 else "Error al actualizar CSV de eBUSd" }}
           message: >-
             {{ csv_result.stdout if csv_result.returncode == 0 else (csv_result.stderr or csv_result.stdout) }}
     ```
- **¿Prefieres mantener los CSV en `/app_configs/b4d7ad18_ebusd` (`/addon_configs/b4d7ad18_ebusd`)?** Ejecuta el instalador en una línea desde la app **Terminal & SSH** cuando aparezca un aviso de Repair, o lánzalo por SSH desde `shell_command` si ya utilizas claves SSH hacia tu host o app de Terminal.

---

## 3. Instalar la Integración

### Método A: Marketplace de Home Assistant / HACS (Recomendado)

[![Abre tu instancia de Home Assistant y abre un repositorio dentro de la Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=R91g&repository=arotherm-genia-ebusd&category=integration)

O manualmente:

1. Abre **Ajustes → Marketplace** (Home Assistant 2026.11+) o **HACS** en la barra lateral (versiones anteriores).
2. Busca **`aroTHERM & GeniaAir (eBUS)`** (o `arotherm_genia_ebusd`).
3. Abre la tarjeta de la integración y pulsa **Instalar** / **Descargar**.
4. **Reinicia Home Assistant** para que Python cargue el nuevo componente.

> La integración está incluida en el catálogo por defecto, así que no necesitas añadir un repositorio personalizado.

### Método B: Manual

1. Descarga la última release (o clona este repositorio).
2. Copia la carpeta `custom_components/arotherm_genia_ebusd` en `/config/custom_components/`.
3. **Reinicia Home Assistant**.

---

## 4. Configurar en Home Assistant

La configuración se realiza íntegramente desde la interfaz; no hace falta editar `configuration.yaml`.

[![Abre tu instancia de Home Assistant y empieza a configurar una nueva integración.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=arotherm_genia_ebusd)

1. Ve a **Ajustes → Dispositivos y Servicios** (o usa el botón de arriba).
2. Pulsa **+ Añadir Integración** y busca **aroTHERM & GeniaAir (eBUS)**.
3. **Paso 1 - Confirmación de Requisitos Previos:** confirma que has copiado los CSV del repositorio, configurado los flags de `ebusd` y desactivado `seed_mqtt_cfg` (si usas el add-on de HA).
4. **Paso 2 - MQTT y Fabricante:**
   - **Prefijo de topic MQTT de ebusd:** por defecto `ebusd` (coincide con `--mqtttopic=ebusd/%circuit/%name`).
   - **Fabricante del equipo:** `Vaillant` o `Saunier Duval`.
5. **Paso 3 - Modelos de Hardware:**
   - **Unidad exterior (bomba de calor):** filtrada por marca (p. ej. `aroTHERM plus ES VWL 85/7.1 A 230V` o `GeniaAir Max ES 15`).
   - **Módulo hidráulico interior:** filtrado por marca (p. ej. `VWZ MEH 97/7`, `uniTOWER VIH QW 190/7`, `HPIM 7 230V`, `GeniaSet FEW/FIW 200-7`).
   - **Termostato inalámbrico (`04.netx3` / `f6.netx3` / `f6.netx2`):** actívalo si tienes una unidad de ambiente `sensoCOMFORT RF` / `MiPro Sense RF` o receptor RF `NETX2`/`NETX3`; desactívalo en instalaciones solo cableadas.
   - **Pasarela cloud oficial (`f1`):** actívala si hay una `myVAILLANT connect` / `sensoNET` / `MiGo Link` en el bus (escucha pasiva); desactívala en caso contrario (activa el sondeo `/get` de respaldo pausado).
   - **Circuitos de calefacción (`1`–`3`, por defecto `1`):** elige cuántas zonas de calefacción/refrigeración tiene tu instalación (autodetectado vía `Hc2CircuitType`/`Hc3CircuitType` si eBUSd TCP es accesible). En sistemas de 1 zona déjalo en `1` para tener cero entidades y cero tráfico extra.
   - **Módulo mezclador / expansión solar (`ninguno` / `VR 70` / `VR 71`):** selecciona **`VR 70 / FM3 / RED-3 (52.vr_70)`** (hasta 2 circuitos) o **`VR 71 / FM5 / RED-5 (26.vr_71)`** (hasta 3 circuitos) si dispones de él (autodetectado si eBUSd TCP es accesible).
6. **Paso 4 - Conexión TCP con eBUSd (Opcional):**
   - Si se detecta el add-on de eBUSd en Home Assistant o un demonio eBUSd local, el interruptor, el host (p. ej. `b4d7ad18-ebusd`) y el puerto (`8888`) aparecerán **autocompletados**.
   - Si `ebusd` corre en otro equipo/IP, puedes introducir su dirección y puerto aquí (se verifica antes de guardar) o simplemente **dejarlo desactivado** para usar solo MQTT. Siempre podrás activarlo o cambiarlo más adelante desde **Configurar** en las opciones de la integración.
7. Pulsa **Enviar**. La cola de hidratación escalonada rellena todos los registros en unos 60 segundos.

---

## 5. Verificación Inicial

- Algunas entidades pueden mostrar `Desconocido` durante los primeros 30-60 segundos: el coordinador espera `5,0 s` a los mensajes MQTT retenidos y luego solicita los registros que faltan de uno en uno (cada `0,8 s`) para proteger el bus. Es normal.
- Comprueba que aparecen tus dispositivos lógicos: **Unidad Exterior**, **Regulador Climático**, **Interfaz Hidráulica** y, si los activaste, **Termostato Inalámbrico**, **VR 70 / RED-3** o **VR 71 / FM5 / RED-5 (Módulo Mezclador / Expansión)**, y las entidades climáticas de **Zona 2 / Zona 3** configuradas.
- Verifica la salida JSON de MQTT con:
  ```bash
  mosquitto_sub -h <IP_BROKER_MQTT> -u <USUARIO> -P <CLAVE> -t "ebusd/#" -v
  ```
  Los payloads deben tener el formato `ebusd/hmux0/RunDataFlowTemp {"value": {"value": 34.25}}`. Si ves números planos, añade `--mqttjson` a los flags de `ebusd` y reinícialo.

---

## 6. Opcional: Blueprint de Watchdog y Auto-Recuperación del Bus eBUS

La integración expone dos entidades de diagnóstico sin tráfico extra en el dispositivo **Unidad Exterior**: **`Estado de salud del bus eBUS`** (`ok`, `tx_degraded`, `rx_stalled`, `no_signal`, `daemon_offline`) y **`Problema de comunicación eBUS`**. Si quieres recuperación automática cuando tu adaptador Wi-Fi/TCP se quede bloqueado en TX/RX o `ebusd` pierda señal:

[![Abre tu instancia de Home Assistant y muestra el diálogo de importación de blueprint con un blueprint específico pre-rellenado.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FR91g%2Farotherm-genia-ebusd%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Febus_watchdog_recovery.yaml)

- El blueprint espera a que el fallo persista (defecto `5 min`), aplica un *cooldown* anti-bucle (defecto `45 min`), ejecuta opcionalmente un **Paso 1** de recuperación del adaptador (enchufe inteligente, botón ESPHome o `rest_command`), comprueba si el bus vuelve a `ok` y solo escala a **`hassio.addon_restart`** sobre `b4d7ad18_ebusd` si sigue degradado.
- **`rest_command` opcional para adaptadores `adapter.ebusd.eu` Shield v5 / C6 / Stick:** añádelo a `configuration.yaml` (guardando credenciales en `secrets.yaml`) y selecciona `rest_command.reboot_ebus_adapter` como **Paso 1** en el blueprint:
  ```yaml
  rest_command:
    reboot_ebus_adapter:
      url: "http://<IP_ADAPTADOR>/api/v1/config?reboot=1"
      method: PUT
      username: !secret ebus_adapter_user
      password: !secret ebus_adapter_password
      content_type: "application/json"
      payload: "{}"
  ```

Siguientes pasos: [opciones en caliente y Panel de Energía](configuration_es.md) · [referencia de acciones](services_es.md) · [solución de problemas](troubleshooting_es.md)

