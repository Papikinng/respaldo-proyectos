/*
  Equipo de desinfección · ESP32 con zona WiFi + LCD 16x2 I2C + LM35 + relé de focos + sensor de puerta

  Conexiones:
    LCD I2C        -> VCC = 5V/VIN, GND = GND, SDA = GPIO25, SCL = GPIO26
    LM35           -> +Vs = 5V/VIN, GND = GND, OUT = GPIO34
    Módulo relé    -> IN = GPIO32 (VCC = 5V, GND = GND)      <- controla los focos
    Sensor puerta  -> un cable a GPIO33 y el otro a GND      <- contacto CERRADO = puerta cerrada
                      (reed + imán o final de carrera; si el cable se corta, el equipo
                       lo interpreta como "puerta abierta" y apaga los focos)

  Librería necesaria: "LiquidCrystal I2C" de Frank de Brabander
  (WiFi, Wire y Preferences vienen con el soporte de ESP32 de Espressif, versión 2.x o 3.x)

  COMUNICACIÓN
    El ESP32 crea su propia red WiFi (WIFI_SSID / WIFI_PASS). La PC se conecta a esa red y la
    interfaz de VS Code se enlaza por TCP a 192.168.4.1:5000. El mismo protocolo funciona
    también por el Monitor Serie (115200) para pruebas.

  SEGURIDAD (la hace el propio ESP32, no depende de la PC ni del WiFi):
    - Los focos solo se encienden con un ciclo activo Y la puerta cerrada.
    - Si la puerta se abre, los focos se apagan al instante y el ciclo queda en pausa.
    - Al cerrar la puerta los focos NO se reencienden solos: hay que pulsar
      "Continuar ciclo" o "Apagar ciclo".
    - Si se va la luz o se reinicia el ESP32, arranca con los focos apagados.
    - Si se pierde el WiFi o se cierra la app, el ciclo sigue y la puerta sigue mandando.

  Horas de uso = tiempo con los focos encendidos (se guarda en memoria no volátil).

  Protocolo (una línea por mensaje)
    ESP32 -> PC
      READY,ESP32-DESINF,3
      D,<temp>,<temp_real>,<segundos_focos>,<alerta 0/1>               cada 1.5 s
      S,<estado>,<puerta_abierta 0/1>,<restante_s>,<duracion_s>,<min>  cada 1 s y al cambiar
          estado: 0 = listo, 1 = ciclo en curso, 2 = puerta abierta (pausa),
                  3 = puerta cerrada, esperando decisión
      E,DONE,<seg_con_focos>  |  E,STOP,<seg_con_focos>                fin de ciclo
      OK,<cmd> | ERR,<DOOR|BUSY|STATE|ARG|CMD> | PONG
    PC -> ESP32
      START:<min>   inicia un ciclo (1-120 min), solo si está listo y la puerta está cerrada
      CONTINUE      reanuda el ciclo (solo con la puerta cerrada y en espera)
      STOP          apaga el ciclo
      PING | STATUS | BASE:23.0 | BASE:OFF | HORAS:<seg> | NEXT:<seg> | ALERT:0|1
*/

#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <strings.h>
#include <math.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <Preferences.h>
#include <WiFi.h>
#include "control_ciclo.h"

// ---------------- Red WiFi (la crea el ESP32) ----------------
#define WIFI_SSID   "DESINFECCION-ESP32"
#define WIFI_PASS   "desinfeccion2026"   // mínimo 8 caracteres. CÁMBIALA.
#define WIFI_CANAL  6
#define TCP_PORT    5000
#ifndef SIN_ACTIVIDAD_MS
#define SIN_ACTIVIDAD_MS  10000          // sin recibir nada de la PC en 10 s -> se corta la conexión
#endif

// ---------------- Pines ----------------
#define SDA_PIN     25
#define SCL_PIN     26
#define LM35_PIN    34      // Solo entrada, ADC1
#define RELE_PIN    32      // Salida al módulo relé de los focos
#define PUERTA_PIN  33      // Entrada del sensor de puerta (usa pull-up interno)

// ---------------- Lógica del relé y de la puerta ----------------
#define RELE_ACTIVO_EN     LOW    // La mayoría de módulos relé se activan con LOW. Si el tuyo es al revés, pon HIGH
#define PUERTA_CERRADA_EN  LOW    // Nivel que lee el pin cuando la puerta está cerrada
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

