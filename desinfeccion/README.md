# BIOCLEANER · Equipo de desinfección UV-C

ESP32 por cable USB + interfaz en la PC y en el celular por WiFi.

```
desinfeccion/
├── firmware/esp32_desinfeccion/     ← se carga al ESP32 con Arduino IDE (los TRES archivos juntos)
│   ├── esp32_desinfeccion.ino
│   ├── control_ciclo.h
│   └── pagina_web.h    (la página para el celular)
├── app/                             ← interfaz y base de datos (VS Code)
│   ├── iniciar.py      (ejecutar este: prepara el .venv si falta y abre app.py)
│   ├── app.py          (la interfaz)
│   ├── database.py     (SQLite: equipo.db se crea sola junto a app.py)
│   ├── link.py         (enlace con el ESP32: cable USB o WiFi)
│   └── requirements.txt
├── docs/                            ← presentación (Diapositivas_Proyecto_I.pptx) y póster científico (BIOCLEANER_Poster_Cientifico.pptx)
├── tests/ y firmware/test/          ← pruebas de desarrollo (opcionales, no se usan en el equipo)
```

**Reparto:** el ESP32 hace TODO el control (focos, puerta, tiempo, horas). La PC solo muestra, ordena
y guarda en la base de datos. La PC se comunica con el ESP32 por el **mismo cable USB-C que lo alimenta** (serial, 115200 baudios);
el celular, por la red WiFi del equipo. Si se cierra la interfaz, el ciclo sigue y la puerta sigue mandando.

**Encendido:** un **switch on/off** en la entrada de 220 V, antes del fusible del primario, corta la alimentación de 220 V del equipo.
El ESP32 se apaga desconectando el USB.

## Pines (GPIO 32, 33, 34; libres: 25, 26, 27, 35)

El equipo **no tiene pantalla (LCD) ni ventilador**: todo se ve en la PC y en el celular.

| Función | ESP32 | Conexión |
|---|---|---|
| LM35 OUT | GPIO 34 | +Vs a 5V, GND a GND |
| **Focos (MOC3021 + triac)** | **GPIO 32** | bornera → resistencia → pata 1 del MOC3021; pata 2 del MOC → GND del ESP32 |
| **Microswitch de puerta** | **GPIO 33** | una pata a **3.3V**, la otra a GPIO 33 + **10 kΩ de GPIO 33 a GND** |
| (libres) | GPIO 25, 26, 27, 35 | |

- **Focos:** GPIO 32 en **HIGH** enciende el LED del MOC3021, que dispara el BTA12-600B. Circuito de potencia en serie: A1 → focos (bornera 2) → 220 V (bornera 3) → microswitch de seguridad (bornera 4) → A2. En el `.ino`: `RELE_ACTIVO_EN HIGH`.
- **Puerta:** microswitch presionado (puerta cerrada) = GPIO 33 en **HIGH**. La resistencia de 10 kΩ a GND es obligatoria: sin ella el pin queda "al aire" con la puerta abierta. Si un cable se corta, el pin queda en LOW = "puerta abierta" y los focos no encienden (falla segura). Usa **3.3 V, nunca 5 V**: los GPIO del ESP32 no aguantan 5 V. En el `.ino`: `PUERTA_CERRADA_EN HIGH`.
- **Doble protección:** el microswitch 1 avisa al ESP32; el microswitch 2 corta físicamente los 220 V de los focos al abrir la puerta, aunque el ESP32 falle.
- **Microswitch (final de carrera):** usa los terminales **COM** y **NO** (normalmente abierto): conduce solo cuando la puerta lo presiona. Igual para el microswitch de 220 V.
- **Alimentación:** el ESP32 se alimenta **por USB desde la computadora**. Del pin **VIN** (≈4.7 V con USB) sale la alimentación del LM35. **No conectes el L7805 a VIN** mientras se use el USB. La PC debe estar encendida y sin suspender el USB; si corta la energía, el ESP32 se reinicia con los focos apagados.
- **¿Tiene que estar siempre conectado?** El ESP32 debe estar alimentado para usar el equipo; la PC no. Sin PC ni celular queda en reposo seguro, pero no hay forma de iniciar un ciclo (no hay botón físico; GPIO 35 queda libre para agregarlo). Un ciclo en curso sigue aunque se apague la PC. Los ciclos quedan guardados en el propio ESP32 y pasan al historial de la PC la próxima vez que abras la interfaz (ver «Registro de ciclos»). Las lecturas de temperatura y el CSV solo se guardan con la interfaz abierta.

