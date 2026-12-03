# Equipo de desinfección · ESP32 por WiFi + interfaz en PC y celular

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
│   ├── link.py         (enlace WiFi con el ESP32)
│   └── requirements.txt
├── tests/ y firmware/test/          ← pruebas de desarrollo (opcionales, no se usan en el equipo)
```

**Reparto:** el ESP32 hace TODO el control (focos, puerta, tiempo, horas). La PC solo muestra, ordena
y guarda en la base de datos. Si la PC se apaga o se pierde el WiFi, el ciclo sigue y la puerta sigue mandando.

## Pines (GPIO 25, 26, 27, 32, 33, 34; 35 libre)

| Función | ESP32 | Conexión |
|---|---|---|
| LCD I2C SDA / SCL | GPIO 25 / GPIO 26 | VCC a 5V, GND a GND |
| LM35 OUT | GPIO 34 | +Vs a 5V, GND a GND |
| **Focos (MOC3021 + triac)** | **GPIO 32** | bornera → resistencia → pata 1 del MOC3021; pata 2 del MOC → GND del ESP32 |
| **Microswitch de puerta** | **GPIO 33** | una pata a **3.3V**, la otra a GPIO 33 + **10 kΩ de GPIO 33 a GND** |
| **Ventilador 12 V (2N2222A)** | **GPIO 27** | 330 Ω → base; 10 kΩ base a GND; emisor a GND; colector al (−) del ventilador (ver «Ventilador») |
| (libre) | GPIO 35 | |

- **Focos:** GPIO 32 en **HIGH** enciende el LED del MOC3021, que dispara el BTA12-600B. Circuito de potencia en serie: A1 → focos (bornera 2) → 220 V (bornera 3) → microswitch de seguridad (bornera 4) → A2. En el `.ino`: `RELE_ACTIVO_EN HIGH`.
- **Puerta:** microswitch presionado (puerta cerrada) = GPIO 33 en **HIGH**. La resistencia de 10 kΩ a GND es obligatoria: sin ella el pin queda "al aire" con la puerta abierta. Si un cable se corta, el pin queda en LOW = "puerta abierta" y los focos no encienden (falla segura). Usa **3.3 V, nunca 5 V**: los GPIO del ESP32 no aguantan 5 V. En el `.ino`: `PUERTA_CERRADA_EN HIGH`.
- **Doble protección:** el microswitch 1 avisa al ESP32; el microswitch 2 corta físicamente los 220 V de los focos al abrir la puerta, aunque el ESP32 falle.
- **Microswitch (final de carrera):** usa los terminales **COM** y **NO** (normalmente abierto): conduce solo cuando la puerta lo presiona. Igual para el microswitch de 220 V.
- **Alimentación:** el ESP32 se alimenta **por USB desde la computadora**. Del pin **VIN** (≈4.7 V con USB) salen los 5 V para la LCD y el LM35. El **GND del ESP32 se une al GND de la fuente** de 12 V (necesario para el 2N2222A del ventilador). **No conectes el L7805 a VIN** mientras se use el USB. La PC debe estar encendida y sin suspender el USB; si corta la energía, el ESP32 se reinicia con los focos apagados.
- **¿Tiene que estar siempre conectado?** El ESP32 debe estar alimentado para usar el equipo; la PC no. Sin PC ni celular queda en reposo seguro, pero no hay forma de iniciar un ciclo (no hay botón físico; GPIO 35 queda libre para agregarlo). Un ciclo en curso sigue aunque se apague la PC. El historial y el CSV solo se guardan con la app de la PC abierta.

### Pines por marca de la placa (ESP32 DevKit 30 pines)

| Marca | Conecta a |
|---|---|
| D25 | SDA de la LCD |
| D26 | SCL de la LCD |
| D32 | bornera → 150 Ω → pata 1 del MOC3021 (pata 2 a GND) |
| D33 | microswitch 1 (COM/NO) + 10 kΩ a GND |
| D34 | OUT del LM35 |
| D27 | 330 Ω → base del 2N2222A (ventilador de 12 V) |
| 3V3 | otra pata del microswitch 1 |
| VIN | ≈5 V del USB: VCC de la LCD y +Vs del LM35 |
| GND | GND común: fuente, LCD, LM35, MOC3021 y la resistencia de 10 kΩ |

Potencia: MOC pata 6 → 330–360 Ω → A2 · MOC pata 4 → G · A1 → focos (bornera 2) → 220 V (bornera 3) → microswitch 2 (bornera 4) → A2. Snubber recomendado en paralelo con el triac (A1–A2): 39–100 Ω + 10–47 nF X2 275 V AC.

> **SEGURIDAD:** los focos UV-C dañan ojos y piel. El ESP32 apaga los focos al abrir la puerta, pero la protección principal debe ser además un **interruptor de seguridad de puerta en serie con la alimentación de los focos** (corta la energía físicamente, sin depender del software). El triac y el microswitch de 220 V deben estar dimensionados para la corriente y el voltaje de los focos; deja la parte de red eléctrica a una persona calificada.

## Ventilador de 12 V (velocidad por temperatura)

**Conexión** (el 2N2222A trabaja como interruptor del lado de GND):

```
+12 V ──┬───────────── (+) ventilador
        │                    │
   1N4007 (banda a +12 V)    │
        │                    │
        └───────────── (−) ventilador
                             │
                       colector (C)
