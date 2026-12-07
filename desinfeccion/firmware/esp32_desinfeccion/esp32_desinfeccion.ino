/*
  Equipo de desinfección · ESP32 con zona WiFi + LM35 + triac de focos + sensor de puerta

  Alimentación: ESP32 por USB desde la PC (el mismo cable lleva la comunicación serial con la interfaz).

  Conexiones:
    (Sin pantalla. Si algún día se agrega una LCD 16x2 I2C: SDA = GPIO25, SCL = GPIO26
     y poner USAR_LCD en 1 más abajo.)
    LM35           -> +Vs = 5V/VIN, GND = GND, OUT = GPIO34
    Focos (triac)  -> GPIO32 -> resistencia -> pata 1 del MOC3021; pata 2 del MOC a GND
                      MOC3021 -> BTA12-600B -> focos. GPIO32 en HIGH = focos encendidos.
    Sensor puerta  -> microswitch 1: una pata a 3.3V, la otra a GPIO33
                      + resistencia de 10 kΩ de GPIO33 a GND (pull-down)
                      presionado (puerta cerrada) = GPIO33 en HIGH
                      (si un cable se corta, el pin queda en LOW = "puerta abierta": falla segura)
    Microswitch 2  -> en serie con los 220 V de los focos: corta la energía al abrir la puerta,
                      sin depender del ESP32.
    (Sin ventilador. Si algún día se agrega uno de 12 V por temperatura: GPIO27 -> 330 Ω ->
     base de un 2N2222A, y poner USAR_VENTILADOR en 1 más abajo.)

  No necesita librerías extra (WiFi, WebServer y Preferences vienen con el soporte de ESP32
  de Espressif, versión 2.x o 3.x). Solo con USAR_LCD = 1 hace falta "LiquidCrystal I2C".

  COMUNICACIÓN
    El ESP32 crea su propia red WiFi (WIFI_SSID / WIFI_PASS). Desde esa red:
      - Celular o cualquier navegador: http://192.168.4.1 (página web servida por el ESP32).
    Interfaz de la PC (app.py): por el cable USB (serial a 115200), o por TCP a 192.168.4.1:5000.
    El mismo protocolo de texto sirve en los dos caminos (y en el Monitor Serie para pruebas).
    La página web corre en su propia tarea: aunque un celular sea lento, no frena el loop de seguridad.

  REGISTRO DE CICLOS
    Cada ciclo (iniciado desde la PC o desde el celular) queda guardado en la memoria interna del
    ESP32: los últimos REG_MAX ciclos, aunque nadie tenga la interfaz abierta y aunque se corte la
    energía. La interfaz de la PC los descarga al conectarse y al terminar cada ciclo (LOG:<desde>)
    y los guarda en equipo.db. El ESP32 no tiene reloj: la fecha la aportan la PC o el celular
    (TIME:<epoch>); si un ciclo ocurre sin que ninguno haya dado la hora, queda "sin fecha".
      resultado: 1 completado, 2 detenido, 3 interrumpido (corte de energía o reinicio)
      origen:    1 PC por USB, 2 PC por WiFi, 3 celular / navegador

  ALARMAS (suenan en el celular y en la PC que tengan la interfaz abierta)
    - Sobrecalentamiento: temperatura >= TEMP_ALARMA_C. Se normaliza al bajar de TEMP_REARME_C.
    - Falla del sensor de temperatura: lectura imposible del LM35 (desconectado o en corto).
    - Con cualquiera de las dos los focos se apagan y el ciclo queda en pausa; al normalizarse
      NO se reanuda solo. La alarma suena hasta que alguien pulse "Silenciar" o se normalice.
    - Puerta abierta con un ciclo activo: aviso sonoro de 2 s (evento E,DOOR).

  SEGURIDAD (la hace el propio ESP32, no depende de la PC ni del WiFi):
    - Los focos solo se encienden con un ciclo activo Y la puerta cerrada.
    - Si la puerta se abre, los focos se apagan al instante y el ciclo queda en pausa.
    - Al cerrar la puerta los focos NO se reencienden solos: hay que pulsar
      "Continuar ciclo" o "Apagar ciclo".
    - Si se va la luz o se reinicia el ESP32, arranca con los focos apagados.
    - Si se pierde el WiFi o se cierra la app, el ciclo sigue y la puerta sigue mandando.
    - Con sobrecalentamiento o falla del sensor de temperatura los focos se apagan.

  Horas de uso = tiempo con los focos encendidos (se guarda en memoria no volátil).

  Protocolo (una línea por mensaje)
    ESP32 -> PC
      READY,ESP32-DESINF,3
      D,<temp>,<temp_real>,<segundos_focos>,<alerta 0/1>,<ventilador %> cada 1.5 s
      S,<estado>,<puerta_abierta 0/1>,<restante_s>,<duracion_s>,<min>,<alarma>,<silenciada 0/1>
                                                                       cada 1 s y al cambiar
          estado: 0 = listo, 1 = ciclo en curso, 2 = puerta abierta (pausa),
                  3 = puerta cerrada, esperando decisión, 4 = pausa por alarma
          alarma: 0 = ninguna, 1 = sobrecalentamiento, 2 = falla del sensor de temperatura
      E,DONE,<seg_con_focos>  |  E,STOP,<seg_con_focos>                fin de ciclo
      E,DOOR,<restante_s>                                              se abrió la puerta con un ciclo activo
      L,<n>,<inicio>,<fin>,<min>,<seg_focos>,<resultado>,<aperturas>,<origen>,<tmax_x10>,<alarma>
      L,END,<ultimo_n>,<id_equipo>                                     respuesta a LOG:<desde>
          registro de ciclos guardado en el ESP32 (ver "REGISTRO DE CICLOS")
      OK,<cmd> | ERR,<DOOR|BUSY|STATE|ARG|ALARM|CMD> | PONG
    PC -> ESP32
      START:<min>   inicia un ciclo (1-120 min), solo si está listo y la puerta está cerrada
      CONTINUE      reanuda el ciclo (solo con la puerta cerrada y en espera)
      STOP          apaga el ciclo
      MUTE          silencia la alarma actual (vuelve a sonar si aparece otra)
      TIME:<epoch>  fecha y hora local (segundos desde 1970). La mandan la PC y el celular.
      LOG:<desde>   envía los ciclos registrados con número mayor que <desde> (LOG:0 = todos)
      PING | STATUS | BASE:23.0 | BASE:OFF | HORAS:<seg> | NEXT:<seg> | ALERT:0|1
    Web (celular): GET /  ·  GET /api/estado (JSON)  ·  POST /api/cmd  c=START:<min>|CONTINUE|STOP|MUTE
*/