### Pines por marca de la placa (ESP32 DevKit 30 pines)

| Marca | Conecta a |
|---|---|
| D32 | bornera → 150 Ω → pata 1 del MOC3021 (pata 2 a GND) |
| D33 | microswitch 1 (COM/NO) + 10 kΩ a GND |
| D34 | OUT del LM35 |
| 3V3 | otra pata del microswitch 1 |
| VIN | ≈5 V del USB: +Vs del LM35 |
| GND | GND común: LM35, MOC3021 y la resistencia de 10 kΩ |
| D25, D26, D27, D35 | Libres |

Potencia: MOC pata 6 → 330–360 Ω → A2 · MOC pata 4 → G · A1 → focos (bornera 2) → 220 V (bornera 3) → microswitch 2 (bornera 4) → A2. Snubber recomendado en paralelo con el triac (A1–A2): 39–100 Ω + 10–47 nF X2 275 V AC.

> **SEGURIDAD:** los focos UV-C dañan ojos y piel. El ESP32 apaga los focos al abrir la puerta, pero la protección principal debe ser además un **interruptor de seguridad de puerta en serie con la alimentación de los focos** (corta la energía físicamente, sin depender del software). El triac y el microswitch de 220 V deben estar dimensionados para la corriente y el voltaje de los focos; deja la parte de red eléctrica a una persona calificada.

## Ventilador (no instalado)

El equipo **no tiene ventilador**. El firmware conserva el control por temperatura **desactivado**
(`USAR_VENTILADOR 0` en el `.ino`), así GPIO 27 queda libre y la línea `D` manda siempre `0` en el
último campo. Si algún día se agrega uno de 12 V: GPIO 27 → 330 Ω → base de un 2N2222A (10 kΩ de base
a GND, emisor a GND, colector al (−) del ventilador, 1N4007 en paralelo), GND del ESP32 unido al de la
fuente, y poner `USAR_VENTILADOR 1`.

## Exportar lecturas (CSV)

Opciones avanzadas > Ajustes > **Exportar lecturas a CSV**. Se abre en Excel con columnas: Fecha (DD/MM/AAAA), Hora, Temperatura, Temperatura sin calibrar, Uso de focos (h), Estado del equipo, Focos, Puerta y Alarma; coma decimal y separador `;`. Las lecturas anteriores al 26/11/2026 no tienen las columnas de estado.

## Desde el celular (o cualquier navegador)

1. Conecta el celular a la red WiFi **DESINFECCION-ESP32** (misma clave). Si Android avisa "sin Internet", elige **mantener la conexión**. Si no carga la página, apaga los datos móviles un momento.
2. Abre el navegador en **http://192.168.4.1**.
3. Toca **Activar sonido** (los navegadores exigen un toque antes de poder sonar).

Muestra lo mismo que la pantalla principal de la PC: cuenta regresiva, puerta, focos, temperatura, iniciar (10/15/20 min u otra duración), continuar, apagar y silenciar la alarma. Las **opciones avanzadas** (historial, mantenimiento, ajustes) siguen solo en la PC, porque la base de datos vive ahí. PC y celulares pueden estar conectados a la vez (hasta 4 dispositivos en la red del equipo). Los ciclos iniciados desde el celular también llegan a `equipo.db`, aunque la PC esté apagada (ver «Registro de ciclos»). La página le pasa al ESP32 la hora del celular para fechar los ciclos.