D27 ──[330 Ω]──┬──── base (B)      2N2222A
               │     emisor (E) ── GND
            [10 kΩ]
               │
              GND
```

- **330 Ω** en la base: con 3.3 V da ~7.5 mA, suficiente para saturar el 2N2222A con los ~0.25 A del ventilador (con 1 kΩ no satura y se calienta).
- **10 kΩ** de base a GND: mantiene el ventilador apagado mientras el ESP32 arranca.
- **1N4007** en paralelo con el ventilador, **banda (cátodo) hacia +12 V**: protege al transistor del pico del motor al cortar.
- **GND común:** el GND de los 12 V y el del ESP32 deben estar unidos (salen de la misma fuente).
- 2N2222A (TO-92, cara plana hacia ti, patas abajo): **E – B – C** de izquierda a derecha. Algunas versiones (P2N2222A) vienen al revés, **C – B – E**: revisa la hoja de datos de tu transistor.
- Ventilador de 2 cables: rojo = (+), negro = (−). Si tiene 3 cables, el amarillo (tacómetro) queda sin conectar.

**Funcionamiento** (temperatura mostrada, PWM de 25 kHz):

| Temperatura | Ventilador |
|---|---|
| < 30 °C | Apagado (se apaga al bajar de 28 °C) |
| 30 → 45 °C | De 40 % a 100 % |
| ≥ 45 °C | 100 % |
| Sobrecalentamiento o falla del sensor | 100 % |

Al arrancar desde parado gira al 100 % medio segundo para vencer la inercia. La velocidad aparece en la PC, en el celular y en la línea `D` (último campo, en %). Los valores se cambian en el `.ino` (`VENT_T_ENCENDER`, `VENT_T_MAXIMO`, `VENT_MIN_PCT`).

## Exportar lecturas (CSV)

Opciones avanzadas > Ajustes > **Exportar lecturas a CSV**. Se abre en Excel con columnas: Fecha (DD/MM/AAAA), Hora, Temperatura, Temperatura sin calibrar, Uso de focos (h), Estado del equipo, Focos, Puerta y Alarma; coma decimal y separador `;`. Las lecturas anteriores al 26/11/2026 no tienen las columnas de estado.

## Desde el celular (o cualquier navegador)

1. Conecta el celular a la red WiFi **DESINFECCION-ESP32** (misma clave). Si Android avisa "sin Internet", elige **mantener la conexión**. Si no carga la página, apaga los datos móviles un momento.
2. Abre el navegador en **http://192.168.4.1**.
3. Toca **Activar sonido** (los navegadores exigen un toque antes de poder sonar).

Muestra lo mismo que la pantalla principal de la PC: cuenta regresiva, puerta, focos, temperatura, iniciar (10/15/20 min u otra duración), continuar, apagar y silenciar la alarma. Las **opciones avanzadas** (historial, mantenimiento, ajustes) siguen solo en la PC, porque la base de datos vive ahí. PC y celulares pueden estar conectados a la vez (hasta 4 dispositivos en la red del equipo). Mientras la PC esté conectada, los ciclos iniciados desde el celular también se guardan en `equipo.db`.

Con la pantalla del celular apagada o el navegador en segundo plano, el sistema pausa la página y no suena. Para vigilar un ciclo deja la página abierta y la pantalla encendida.

## Alarmas

Suenan por el parlante de la PC (interfaz abierta) y por el celular (página abierta con el sonido activado; también vibra). **No hay buzzer en el equipo:** si no hay ningún dispositivo con la interfaz abierta, el aviso solo aparece en la LCD.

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
- **Mantenimiento** a las **1000 h de focos o a los 6 meses**, lo que ocurra primero (se cambia en Ajustes). Al vencer, la LCD alterna `!! MANTENIMIENTO` y la pantalla principal lo muestra.
- **Opciones avanzadas** (botón abajo a la derecha) piden usuario y contraseña: Panel (temperatura y gráfico), Ciclos (historial), Mantenimiento y Ajustes.
  - Acceso inicial: usuario **admin** · contraseña **1234**. Cámbialos en Ajustes > Acceso.
  - 5 intentos fallidos bloquean el acceso 30 segundos.
- **Base de datos (`equipo.db`):** cada ciclo (inicio, minutos programados, segundos con focos, aperturas de puerta, resultado), lecturas de temperatura, horas de focos, mantenimientos y el acceso.

## Paso 1 · Cargar el firmware (Arduino IDE)

1. Gestor de placas → instala **"esp32 by Espressif Systems"** (versión 2.x o 3.x).
2. Gestor de librerías → instala **"LiquidCrystal I2C"** (Frank de Brabander). WiFi, Wire y Preferences ya vienen incluidos.
3. Abre `esp32_desinfeccion.ino` (la carpeta debe tener el `.ino`, `control_ciclo.h` **y** `pagina_web.h`).
4. **Cambia la clave WiFi** (`WIFI_PASS`, mínimo 8 caracteres). El nombre de la red es `DESINFECCION-ESP32`; si lo cambias, cámbialo también en `app/link.py` (`WIFI_SSID`).
5. Herramientas → Placa **ESP32 Dev Module** → el puerto del ESP32 → **Subir** (si queda en `Connecting......`, mantén **BOOT**).
6. Abre el Monitor Serie a **115200**: debes ver `READY,ESP32-DESINF,3`, la línea `WiFi DESINFECCION-ESP32  IP 192.168.4.1 ... web http://192.168.4.1` y luego líneas `S,0,0,...` y `D,23.0,...`. La LCD muestra el nombre de la red y la IP.
7. **Prueba la puerta ANTES de conectar los focos:** abre y cierra la puerta y mira el segundo número de `S,...` (0 = cerrada, 1 = abierta). Si está al revés, cambia `PUERTA_CERRADA_EN`.
8. Prueba la salida **sin 220 V conectados**: mide GPIO 32 con el multímetro (o pon un LED con resistencia en lugar del MOC). En el Monitor Serie escribe `START:1` (Enter): con la puerta cerrada GPIO 32 debe dar ~3.3 V; al abrir la puerta, 0 V. `STOP` lo apaga.