// ---------------- Horas de focos ----------------
#define GUARDAR_CADA_S   60     // Guarda las horas de focos cada minuto de uso (y al terminar/pausar)

ControlCiclo ctl;
LiquidCrystal_I2C lcd(LCD_ADDR, LCD_COLS, LCD_ROWS);
Preferences prefs;
WiFiServer servidor(TCP_PORT);
WiFiClient cliente;

float tempBase = BASE_INICIAL;
bool  usarBase = true, recalibrar = true, filtroListo = false;
float offsetC = 0, tempFiltrada = 0;

uint32_t proximoMantS    = 0;      // 0 = sin definir
uint32_t ultimoGuardadoS = 0;
bool     alertaPC        = false;

unsigned long tMuestra = 0, tEstado = 0, tLCD = 0, ultimoRxMs = 0;
int      nMuestras = 0;
uint32_t sumaMv = 0;
bool     enviarYa = false;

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
  emitirf("S,%d,%d,%lu,%lu,%lu", (int)ctl.estado, ctl.puertaAbierta ? 1 : 0,
          (unsigned long)ctl.restanteS, (unsigned long)ctl.totalS, (unsigned long)(ctl.totalS / 60));
}

void publicarTemperatura(float tMostrada, float tReal) {
  emitirf("D,%.1f,%.1f,%lu,%d", tMostrada, tReal, (unsigned long)ctl.focosS, alertaActiva() ? 1 : 0);
}

// Avisos de fin de ciclo. Siempre salen ANTES del siguiente "S" que muestra el nuevo estado.
void atenderEventos() {
  Evento e;
  while (ctl.sacarEvento(e)) {
    if (e.tipo == EV_FIN_COMPLETO) emitirf("E,DONE,%lu", (unsigned long)e.b);
    else if (e.tipo == EV_FIN_DETENIDO) emitirf("E,STOP,%lu", (unsigned long)e.b);
    enviarYa = true;
  }
}