#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <strings.h>
#include <math.h>
// ---------------- Pantalla ----------------
#ifndef USAR_LCD
#define USAR_LCD 0        // 0 = el equipo NO tiene pantalla (GPIO 25 y 26 quedan libres)
#endif
// ---------------- Ventilador ----------------
#ifndef USAR_VENTILADOR
#define USAR_VENTILADOR 0 // 0 = el equipo NO tiene ventilador (GPIO 27 queda libre)
#endif
#if USAR_LCD
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#endif
#include <Preferences.h>
#include <WiFi.h>
#include <WebServer.h>
#include "control_ciclo.h"
#include "pagina_web.h"

// ---------------- Red WiFi (la crea el ESP32) ----------------
#define WIFI_SSID   "DESINFECCION-ESP32"
#define WIFI_PASS   "desinfeccion2026"   // mínimo 8 caracteres. CÁMBIALA.
#define WIFI_CANAL  6
#define TCP_PORT    5000
#define WEB_PORT    80
#define MAX_CLIENTES_WIFI 4                // PC + celulares conectados a la vez a la red del equipo
#ifndef SIN_ACTIVIDAD_MS
#define SIN_ACTIVIDAD_MS  10000          // sin recibir nada de la PC en 10 s -> se corta la conexión
#endif

// ---------------- Pines ----------------
#define SDA_PIN     25
#define SCL_PIN     26
#define LM35_PIN    34      // Solo entrada, ADC1
#define RELE_PIN    32      // Salida al MOC3021 (optotriac) que dispara el triac de los focos
#define PUERTA_PIN  33      // Entrada del microswitch de puerta (3.3V al cerrar; pull-down)
#define VENT_PIN    27      // Solo con USAR_VENTILADOR = 1: PWM a la base del 2N2222A

// ---------------- Lógica de los focos y de la puerta ----------------
#define RELE_ACTIVO_EN     HIGH   // MOC3021: HIGH enciende el LED del optotriac -> focos encendidos
#define PUERTA_CERRADA_EN  HIGH   // microswitch presionado: une 3.3V con el pin -> HIGH = puerta cerrada
#define NIVEL_ON   (RELE_ACTIVO_EN)
#define NIVEL_OFF  ((RELE_ACTIVO_EN) == LOW ? HIGH : LOW)

// ---------------- LCD ----------------
#define LCD_ADDR  0x27    // Si no muestra nada, prueba 0x3F
#define LCD_COLS  16
#define LCD_ROWS  2

// ---------------- Medición ----------------
#define MUESTRAS         30
#define TIEMPO_VENTANA   1500
#define RETARDO_MUESTRA  (TIEMPO_VENTANA / MUESTRAS)   // 50 ms entre lecturas
#define FILTRO           0.3
#define BASE_INICIAL     23.0

// ---------------- Alarmas de temperatura ----------------
#define TEMP_ALARMA_C     50.0   // sobrecalentamiento: apaga focos y suena la alarma
#define TEMP_REARME_C     45.0   // la alarma se normaliza al bajar de esta temperatura
#define LM35_MIN_MV       20     // por debajo (< 2 °C) el sensor se da por desconectado
#define LM35_MAX_MV       1500   // por encima (> 150 °C) el sensor se da por en corto
#define VENTANAS_FALLA    2      // lecturas seguidas (de 1.5 s) para dar o quitar la falla del sensor
#define AL_NINGUNA        0
#define AL_CALOR          1
#define AL_SENSOR         2

// ---------------- Ventilador por temperatura ----------------
#define VENT_FREQ_HZ     25000  // PWM fuera del rango audible
#define VENT_BITS        8      // 0..255
#define VENT_T_ENCENDER  30.0   // a partir de aquí gira (al mínimo)
#define VENT_T_APAGAR    28.0   // se apaga al bajar de aquí (histéresis: no prende y apaga a cada rato)
#define VENT_T_MAXIMO    45.0   // desde aquí, 100 %
#define VENT_MIN_PCT     40     // por debajo muchos ventiladores de 2 cables no arrancan
#define VENT_ARRANQUE_MS 500    // al arrancar desde parado, 100 % un momento para vencer la inercia