## Paso 2 · Conectar la PC a la red del equipo

1. En la PC conéctate a la red WiFi **DESINFECCION-ESP32** con tu clave.
2. Windows avisará "sin Internet": es normal, déjala conectada. Si Windows te cambia a otra red, desactiva "Conectar automáticamente" en las demás redes, o usa un cable de red para el Internet.

## Paso 3 · Abrir la interfaz (VS Code)

Lo más fácil: abre `app/iniciar.py` en VS Code y pulsa ▶. Si el `.venv` falta o está roto, lo crea e instala las librerías (necesita Internet esa primera vez) y luego abre la interfaz. A mano:

```
cd app
python -m venv .venv
.venv\Scripts\activate          (Linux/Mac: source .venv/bin/activate)
python -m pip install -r requirements.txt
python app.py
```

> El proyecto está dentro de OneDrive: OneDrive suele dañar los `.venv` (miles de archivos). Si vuelve a fallar, basta con correr `iniciar.py`; mejor aún, guarda el proyecto fuera de OneDrive.

La app se conecta sola al equipo (arriba a la derecha dice "Conectado a 192.168.4.1"). Si se pierde el enlace, reintenta cada 2 s.

**Primera vez**, en **Opciones avanzadas > Ajustes**: fecha de puesta en servicio, horas de focos de esa fecha, intervalos de mantenimiento, y **cambia el usuario y la contraseña**.

## Solución de problemas

| Síntoma | Qué hacer |
|---|---|
| "SIN CONEXIÓN CON EL EQUIPO" | ¿La PC está en la red `DESINFECCION-ESP32`? Prueba abrir `ping 192.168.4.1`. Pulsa Desconectar y Conectar. |
| No aparece la red WiFi | Revisa que el ESP32 esté encendido y que la LCD diga "Red WiFi". Clave de mínimo 8 caracteres. |
| "Contador de horas distinto" | El ESP32 y la base de datos tienen horas diferentes (cambiaste de ESP32, por ejemplo). Elige cuál usar. |
| Los focos funcionan al revés | Cambia `RELE_ACTIVO_EN` en el `.ino`. |
| El ESP32 se reinicia al encender los focos | Fuente de alimentación insuficiente o ruido de los 220 V; separa los cables de potencia de los de señal. |
| `No module named customtkinter` | Instala con `python -m pip install -r requirements.txt` en el mismo Python que ejecuta la app. |
| Hay otra IP | Ajustes > "IP del ESP32" (por defecto 192.168.4.1). |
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
```

Estas pruebas verifican la lógica, no el aspecto de la ventana ni el hardware real.