Con la pantalla del celular apagada o el navegador en segundo plano, el sistema pausa la página y no suena. Para vigilar un ciclo deja la página abierta y la pantalla encendida.

## Alarmas

Suenan por el parlante de la PC (interfaz abierta) y por el celular (página abierta con el sonido activado; también vibra). **No hay buzzer en el equipo:** si no hay ningún dispositivo con la interfaz abierta, nadie se entera del aviso (el equipo igual apaga los focos).

| Alarma | Cuándo | Qué hace el equipo | Sonido |
|---|---|---|---|
| **Puerta abierta** | se abre la puerta con un ciclo activo | apaga focos y pausa (como siempre) | 4 pitidos, **2 s** |
| **Sobrecalentamiento** | temperatura ≥ **50 °C** (se normaliza bajo 45 °C) | apaga focos, pausa el ciclo, no deja iniciar | intermitente hasta **Silenciar** o hasta que se normalice |
| **Falla del sensor** | el LM35 da una lectura imposible (desconectado o en corto) | igual que sobrecalentamiento | igual |

Al normalizarse una alarma, el ciclo **no se reanuda solo**: pulsa Continuar o Apagar. "Silenciar" en un dispositivo silencia la alarma en todos. Los umbrales se cambian en el `.ino` (`TEMP_ALARMA_C`, `TEMP_REARME_C`). La temperatura que se vigila es la que se muestra en pantalla (con la base de 23 °C aplicada).

## Cómo funciona

- **Pantalla principal = control:** ciclos de **10, 15 y 20 min**, más un campo para **cualquier duración de 1 a 120 min**.
- **Puerta abierta** (con o sin ciclo): la pantalla muestra **"PUERTA ABIERTA · FOCOS APAGADOS"**. Si había un ciclo, los focos se apagan al instante y el ciclo queda en **pausa** (el tiempo restante no avanza).
- **Al cerrar la puerta los focos NO se reencienden solos.** Se habilitan **Continuar ciclo** (reanuda con el tiempo que faltaba) y **Apagar ciclo** (cancela).
- **Horas de uso = tiempo con los focos encendidos** (solo mientras corre un ciclo), no el tiempo con corriente. Se guardan en la memoria del ESP32 y en la base de datos.
- **Mantenimiento** a las **1000 h de focos o a los 6 meses**, lo que ocurra primero (se cambia en Ajustes). Al vencer, la pantalla principal de la PC y el celular lo muestran.
- **Opciones avanzadas** (botón abajo a la derecha) piden usuario y contraseña: Panel (temperatura y gráfico), Ciclos (historial), Mantenimiento y Ajustes.
  - Acceso inicial: usuario **admin** · contraseña **1234**. Cámbialos en Ajustes > Acceso.
  - 5 intentos fallidos bloquean el acceso 30 segundos.
- **Base de datos (`equipo.db`):** cada ciclo (inicio, minutos programados, segundos con focos, aperturas de puerta, temperatura máxima, origen, resultado), lecturas de temperatura, horas de focos, mantenimientos y el acceso.

## Registro de ciclos

La base de datos vive en la PC, pero **el ESP32 guarda su propio registro** de los últimos **60 ciclos** en su memoria interna, aunque nadie tenga la interfaz abierta y aunque se corte la energía. Así no se pierde ningún ciclo, tampoco los iniciados desde el celular.