// ---------------- Horas de focos ----------------
#define GUARDAR_CADA_S   60     // Guarda las horas de focos cada minuto de uso (y al terminar/pausar)

ControlCiclo ctl;
#if USAR_LCD
LiquidCrystal_I2C lcd(LCD_ADDR, LCD_COLS, LCD_ROWS);
#endif
Preferences prefs;
WiFiServer servidor(TCP_PORT);
WiFiClient cliente;
WebServer web(WEB_PORT);

float tempBase = BASE_INICIAL;
bool  usarBase = true, recalibrar = true, filtroListo = false;
float offsetC = 0, tempFiltrada = 0;

uint32_t proximoMantS    = 0;      // 0 = sin definir
uint32_t ultimoGuardadoS = 0;
bool     alertaPC        = false;

uint8_t  alarma          = AL_NINGUNA;   // alarma de temperatura activa
bool     silenciada      = false;        // alguien pulsó "Silenciar" para la alarma actual
bool     calor           = false;
int      lecturasMalas   = 0, lecturasBuenas = 0;
bool     sensorFalla     = false;
uint32_t avisosPuerta    = 0;            // veces que se abrió la puerta con un ciclo activo
// Origen de la orden que se está ejecutando (para el registro de ciclos)
#define ORIGEN_USB   1
#define ORIGEN_WIFI  2
#define ORIGEN_WEB   3
uint8_t  origenOrden     = 0;
uint8_t  ventPct         = 0;            // velocidad del ventilador (%); siempre 0 sin ventilador
uint32_t ventArranqueHasta = 0;

unsigned long tMuestra = 0, tEstado = 0, tLCD = 0, ultimoRxMs = 0;
int      nMuestras = 0;
uint32_t sumaMv = 0;
bool     enviarYa = false;

void actualizarAlarma();
void aplicarRele();

struct Linea { char b[72]; uint8_t n; };
Linea lineaSerie = {{0}, 0};
Linea lineaRed   = {{0}, 0};

// ---------------------------------------------------------------
// Salida de mensajes: Monitor Serie y, si hay, la PC conectada por WiFi
void emitir(const char* s) {
  Serial.println(s);
  if (cliente && cliente.connected()) cliente.println(s);
}

void emitirf(const char* fmt, ...) {
  char b[128];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(b, sizeof(b), fmt, ap);
  va_end(ap);
  emitir(b);
}

// Único punto que toca el relé: los focos solo están ON si la lógica lo permite
void aplicarRele() {
  digitalWrite(RELE_PIN, ctl.focosEncendidos() ? NIVEL_ON : NIVEL_OFF);
}

bool alertaActiva() {
  return alertaPC || (proximoMantS > 0 && ctl.focosS >= proximoMantS);
}

void guardarHoras() {
  prefs.putUInt("focos", ctl.focosS);
  ultimoGuardadoS = ctl.focosS;
}

void guardarSiHaceFalta() {
  if (ctl.focosS == ultimoGuardadoS) return;
  if (ctl.estado != E_CICLO || ctl.focosS - ultimoGuardadoS >= GUARDAR_CADA_S) guardarHoras();
}

// ---------------------------------------------------------------
void enviarEstado() {
  emitirf("S,%d,%d,%lu,%lu,%lu,%d,%d", (int)ctl.estado, ctl.puertaAbierta ? 1 : 0,
          (unsigned long)ctl.restanteS, (unsigned long)ctl.totalS, (unsigned long)(ctl.totalS / 60),
          (int)alarma, silenciada ? 1 : 0);
}

void publicarTemperatura(float tMostrada, float tReal) {
  emitirf("D,%.1f,%.1f,%lu,%d,%d", tMostrada, tReal, (unsigned long)ctl.focosS, alertaActiva() ? 1 : 0, (int)ventPct);
}

// ---------------------------------------------------------------
#if USAR_VENTILADOR
// VENTILADOR: velocidad según la temperatura mostrada.
//   < 30 °C apagado · 30–45 °C de 40 % a 100 % · >= 45 °C 100 %
//   Sobrecalentamiento o falla del sensor: 100 % (falla segura).
void ventEscribir(uint32_t duty) {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcWrite(VENT_PIN, duty);
#else
  ledcWrite(0, duty);
#endif
}

void ventIniciar() {
  pinMode(VENT_PIN, OUTPUT);
  digitalWrite(VENT_PIN, LOW);
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcAttach(VENT_PIN, VENT_FREQ_HZ, VENT_BITS);
#else
  ledcSetup(0, VENT_FREQ_HZ, VENT_BITS);
  ledcAttachPin(VENT_PIN, 0);
#endif
  ventEscribir(0);
}

uint8_t ventObjetivo() {
  if (alarma != AL_NINGUNA) return 100;
  if (!filtroListo) return ventPct;              // aún sin lectura: no cambiar
  float t = tempFiltrada;
  if (ventPct == 0 && t < VENT_T_ENCENDER) return 0;
  if (ventPct > 0 && t < VENT_T_APAGAR) return 0;
  if (t >= VENT_T_MAXIMO) return 100;
  float f = (t - VENT_T_ENCENDER) / (VENT_T_MAXIMO - VENT_T_ENCENDER);
  if (f < 0) f = 0;
  return (uint8_t)(VENT_MIN_PCT + f * (100 - VENT_MIN_PCT) + 0.5f);
}