void enviarEstadoSiToca() {
  static int ultEstado = -1;
  static bool ultPuerta = false;
  if ((int)ctl.estado != ultEstado || ctl.puertaAbierta != ultPuerta) {
    ultEstado = (int)ctl.estado;
    ultPuerta = ctl.puertaAbierta;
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
  lcd.setCursor(0, fila);
  lcd.print(b);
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
    default:  // E_REPOSO
      snprintf(l0, sizeof(l0), "Temp: %5.1f%cC", tempFiltrada, (char)223);
      if (ctl.puertaAbierta)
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
  static int ultEstado = -1;
  static bool ultPuerta = false;
  bool cambio = ((int)ctl.estado != ultEstado) || (ctl.puertaAbierta != ultPuerta);
  if (cambio || millis() - tLCD >= 500) {
    ultEstado = (int)ctl.estado;
    ultPuerta = ctl.puertaAbierta;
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

  float tempReal = (sumaMv / (float)MUESTRAS) / 10.0f;   // LM35: 10 mV por °C
  sumaMv = 0;
  nMuestras = 0;

  if (recalibrar) {
    offsetC = usarBase ? (tempBase - tempReal) : 0;
    recalibrar = false;
    filtroListo = false;
  }

  float t = tempReal + offsetC;
  if (!filtroListo) { tempFiltrada = t; filtroListo = true; }
  else tempFiltrada += FILTRO * (t - tempFiltrada);

  publicarTemperatura(tempFiltrada, tempReal);
}

// ---------------------------------------------------------------
void procesarComando(char* c) {
  while (*c == ' ' || *c == '\t') c++;
  size_t n = strlen(c);
  while (n > 0 && (c[n - 1] == ' ' || c[n - 1] == '\t')) c[--n] = 0;
  if (n == 0) return;

  if (!strcasecmp(c, "PING")) {
    emitir("PONG");
  } else if (!strcasecmp(c, "STATUS")) {
    enviarYa = true;
  } else if (!strncasecmp(c, "START:", 6)) {
    const char* err = ctl.iniciar((uint32_t)atoi(c + 6), millis());
    if (err) emitirf("ERR,%s", err);
    else emitir("OK,START");
  } else if (!strcasecmp(c, "CONTINUE")) {
    const char* err = ctl.continuar(millis());
    if (err) emitirf("ERR,%s", err);
    else emitir("OK,CONTINUE");
  } else if (!strcasecmp(c, "STOP")) {
    ctl.detener();
    emitir("OK,STOP");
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
    emitir("OK,BASE");
  } else if (!strncasecmp(c, "HORAS:", 6)) {
    ctl.focosS = strtoul(c + 6, NULL, 10);
    guardarHoras();
    emitir("OK,HORAS");
  } else if (!strncasecmp(c, "NEXT:", 5)) {
    proximoMantS = strtoul(c + 5, NULL, 10);
    prefs.putUInt("next", proximoMantS);
    emitir("OK,NEXT");
  } else if (!strncasecmp(c, "ALERT:", 6)) {
    alertaPC = (atoi(c + 6) == 1);
    emitir("OK,ALERT");
  } else {
    emitir("ERR,CMD");
  }
}

void alimentar(Linea &L, char c) {
  if (c == '\n' || c == '\r') {
    if (L.n > 0) {
      L.b[L.n] = 0;
      L.n = 0;
      procesarComando(L.b);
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
void setup() {
  // Lo primero: focos apagados (se fija el nivel ANTES y DESPUÉS de declarar el pin como salida)
  digitalWrite(RELE_PIN, NIVEL_OFF);
  pinMode(RELE_PIN, OUTPUT);
  digitalWrite(RELE_PIN, NIVEL_OFF);
  pinMode(PUERTA_PIN, INPUT_PULLUP);

  Serial.begin(115200);

  Wire.begin(SDA_PIN, SCL_PIN);
  lcd.init();
  lcd.backlight();

  analogReadResolution(12);
  analogSetPinAttenuation(LM35_PIN, ADC_11db);

  prefs.begin("equipo", false);
  ctl.focosS      = prefs.getUInt("focos", 0);
  proximoMantS    = prefs.getUInt("next", 0);
  ultimoGuardadoS = ctl.focosS;

  lcdLinea(0, "Iniciando...");
  lcdLinea(1, "Creando WiFi...");

  // Zona WiFi propia del equipo
  WiFi.mode(WIFI_AP);
  bool wifiOk = WiFi.softAP(WIFI_SSID, WIFI_PASS, WIFI_CANAL, 0, 2);
  servidor.begin();
  IPAddress ip = WiFi.softAPIP();

  if (wifiOk) {
    char dir[32];
    lcdLinea(0, "Red WiFi:");
    lcdLinea(1, WIFI_SSID);
    delay(1500);
    snprintf(dir, sizeof(dir), "%d.%d.%d.%d", ip[0], ip[1], ip[2], ip[3]);
    lcdLinea(0, "IP del equipo:");
    lcdLinea(1, dir);
    delay(1500);
  } else {
    lcdLinea(0, "ERROR WiFi");
    lcdLinea(1, "Reinicia equipo");
    delay(3000);
  }

  for (int i = 0; i < 10; i++) {          // descarte para estabilizar el ADC
    analogReadMilliVolts(LM35_PIN);
    delay(10);
  }

  tMuestra = millis();
  tEstado = millis();
  tLCD = millis();

  Serial.println("READY,ESP32-DESINF,3");
  Serial.printf("WiFi %s  IP %d.%d.%d.%d  puerto %d\n", WIFI_SSID, ip[0], ip[1], ip[2], ip[3], TCP_PORT);
}

void loop() {
  // 1) Seguridad primero: puerta, tiempo y relé, antes de cualquier comunicación
  uint32_t ahora = millis();
  ctl.leerPuerta(digitalRead(PUERTA_PIN) != PUERTA_CERRADA_EN, ahora);
  ctl.actualizar(ahora);
  aplicarRele();

  // 2) Órdenes de la PC (WiFi) o del Monitor Serie
  leerSerie();
  atenderRed();
  aplicarRele();

  // 3) Avisos, memoria, pantalla y temperatura
  atenderEventos();
  guardarSiHaceFalta();
  enviarEstadoSiToca();
  actualizarLCDSiToca();
  muestrear();
}