- Al **conectarse**, la interfaz de la PC le da la hora al ESP32 (`TIME:`) y le pide los ciclos que le faltan (`LOG:`). También los pide al **terminar cada ciclo**.
- Cada ciclo trae: fecha de inicio y fin, minutos programados, segundos con focos, aperturas de puerta, **temperatura máxima**, si hubo **alarma**, **origen** (PC por USB, PC por WiFi o Celular) y resultado (**Completado**, **Detenido** o **Interrumpido**: se cortó la energía o se reinició el ESP32 en pleno ciclo).
- **Fecha:** el ESP32 no tiene reloj. La toma de la PC al conectarse o del celular cada vez que abre la página. Si un ciclo se hace después de un corte de energía y ninguno de los dos le dio la hora, queda como **"Sin fecha"** (los demás datos sí se guardan).
- Si se hacen más de 60 ciclos sin abrir la interfaz de la PC, los más antiguos se pierden.
- Con un firmware antiguo (sin registro), la interfaz vuelve sola al modo anterior: anota los ciclos que ve mientras está abierta.
- **Borrar el historial:** *Opciones avanzadas > Ciclos > Borrar historial de ciclos*. Siempre **pide la contraseña** (aunque ya hayas entrado) y una confirmación. Los ciclos borrados no vuelven a bajar del ESP32. Las lecturas de temperatura, los mantenimientos y las horas de focos no se tocan; ya no hay opción para borrar lecturas.

## Paso 1 · Cargar el firmware (Arduino IDE)

1. Gestor de placas → instala **"esp32 by Espressif Systems"** (versión 2.x o 3.x).
2. No hace falta instalar librerías: WiFi, WebServer y Preferences ya vienen con el soporte de ESP32.
3. Abre `esp32_desinfeccion.ino` (la carpeta debe tener el `.ino`, `control_ciclo.h` **y** `pagina_web.h`).
4. **Cambia la clave WiFi** (`WIFI_PASS`, mínimo 8 caracteres). El nombre de la red es `DESINFECCION-ESP32`; si lo cambias, cámbialo también en `app/link.py` (`WIFI_SSID`).
5. Herramientas → Placa **ESP32 Dev Module** → el puerto del ESP32 → **Subir** (si queda en `Connecting......`, mantén **BOOT**).
6. Abre el Monitor Serie a **115200**: debes ver `READY,ESP32-DESINF,3`, la línea `WiFi DESINFECCION-ESP32  IP 192.168.4.1 ... web http://192.168.4.1` y luego líneas `S,0,0,...` y `D,23.0,...`.
7. **Prueba la puerta ANTES de conectar los focos:** abre y cierra la puerta y mira el segundo número de `S,...` (0 = cerrada, 1 = abierta). Si está al revés, cambia `PUERTA_CERRADA_EN`.
8. Prueba la salida **sin 220 V conectados**: mide GPIO 32 con el multímetro (o pon un LED con resistencia en lugar del MOC). En el Monitor Serie escribe `START:1` (Enter): con la puerta cerrada GPIO 32 debe dar ~3.3 V; al abrir la puerta, 0 V. `STOP` lo apaga.

## Paso 2 · Conectar la PC al equipo (cable USB)

1. Conecta el ESP32 a la PC con un cable USB-C **de datos** (algunos cables solo cargan y no sirven).
2. Si Windows no lo reconoce (no aparece un puerto COM en el Administrador de dispositivos), instala el driver del chip
   de tu placa: **CP210x** (Silicon Labs) o **CH340** (WCH).
3. **Cierra el Monitor Serie de Arduino IDE**: el puerto COM solo lo puede usar un programa a la vez.
4. En la interfaz, **Opciones avanzadas > Ajustes > Conexión** debe decir **USB** (busca el puerto solo). Si tienes
   varias placas, escribe el puerto, por ejemplo `COM5`. Para volver a WiFi, escribe `192.168.4.1` y conecta la PC a
   la red `DESINFECCION-ESP32`.

> Al abrir el puerto la app deja **DTR y RTS apagados** para no reiniciar el ESP32 (en estas placas esas líneas manejan
> EN y BOOT). Si aun así tu placa se reinicia al conectar, el equipo arranca con los focos apagados: es seguro, pero
> evita conectar la interfaz a mitad de un ciclo.

## Paso 3 · Abrir la interfaz (VS Code)

Lo más fácil: abre `app/iniciar.py` en VS Code y pulsa ▶. Si el `.venv` falta o está roto, lo crea e instala las librerías (necesita Internet esa primera vez) y luego abre la interfaz. A mano:

```
cd app
python -m venv .venv
.venv\Scripts\activate          (Linux/Mac: source .venv/bin/activate)
python -m pip install -r requirements.txt     (incluye pyserial para el USB)
python app.py
```

> El proyecto está dentro de OneDrive: OneDrive suele dañar los `.venv` (miles de archivos). Si vuelve a fallar, basta con correr `iniciar.py`; mejor aún, guarda el proyecto fuera de OneDrive.

La app se conecta sola al equipo (arriba a la derecha dice "Conectado a USB (COM5)", con tu puerto). Si se pierde el enlace, reintenta cada 2 s.
Si ya tenías una `equipo.db` de antes, cambia en Ajustes la conexión de `192.168.4.1` a `USB`.

**Primera vez**, en **Opciones avanzadas > Ajustes**: fecha de puesta en servicio, horas de focos de esa fecha, intervalos de mantenimiento, y **cambia el usuario y la contraseña**.

## Solución de problemas

| Síntoma | Qué hacer |
|---|---|
| "SIN CONEXIÓN CON EL EQUIPO" (USB) | ¿Cable de datos conectado? ¿Aparece el puerto COM? ¿Está cerrado el Monitor Serie de Arduino? En Ajustes, la conexión debe decir `USB` o tu `COMx`. Pulsa Desconectar y Conectar. |
| "SIN CONEXIÓN CON EL EQUIPO" (WiFi) | ¿La PC está en la red `DESINFECCION-ESP32`? Prueba `ping 192.168.4.1`. |
| "No se pudo abrir COMx" | Otro programa usa el puerto (Monitor Serie, Arduino IDE subiendo código). Ciérralo. |
| `No module named serial` | Ejecuta `iniciar.py` o `python -m pip install -r requirements.txt`. |
| No aparece la red WiFi | Revisa que el ESP32 esté encendido (en el Monitor Serie debe salir la línea `WiFi DESINFECCION-ESP32 ...`). Clave de mínimo 8 caracteres. |
| "Contador de horas distinto" | El ESP32 y la base de datos tienen horas diferentes (cambiaste de ESP32, por ejemplo). Elige cuál usar. |
| Los focos funcionan al revés | Cambia `RELE_ACTIVO_EN` en el `.ino`. |
| El ESP32 se reinicia al encender los focos | Fuente de alimentación insuficiente o ruido de los 220 V; separa los cables de potencia de los de señal. |
| `No module named customtkinter` | Instala con `python -m pip install -r requirements.txt` en el mismo Python que ejecuta la app. |
| Hay otra IP o puerto | Ajustes > "Conexión": `USB`, un puerto (`COM5`) o una IP (`192.168.4.1`). |
| El celular no abre 192.168.4.1 | ¿Está en la red `DESINFECCION-ESP32`? Acepta "mantener conexión sin Internet" o apaga los datos móviles. |
| El celular no suena | Toca "Activar sonido", sube el volumen multimedia y deja la pantalla encendida. |
| "FALLA DEL SENSOR" | Revisa el cable OUT del LM35 a GPIO 34 y su alimentación. |
| `.venv` no se activa / falta `app.py` | Ejecuta `iniciar.py`; si faltan archivos, cópialos del respaldo de GitHub. |

## Pruebas de desarrollo (opcional)

Con `g++` y Python se puede probar la lógica sin el equipo. Compila el `.ino` real contra librerías falsas:

```
cd firmware/test
g++ -std=c++17 -I../esp32_desinfeccion test_control_ciclo.cpp -o t1 && ./t1        # lógica de seguridad
g++ -std=c++17 -Imocks test_sketch.cpp -o t2 && ./t2                               # firmware completo
g++ -std=c++17 -Imocks sim_esp32.cpp -o sim_esp32 -pthread
cd ../../tests && python test_integracion.py ../firmware/test/sim_esp32            # app + firmware por TCP
python test_serial_link.py ../firmware/test/sim_esp32                              # enlace USB (pyserial simulado)
```

Estas pruebas verifican la lógica, no el aspecto de la ventana ni el hardware real.