void actualizarVentilador() {
  uint8_t objetivo = ventObjetivo();
  uint32_t ahora = millis();
  if (ventPct == 0 && objetivo > 0) ventArranqueHasta = ahora + VENT_ARRANQUE_MS;
  ventPct = objetivo;
  uint32_t maxDuty = (1u << VENT_BITS) - 1;
  bool arrancando = ventPct > 0 && (int32_t)(ventArranqueHasta - ahora) > 0;
  ventEscribir(arrancando ? maxDuty : (uint32_t)ventPct * maxDuty / 100);
}
#else
void ventIniciar() {}             // sin ventilador: GPIO 27 sin usar
void actualizarVentilador() {}
#endif

// ---------------------------------------------------------------
// REGISTRO DE CICLOS (memoria interna, Preferences/NVS)
#define REG_MAX 60
#define RES_EN_CURSO     0
#define RES_COMPLETADO   1
#define RES_DETENIDO     2
#define RES_INTERRUMPIDO 3

struct RegCiclo {          // 32 bytes
  uint32_t n;              // número de ciclo (1, 2, 3...; nunca se repite en este equipo)
  uint32_t inicio, fin;    // fecha local en segundos desde 1970 (0 = sin fecha)
  uint32_t t0, t1;         // segundos desde el arranque del ESP32 (para poner la fecha después)
  uint16_t arranque;       // número de arranque del ESP32 en que ocurrió
  uint16_t minutos;
  uint16_t segFocos;       // segundos reales con los focos encendidos
  uint8_t  resultado, aperturas, origen, alarma;
  int16_t  tmax10;         // temperatura máxima del ciclo x 10
};

RegCiclo registro[REG_MAX];
uint32_t regUltimo = 0;          // número del último ciclo registrado
uint32_t idEquipo = 0;           // identifica a este ESP32 (para no mezclar registros)
uint16_t arranqueActual = 0;
int      regActivo = -1;         // posición del ciclo en curso dentro de `registro`
int64_t  relojBase = 0;          // epoch local - segundos desde el arranque (0 = sin hora)
volatile uint32_t horaWebPendiente = 0;   // hora que mandó el celular (la aplica el loop)

uint32_t segArranque() { return millis() / 1000; }
uint32_t ahoraEpoch() { return relojBase ? (uint32_t)(relojBase + segArranque()) : 0; }

void regGuardar() { prefs.putBytes("reg", registro, sizeof(registro)); }

void regCargar() {
  memset(registro, 0, sizeof(registro));
  if (prefs.getBytesLength("reg") == sizeof(registro)) prefs.getBytes("reg", registro, sizeof(registro));
  regUltimo = prefs.getUInt("regn", 0);
  idEquipo = prefs.getUInt("uid", 0);
  if (idEquipo == 0) {
    idEquipo = esp_random() | 1u;
    prefs.putUInt("uid", idEquipo);
  }
  arranqueActual = (uint16_t)(prefs.getUInt("boot", 0) + 1);
  prefs.putUInt("boot", arranqueActual);
  bool cambio = false;
  for (int i = 0; i < REG_MAX; i++) {    // ciclos que quedaron "en curso": se cortó la energía
    if (registro[i].n && registro[i].resultado == RES_EN_CURSO) {
      registro[i].resultado = RES_INTERRUMPIDO;
      cambio = true;
    }
  }
  if (cambio) regGuardar();
}

// Con la hora conocida, completa las fechas de los ciclos de este arranque que no la tenían
void ponerHora(uint32_t epoch) {
  if (epoch < 1600000000UL) return;      // hora no válida
  relojBase = (int64_t)epoch - segArranque();
  bool cambio = false;
  for (int i = 0; i < REG_MAX; i++) {
    RegCiclo &r = registro[i];
    if (!r.n || r.arranque != arranqueActual) continue;
    if (!r.inicio) { r.inicio = (uint32_t)(relojBase + r.t0); cambio = true; }
    if (!r.fin && r.resultado != RES_EN_CURSO) { r.fin = (uint32_t)(relojBase + r.t1); cambio = true; }
  }
  if (cambio) regGuardar();
}

void regInicio(uint32_t totalS) {
  int pos = (int)(regUltimo % REG_MAX);  // se sobrescribe el más antiguo
  RegCiclo &r = registro[pos];
  memset(&r, 0, sizeof(r));
  r.n = ++regUltimo;
  r.t0 = segArranque();
  r.inicio = ahoraEpoch();
  r.arranque = arranqueActual;
  r.minutos = (uint16_t)(totalS / 60);
  r.origen = origenOrden;
  r.tmax10 = (int16_t)lroundf(tempFiltrada * 10);
  r.resultado = RES_EN_CURSO;
  regActivo = pos;
  prefs.putUInt("regn", regUltimo);
  regGuardar();
}

void regFin(uint8_t resultado, uint32_t segFocos) {
  if (regActivo < 0) return;
  RegCiclo &r = registro[regActivo];
  r.resultado = resultado;
  r.segFocos = (uint16_t)(segFocos > 65535 ? 65535 : segFocos);
  r.t1 = segArranque();
  r.fin = ahoraEpoch();
  regActivo = -1;
  regGuardar();
}

// Mientras hay un ciclo: temperatura máxima y alarmas (en RAM; se guardan al terminar)
void regSeguir() {
  if (regActivo < 0) return;
  RegCiclo &r = registro[regActivo];
  int16_t t = (int16_t)lroundf(tempFiltrada * 10);
  if (t > r.tmax10) r.tmax10 = t;
  if (alarma != AL_NINGUNA) r.alarma = alarma;
}

void regEnviar(uint32_t desde) {
  for (uint32_t n = desde + 1; n <= regUltimo; n++) {
    if (regUltimo - n >= REG_MAX) continue;          // ya se sobrescribió
    const RegCiclo &r = registro[(n - 1) % REG_MAX];
    if (r.n != n || r.resultado == RES_EN_CURSO) continue;
    emitirf("L,%lu,%lu,%lu,%u,%u,%u,%u,%u,%d,%u", (unsigned long)r.n, (unsigned long)r.inicio,
            (unsigned long)r.fin, r.minutos, r.segFocos, r.resultado, r.aperturas, r.origen,
            (int)r.tmax10, r.alarma);
  }
  emitirf("L,END,%lu,%lu", (unsigned long)regUltimo, (unsigned long)idEquipo);
}

// Avisos de fin de ciclo. Siempre salen ANTES del siguiente "S" que muestra el nuevo estado.
void atenderEventos() {
  Evento e;
  while (ctl.sacarEvento(e)) {
    if (e.tipo == EV_INICIO) regInicio(e.a);
    else if (e.tipo == EV_FIN_COMPLETO) {
      regFin(RES_COMPLETADO, e.b);
      emitirf("E,DONE,%lu", (unsigned long)e.b);
    } else if (e.tipo == EV_FIN_DETENIDO) {
      regFin(RES_DETENIDO, e.b);
      emitirf("E,STOP,%lu", (unsigned long)e.b);
    } else if (e.tipo == EV_PUERTA_ABIERTA && e.b == 1) {   // aviso de 2 s en el celular y la PC
      avisosPuerta++;
      if (regActivo >= 0 && registro[regActivo].aperturas < 255) registro[regActivo].aperturas++;
      emitirf("E,DOOR,%lu", (unsigned long)e.a);
    }
    enviarYa = true;
  }
}


void enviarEstadoSiToca() {
  static int ultEstado = -1, ultAlarma = -1;
  static bool ultPuerta = false, ultSil = false;
  if ((int)ctl.estado != ultEstado || ctl.puertaAbierta != ultPuerta || (int)alarma != ultAlarma || silenciada != ultSil) {
    ultEstado = (int)ctl.estado;
    ultPuerta = ctl.puertaAbierta;
    ultAlarma = (int)alarma;
    ultSil = silenciada;
    enviarYa = true;
  }
  if (enviarYa || millis() - tEstado >= 1000) {
    enviarYa = false;
    tEstado = millis();
    enviarEstado();
  }
}

// ---------------------------------------------------------------
// Escribe una línea completa en la LCD (se rellena con espacios y se recorta a 16 caracteres)
void lcdLinea(int fila, const char* texto) {
  char b[17];
  snprintf(b, sizeof(b), "%-16.16s", texto);
#if USAR_LCD
  lcd.setCursor(0, fila);
  lcd.print(b);
#else
  (void)fila;
#endif
}

void actualizarLCD() {
  char l0[40], l1[40];
  const unsigned long rest = ctl.restanteS, tot = ctl.totalS;
  switch (ctl.estado) {
    case E_CICLO:
      snprintf(l0, sizeof(l0), "Ciclo %02lu:%02lu %3lum", rest / 60, rest % 60, tot / 60);
      snprintf(l1, sizeof(l1), "Focos ON %4.1f%cC", tempFiltrada, (char)223);
      break;
    case E_PUERTA:
      snprintf(l0, sizeof(l0), "PUERTA ABIERTA");
      snprintf(l1, sizeof(l1), "Focos apagados");
      break;
    case E_ESPERA:
      snprintf(l0, sizeof(l0), "Puerta cerrada");
      snprintf(l1, sizeof(l1), "Continuar/Apagar");
      break;
    case E_ALARMA:
      snprintf(l0, sizeof(l0), alarma == AL_SENSOR ? "!! FALLA SENSOR" : "!! SOBRECALOR");
      snprintf(l1, sizeof(l1), "Focos apagados");
      break;
    default:  // E_REPOSO
      snprintf(l0, sizeof(l0), "Temp: %5.1f%cC", tempFiltrada, (char)223);
      if (alarma == AL_SENSOR)
        snprintf(l0, sizeof(l0), "!! FALLA SENSOR");
      if (alarma != AL_NINGUNA)
        snprintf(l1, sizeof(l1), alarma == AL_SENSOR ? "Revisa el LM35" : "!! SOBRECALOR");
      else if (ctl.puertaAbierta)
        snprintf(l1, sizeof(l1), "PUERTA ABIERTA");
      else if (alertaActiva() && ((millis() / 2000) % 2 == 0))
        snprintf(l1, sizeof(l1), "!! MANTENIMIENTO");
      else
        snprintf(l1, sizeof(l1), "Listo %7.1f h", ctl.focosS / 3600.0);
      break;
  }
  lcdLinea(0, l0);
  lcdLinea(1, l1);
}

void actualizarLCDSiToca() {
  static int ultEstado = -1, ultAlarma = -1;
  static bool ultPuerta = false;
  bool cambio = ((int)ctl.estado != ultEstado) || (ctl.puertaAbierta != ultPuerta) || ((int)alarma != ultAlarma);
  if (cambio || millis() - tLCD >= 500) {
    ultEstado = (int)ctl.estado;
    ultPuerta = ctl.puertaAbierta;
    ultAlarma = (int)alarma;
    tLCD = millis();
    actualizarLCD();
  }
}

// ---------------------------------------------------------------
// Toma una muestra cada RETARDO_MUESTRA ms sin bloquear el programa
void muestrear() {
  if (millis() - tMuestra < RETARDO_MUESTRA) return;
  tMuestra = millis();

  sumaMv += analogReadMilliVolts(LM35_PIN);
  nMuestras++;
  if (nMuestras < MUESTRAS) return;

  float mv = sumaMv / (float)MUESTRAS;
  float tempReal = mv / 10.0f;                           // LM35: 10 mV por °C
  sumaMv = 0;
  nMuestras = 0;

  // Falla del sensor: lectura imposible varias veces seguidas
  bool mala = (mv < LM35_MIN_MV) || (mv > LM35_MAX_MV);
  if (mala) { lecturasMalas++; lecturasBuenas = 0; }
  else      { lecturasBuenas++; lecturasMalas = 0; }
  if (!sensorFalla && lecturasMalas >= VENTANAS_FALLA) sensorFalla = true;
  if (sensorFalla && lecturasBuenas >= VENTANAS_FALLA) { sensorFalla = false; filtroListo = false; }
  if (mala) {                       // no se usa una lectura imposible para la temperatura
    actualizarAlarma();
    actualizarVentilador();
    publicarTemperatura(tempFiltrada, tempReal);
    return;
  }

  if (recalibrar) {
    offsetC = usarBase ? (tempBase - tempReal) : 0;
    recalibrar = false;
    filtroListo = false;
  }

  float t = tempReal + offsetC;
  if (!filtroListo) { tempFiltrada = t; filtroListo = true; }
  else tempFiltrada += FILTRO * (t - tempFiltrada);

  // Sobrecalentamiento con histéresis
  if (!calor && tempFiltrada >= TEMP_ALARMA_C) calor = true;
  else if (calor && tempFiltrada < TEMP_REARME_C) calor = false;

  actualizarAlarma();
  actualizarVentilador();
  publicarTemperatura(tempFiltrada, tempReal);
}

void actualizarAlarma() {
  uint8_t nueva = sensorFalla ? AL_SENSOR : (calor ? AL_CALOR : AL_NINGUNA);
  if (nueva == alarma) return;
  if (nueva != AL_NINGUNA) silenciada = false;   // una alarma nueva vuelve a sonar
  alarma = nueva;
  if (alarma == AL_NINGUNA) silenciada = false;
  ctl.ponerBloqueo(alarma != AL_NINGUNA);
  aplicarRele();
  enviarYa = true;
}

// ---------------------------------------------------------------
// Ejecuta una orden y deja la respuesta en `out` (vacía si no hay respuesta).
void procesarComando(char* c, char* out, size_t n_out) {
  out[0] = 0;
#define RESP(...) snprintf(out, n_out, __VA_ARGS__)
  while (*c == ' ' || *c == '\t') c++;
  size_t n = strlen(c);
  while (n > 0 && (c[n - 1] == ' ' || c[n - 1] == '\t')) c[--n] = 0;
  if (n == 0) return;

  if (!strcasecmp(c, "PING")) {
    RESP("PONG");
  } else if (!strcasecmp(c, "STATUS")) {
    enviarYa = true;
  } else if (!strncasecmp(c, "START:", 6)) {
    const char* err = ctl.iniciar((uint32_t)atoi(c + 6), millis());
    if (err) RESP("ERR,%s", err);
    else RESP("OK,START");
  } else if (!strcasecmp(c, "CONTINUE")) {
    const char* err = ctl.continuar(millis());
    if (err) RESP("ERR,%s", err);
    else RESP("OK,CONTINUE");
  } else if (!strcasecmp(c, "STOP")) {
    ctl.detener();
    RESP("OK,STOP");
  } else if (!strncasecmp(c, "BASE:", 5)) {
    const char* v = c + 5;
    while (*v == ' ') v++;
    if (!strcasecmp(v, "OFF")) {
      if (usarBase) { usarBase = false; recalibrar = true; }
    } else {
      float nb = (float)atof(v);
      if (!usarBase || fabsf(nb - tempBase) > 0.01f) {   // solo recalibra si cambió
        tempBase = nb;
        usarBase = true;
        recalibrar = true;
      }
    }
    RESP("OK,BASE");
  } else if (!strncasecmp(c, "HORAS:", 6)) {
    ctl.focosS = strtoul(c + 6, NULL, 10);
    guardarHoras();
    RESP("OK,HORAS");
  } else if (!strncasecmp(c, "NEXT:", 5)) {
    proximoMantS = strtoul(c + 5, NULL, 10);
    prefs.putUInt("next", proximoMantS);
    RESP("OK,NEXT");
  } else if (!strncasecmp(c, "ALERT:", 6)) {
    alertaPC = (atoi(c + 6) == 1);
    RESP("OK,ALERT");
  } else if (!strcasecmp(c, "MUTE")) {
    if (alarma != AL_NINGUNA) silenciada = true;
    RESP("OK,MUTE");
  } else if (!strncasecmp(c, "TIME:", 5)) {
    ponerHora(strtoul(c + 5, NULL, 10));
    RESP("OK,TIME");
  } else if (!strncasecmp(c, "LOG:", 4)) {
    regEnviar(strtoul(c + 4, NULL, 10));
  } else {
    RESP("ERR,CMD");
  }
#undef RESP
}

// Órdenes del Monitor Serie o de la PC: la respuesta sale por los dos
void procesarYEmitir(char* c) {
  char out[64];
  procesarComando(c, out, sizeof(out));
  if (out[0]) emitir(out);
}


void alimentar(Linea &L, char c) {
  if (c == '\n' || c == '\r') {
    if (L.n > 0) {
      L.b[L.n] = 0;
      L.n = 0;
      origenOrden = (&L == &lineaSerie) ? ORIGEN_USB : ORIGEN_WIFI;
      procesarYEmitir(L.b);
    }
  } else if (L.n < sizeof(L.b) - 1) {
    L.b[L.n++] = c;
  } else {
    L.n = 0;   // línea demasiado larga: se descarta
  }
}

void leerSerie() {
  while (Serial.available()) {
    int c = Serial.read();
    if (c >= 0) alimentar(lineaSerie, (char)c);
  }
}

void atenderRed() {
  WiFiClient nuevo = servidor.available();
  if (nuevo) {
    if (cliente) cliente.stop();       // una sola PC a la vez: la nueva reemplaza a la anterior
    cliente = nuevo;
    cliente.setNoDelay(true);
    lineaRed.n = 0;
    ultimoRxMs = millis();
    cliente.println("READY,ESP32-DESINF,3");
    enviarYa = true;
  }
  if (cliente) {
    while (cliente.available()) {
      int c = cliente.read();
      if (c < 0) break;
      ultimoRxMs = millis();
      alimentar(lineaRed, (char)c);
    }
    // La app manda PING cada pocos segundos: si deja de llegar nada, se cierra la conexión
    if (!cliente.connected() || (millis() - ultimoRxMs) > SIN_ACTIVIDAD_MS) cliente.stop();
  }
}

// ---------------------------------------------------------------
// PÁGINA WEB (celular / navegador). Corre en su propia tarea (núcleo 0) para que un cliente
// lento nunca frene el loop de seguridad. No toca la lógica directamente:
//   - las órdenes pasan por una cola y las ejecuta el loop;
//   - el estado se lee de una copia que el loop actualiza en cada vuelta.
struct OrdenWeb { char t[24]; };
struct RespuestaWeb { char t[48]; };
struct Instantanea {
  uint8_t  e, p, a, s, mt;
  uint32_t r, d, h, n;
  float    t;
  uint8_t  v;
};
QueueHandle_t colaOrdenes = nullptr, colaRespuestas = nullptr;
portMUX_TYPE muxWeb = portMUX_INITIALIZER_UNLOCKED;
Instantanea foto = {};

void actualizarFoto() {
  Instantanea f;
  f.e = (uint8_t)ctl.estado;
  f.p = ctl.puertaAbierta ? 1 : 0;
  f.a = alarma;
  f.s = silenciada ? 1 : 0;
  f.mt = (proximoMantS > 0 && ctl.focosS >= proximoMantS) || alertaPC ? 1 : 0;
  f.r = ctl.restanteS;
  f.d = ctl.totalS;
  f.h = ctl.focosS;
  f.n = avisosPuerta;
  f.t = tempFiltrada;
  f.v = ventPct;
  portENTER_CRITICAL(&muxWeb);
  foto = f;
  portEXIT_CRITICAL(&muxWeb);
}

// Lo llama el loop: ejecuta las órdenes que llegaron por la web
void atenderOrdenesWeb() {
  OrdenWeb o;
  while (colaOrdenes && xQueueReceive(colaOrdenes, &o, 0) == pdTRUE) {
    RespuestaWeb r;
    origenOrden = ORIGEN_WEB;
    procesarComando(o.t, r.t, sizeof(r.t));
    if (r.t[0]) Serial.println(r.t);
    xQueueSend(colaRespuestas, &r, 0);
  }
}

void webPagina() {
  web.sendHeader("Cache-Control", "no-store");
  web.send(200, "text/html; charset=utf-8", PAGINA_WEB);
}

void webEstado() {
  if (web.hasArg("t")) horaWebPendiente = strtoul(web.arg("t").c_str(), NULL, 10);   // hora del celular
  Instantanea f;
  portENTER_CRITICAL(&muxWeb);
  f = foto;
  portEXIT_CRITICAL(&muxWeb);
  char b[200];
  snprintf(b, sizeof(b),
           "{\"e\":%u,\"p\":%u,\"r\":%lu,\"d\":%lu,\"m\":%lu,\"t\":%.1f,\"h\":%lu,\"a\":%u,\"s\":%u,\"mt\":%u,\"n\":%lu,\"v\":%u}",
           f.e, f.p, (unsigned long)f.r, (unsigned long)f.d, (unsigned long)(f.d / 60), f.t,
           (unsigned long)f.h, f.a, f.s, f.mt, (unsigned long)f.n, f.v);
  web.sendHeader("Cache-Control", "no-store");
  web.send(200, "application/json", b);
}

// Desde la web solo se permiten las órdenes de la pantalla principal
bool ordenWebPermitida(const char* c) {
  return !strncasecmp(c, "START:", 6) || !strcasecmp(c, "CONTINUE") || !strcasecmp(c, "STOP") || !strcasecmp(c, "MUTE");
}

void webOrden() {
  String arg = web.arg("c");
  OrdenWeb o;
  snprintf(o.t, sizeof(o.t), "%s", arg.c_str());
  if (!ordenWebPermitida(o.t)) {
    web.send(400, "application/json", "{\"ok\":false,\"r\":\"ERR,CMD\"}");
    return;
  }
  xQueueReset(colaRespuestas);
  RespuestaWeb r;
  bool hay = xQueueSend(colaOrdenes, &o, pdMS_TO_TICKS(200)) == pdTRUE &&
             xQueueReceive(colaRespuestas, &r, pdMS_TO_TICKS(1500)) == pdTRUE;
  char b[96];
  if (!hay) snprintf(b, sizeof(b), "{\"ok\":false,\"r\":\"ERR,TIMEOUT\"}");
  else snprintf(b, sizeof(b), "{\"ok\":%s,\"r\":\"%s\"}", strncmp(r.t, "OK", 2) == 0 ? "true" : "false", r.t);
  web.send(200, "application/json", b);
}

void tareaWeb(void*) {
  for (;;) {
    web.handleClient();
    vTaskDelay(pdMS_TO_TICKS(2));
  }
}

void iniciarWeb() {
  colaOrdenes = xQueueCreate(4, sizeof(OrdenWeb));
  colaRespuestas = xQueueCreate(4, sizeof(RespuestaWeb));
  actualizarFoto();
  web.on("/", HTTP_GET, webPagina);
  web.on("/api/estado", HTTP_GET, webEstado);
  web.on("/api/cmd", HTTP_POST, webOrden);
  web.onNotFound(webPagina);              // cualquier otra dirección muestra la página
  web.begin();
  xTaskCreatePinnedToCore(tareaWeb, "web", 8192, nullptr, 1, nullptr, 0);
}

// ---------------------------------------------------------------
void setup() {
  // Lo primero: focos apagados (se fija el nivel ANTES y DESPUÉS de declarar el pin como salida)
  digitalWrite(RELE_PIN, NIVEL_OFF);
  pinMode(RELE_PIN, OUTPUT);
  digitalWrite(RELE_PIN, NIVEL_OFF);
  // Pull-down: sin el microswitch presionado el pin queda en LOW (puerta abierta).
  // Se pone también una resistencia externa de 10 kΩ a GND: la interna es débil.
  pinMode(PUERTA_PIN, PUERTA_CERRADA_EN == HIGH ? INPUT_PULLDOWN : INPUT_PULLUP);
  ventIniciar();

  Serial.begin(115200);

#if USAR_LCD
  Wire.begin(SDA_PIN, SCL_PIN);
  lcd.init();
  lcd.backlight();
#endif

  analogReadResolution(12);
  analogSetPinAttenuation(LM35_PIN, ADC_11db);

  prefs.begin("equipo", false);
  ctl.focosS      = prefs.getUInt("focos", 0);
  proximoMantS    = prefs.getUInt("next", 0);
  ultimoGuardadoS = ctl.focosS;
  regCargar();

  lcdLinea(0, "Iniciando...");
  lcdLinea(1, "Creando WiFi...");

  // Zona WiFi propia del equipo
  WiFi.mode(WIFI_AP);
  bool wifiOk = WiFi.softAP(WIFI_SSID, WIFI_PASS, WIFI_CANAL, 0, MAX_CLIENTES_WIFI);
  servidor.begin();
  iniciarWeb();
  IPAddress ip = WiFi.softAPIP();

  if (wifiOk) {
    char dir[32];
    lcdLinea(0, "Red WiFi:");
    lcdLinea(1, WIFI_SSID);
    if (USAR_LCD) delay(1500);
    snprintf(dir, sizeof(dir), "%d.%d.%d.%d", ip[0], ip[1], ip[2], ip[3]);
    lcdLinea(0, "IP del equipo:");
    lcdLinea(1, dir);
    if (USAR_LCD) delay(1500);
  } else {
    lcdLinea(0, "ERROR WiFi");
    lcdLinea(1, "Reinicia equipo");
    if (USAR_LCD) delay(3000);
  }

  for (int i = 0; i < 10; i++) {          // descarte para estabilizar el ADC
    analogReadMilliVolts(LM35_PIN);
    delay(10);
  }

  tMuestra = millis();
  tEstado = millis();
  tLCD = millis();

  Serial.println("READY,ESP32-DESINF,3");
  Serial.printf("WiFi %s  IP %d.%d.%d.%d  puerto %d  web http://%d.%d.%d.%d\n", WIFI_SSID, ip[0], ip[1], ip[2], ip[3],
                TCP_PORT, ip[0], ip[1], ip[2], ip[3]);
}

void loop() {
  // 1) Seguridad primero: puerta, tiempo y relé, antes de cualquier comunicación
  uint32_t ahora = millis();
  ctl.leerPuerta(digitalRead(PUERTA_PIN) != PUERTA_CERRADA_EN, ahora);
  ctl.actualizar(ahora);
  aplicarRele();

  // 2) Órdenes de la PC (WiFi), del celular (web) o del Monitor Serie
  leerSerie();
  atenderRed();
  atenderOrdenesWeb();
  if (horaWebPendiente) {
    uint32_t h = horaWebPendiente;
    horaWebPendiente = 0;
    ponerHora(h);
  }
  aplicarRele();

  // 3) Avisos, memoria, pantalla y temperatura
  atenderEventos();
  guardarSiHaceFalta();
  enviarEstadoSiToca();
  actualizarLCDSiToca();
  muestrear();
  regSeguir();
  actualizarVentilador();
  actualizarFoto();
}
