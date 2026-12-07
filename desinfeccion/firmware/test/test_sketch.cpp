// Prueba el .ino COMPLETO (WiFi, relé, puerta, protocolo, memoria) con librerías falsas.
// g++ -std=c++17 -Wall -Wextra -Imocks test_sketch.cpp -o t && ./t
#include "Arduino.h"
#ifndef USAR_LCD
#define USAR_LCD 1   // las pruebas revisan también los textos de la pantalla opcional
#endif
#include "../esp32_desinfeccion/esp32_desinfeccion.ino"

static int fallos = 0;
#define CHECK(c) do { if (!(c)) { printf("FALLA línea %d: %s\n", __LINE__, #c); fallos++; } } while (0)

static std::shared_ptr<ClienteImpl> cl;

static void una_vuelta(uint32_t ms = 5) { mock_millis += ms; loop(); }
static void paso(uint32_t ms) { uint32_t fin = mock_millis + ms; while (mock_millis < fin) una_vuelta(); }
static bool rele_on() { return mock_pin_out[RELE_PIN] == NIVEL_ON; }
static void puerta(bool abierta) { mock_pin_in[PUERTA_PIN] = abierta ? (PUERTA_CERRADA_EN == HIGH ? LOW : HIGH) : PUERTA_CERRADA_EN; }
static void esperar(uint32_t ms) { for (uint32_t i = 0; i < ms / 1000; i++) { cl->rx += "PING\n"; paso(1000); } }
static void enviar(const char* s) { cl->rx += s; cl->rx += "\n"; paso(10); }
static bool tiene(const std::string &h, const char* x) { return h.find(x) != std::string::npos; }
static std::string ultima(const std::string &h, const char* prefijo) {
  size_t pos = std::string::npos, ini = 0;
  while (true) {
    size_t f = h.find(prefijo, ini);
    if (f == std::string::npos) break;
    if (f == 0 || h[f - 1] == '\n') pos = f;
    ini = f + 1;
  }
  if (pos == std::string::npos) return "";
  size_t fin = h.find('\r', pos);
  if (fin == std::string::npos) fin = h.find('\n', pos);
  return h.substr(pos, fin - pos);
}
static bool empieza(const std::string &s, const char* p) { return s.rfind(p, 0) == 0; }

int main() {
  mock_mv = 280;
  puerta(false);                                  // puerta cerrada desde el arranque
  setup();
  CHECK(mock_pin_out[RELE_PIN] == NIVEL_OFF);     // focos apagados al encender
  CHECK(tiene(Serial.out, "READY,ESP32-DESINF,3"));
  CHECK(std::string(mock_lcd[0], 16) == "IP del equipo:  ");
  paso(1000);
  CHECK(empieza(ultima(Serial.out, "S,"), "S,0,0,0,0,0"));
  CHECK(empieza(std::string(mock_lcd[0], 6), "Temp: "));
  CHECK(std::string(mock_lcd[1], 5) == "Listo");

  // ---- La PC se conecta por WiFi
  cl = std::make_shared<ClienteImpl>();
  mock_pending_client = cl;
  paso(50);
  CHECK(tiene(cl->tx, "READY,ESP32-DESINF,3"));
  CHECK(tiene(cl->tx, "S,0,0,"));
  paso(2000);
  CHECK(tiene(cl->tx, "D,23.0,28.0,0,0"));        // base de 23 °C aplicada al arrancar

  // ---- Iniciar un ciclo de 10 min
  cl->tx.clear();
  enviar("START:10");
  CHECK(tiene(cl->tx, "OK,START"));
  CHECK(rele_on());
  CHECK(empieza(ultima(cl->tx, "S,"), "S,1,0,"));
  paso(5000);
  CHECK(ctl.restanteS >= 594 && ctl.restanteS <= 596);
  CHECK(std::string(mock_lcd[0], 5) == "Ciclo");
  CHECK(std::string(mock_lcd[1], 8) == "Focos ON");

  // ---- Abrir la puerta: los focos se apagan EN LA MISMA VUELTA del loop
  puerta(true);
  una_vuelta();
  CHECK(!rele_on());
  paso(20);
  CHECK(empieza(ultima(cl->tx, "S,"), "S,2,1,"));
  CHECK(std::string(mock_lcd[0], 14) == "PUERTA ABIERTA");
  CHECK(Preferences::nvs()["focos"] == ctl.focosS);     // horas guardadas al pausar

  // ---- El tiempo no corre con la puerta abierta; START y CONTINUE se rechazan
  uint32_t rest = ctl.restanteS;
  esperar(30000);
  CHECK(ctl.restanteS == rest);
  cl->tx.clear();
  enviar("CONTINUE");
  CHECK(tiene(cl->tx, "ERR,STATE"));
  enviar("START:10");
  CHECK(tiene(cl->tx, "ERR,BUSY"));
  CHECK(!rele_on());

  // ---- Cerrar la puerta: queda en espera, NO enciende solo
  puerta(false);
  paso(1500);
  CHECK(empieza(ultima(cl->tx, "S,"), "S,3,0,"));
  CHECK(!rele_on());
  CHECK(std::string(mock_lcd[1], 16) == "Continuar/Apagar");
  esperar(120000);
  CHECK(!rele_on() && ctl.restanteS == rest);

  // ---- Continuar
  cl->tx.clear();
  enviar("PING");
  CHECK(tiene(cl->tx, "PONG"));
  enviar("CONTINUE");
  CHECK(tiene(cl->tx, "OK,CONTINUE"));
  CHECK(rele_on());
  CHECK(empieza(ultima(cl->tx, "S,"), "S,1,0,"));

  // ---- Hasta el final: E,DONE sale ANTES del S que muestra el estado de reposo
  cl->tx.clear();
  for (uint32_t i = 0; i < 700 && ctl.estado == E_CICLO; i++) { cl->rx += "PING\n"; paso(1000); }
  CHECK(ctl.estado == E_REPOSO);
  CHECK(!rele_on());
  size_t pE = cl->tx.find("E,DONE,");
  size_t pS0 = cl->tx.find("S,0,");
  CHECK(pE != std::string::npos && pS0 != std::string::npos && pE < pS0);
  CHECK(ultima(cl->tx, "E,DONE,") == "E,DONE,600");
  CHECK(Preferences::nvs()["focos"] == 600);
  CHECK(std::string(mock_lcd[1], 5) == "Listo");

  // ---- Rechazos de START
  cl->tx.clear();
  puerta(true); paso(50);
  enviar("START:10");  CHECK(tiene(cl->tx, "ERR,DOOR"));
  CHECK(std::string(mock_lcd[1], 14) == "PUERTA ABIERTA");
  puerta(false); paso(500);
  enviar("START:0");   CHECK(tiene(cl->tx, "ERR,ARG"));
  enviar("START:121"); CHECK(tiene(cl->tx, "ERR,ARG"));
  enviar("START:abc"); CHECK(tiene(cl->tx, "ERR,ARG"));
  enviar("FOO");       CHECK(tiene(cl->tx, "ERR,CMD"));
  CHECK(!rele_on());

  // ---- Duración personalizada y STOP
  cl->tx.clear();
  enviar("START:45");
  CHECK(rele_on() && ctl.totalS == 2700);
  esperar(7000);
  enviar("STOP");
  CHECK(!rele_on());
  CHECK(tiene(cl->tx, "OK,STOP"));
  CHECK(tiene(cl->tx, "E,STOP,7"));
  CHECK(cl->tx.find("E,STOP") < cl->tx.rfind("S,0,"));
  enviar("STOP");                                  // STOP en reposo: no genera otro E
  CHECK(cl->tx.find("E,STOP") == cl->tx.rfind("E,STOP"));

  // ---- Horas, mantenimiento y base de temperatura
  cl->tx.clear();
  enviar("HORAS:3600");  CHECK(tiene(cl->tx, "OK,HORAS"));
  enviar("NEXT:3000");   CHECK(tiene(cl->tx, "OK,NEXT"));
  esperar(3000);
  CHECK(tiene(ultima(cl->tx, "D,"), ",3600,1"));   // alerta de mantenimiento activa
  CHECK(Preferences::nvs()["next"] == 3000);
  CHECK(Preferences::nvs()["focos"] == 3600);
  enviar("ALERT:0"); enviar("NEXT:99999999");
  esperar(3000);
  CHECK(tiene(ultima(cl->tx, "D,"), ",3600,0"));
  mock_mv = 300;                                    // sube la temperatura real 2 °C
  cl->rx += "BASE:23.0\n"; esperar(10000);             // misma base: NO recalibra
  float t1 = (float)atof(ultima(cl->tx, "D,").c_str() + 2);
  CHECK(t1 > 24.5f && t1 < 25.5f);
  enviar("BASE:OFF"); esperar(8000);
  float t2 = (float)atof(ultima(cl->tx, "D,").c_str() + 2);
  CHECK(t2 > 29.5f && t2 < 30.5f);
  enviar("BASE:23"); esperar(8000);
  float t3 = (float)atof(ultima(cl->tx, "D,").c_str() + 2);
  CHECK(t3 > 22.5f && t3 < 23.5f);

  // ---- Sin actividad de la PC: se cierra la conexión (y la puerta sigue mandando)
  cl->rx += "PING\n"; paso(3000);
  CHECK(cl->conectado);
  paso(11000);
  CHECK(!cl->conectado);

  // ---- La PC reconecta y recibe el estado actual
  auto cl2 = std::make_shared<ClienteImpl>();
  mock_pending_client = cl2;
  paso(50);
  CHECK(tiene(cl2->tx, "READY,ESP32-DESINF,3") && tiene(cl2->tx, "S,0,0,"));
  cl = cl2;

  // ---- Ciclo en curso sin PC: la puerta sigue protegiendo
  enviar("START:5");
  CHECK(rele_on());
  paso(11000);                                      // se corta la conexión en pleno ciclo
  CHECK(!cl->conectado && rele_on() && ctl.estado == E_CICLO);
  puerta(true); una_vuelta();
  CHECK(!rele_on());
  puerta(false); paso(500);
  CHECK(ctl.estado == E_ESPERA && !rele_on());
  Serial.in += "STOP\n"; paso(10);                  // también se puede apagar por el Monitor Serie
  CHECK(ctl.estado == E_REPOSO);

  // ---- Aviso de puerta (E,DOOR) solo con un ciclo activo
  {
    auto c4 = std::make_shared<ClienteImpl>();
    mock_pending_client = c4; paso(50); cl = c4;
    mock_mv = 280; enviar("BASE:23"); esperar(4000);
    uint32_t av0 = avisosPuerta;
    puerta(true); paso(50); puerta(false); esperar(2000);        // sin ciclo: sin aviso
    CHECK(!tiene(cl->tx, "E,DOOR") && avisosPuerta == av0);
    enviar("START:10");
    CHECK(rele_on());
    cl->tx.clear();
    puerta(true); una_vuelta();
    CHECK(!rele_on());
    paso(20);
    CHECK(tiene(cl->tx, "E,DOOR,") && avisosPuerta == av0 + 1);
    puerta(false); esperar(2000);
    CHECK(empieza(ultima(cl->tx, "S,"), "S,3,0,"));

    // ---- Sobrecalentamiento: apaga focos, pausa, suena hasta silenciar y no reanuda solo
    enviar("CONTINUE");
    CHECK(rele_on());
    cl->tx.clear();
    mock_mv = 600;                                   // 60 °C reales -> ~53 °C mostrados (base calibrada)
    esperar(12000);
    CHECK(alarma == AL_CALOR && !rele_on() && ctl.estado == E_ALARMA);
    CHECK(empieza(ultima(cl->tx, "S,"), "S,4,0,") && tiene(ultima(cl->tx, "S,"), ",1,0"));
    CHECK(std::string(mock_lcd[0], 13) == "!! SOBRECALOR");
    uint32_t rest = ctl.restanteS;
    enviar("CONTINUE"); CHECK(tiene(cl->tx, "ERR,STATE"));
    enviar("MUTE");     CHECK(tiene(cl->tx, "OK,MUTE"));
    paso(1100);
    CHECK(silenciada && tiene(ultima(cl->tx, "S,"), ",1,1"));
    mock_mv = 300; esperar(15000);                   // se enfría por debajo de 45 °C
    CHECK(alarma == AL_NINGUNA && !silenciada && ctl.estado == E_ESPERA && !rele_on());
    CHECK(ctl.restanteS == rest);
    CHECK(tiene(ultima(cl->tx, "S,"), ",0,0"));

    // ---- Falla del sensor (LM35 desconectado): también apaga focos
    enviar("CONTINUE");
    CHECK(rele_on());
    mock_mv = 0; esperar(5000);
    CHECK(alarma == AL_SENSOR && !rele_on() && ctl.estado == E_ALARMA);
    CHECK(std::string(mock_lcd[0], 15) == "!! FALLA SENSOR");
    mock_mv = 300; esperar(5000);
    CHECK(alarma == AL_NINGUNA && ctl.estado == E_ESPERA && !rele_on());
    enviar("STOP");
    CHECK(ctl.estado == E_REPOSO);
    mock_mv = 0; esperar(5000);                      // alarma en reposo: no deja iniciar
    enviar("START:5"); CHECK(tiene(cl->tx, "ERR,ALARM") && !rele_on());
    mock_mv = 300; esperar(5000);
    CHECK(alarma == AL_NINGUNA);
  }

  // ---- Ventilador por temperatura (PWM en GPIO 27), solo si el equipo lo tiene
#if USAR_VENTILADOR
  {
    CHECK(mock_ledc_pin == VENT_PIN && mock_ledc_freq == VENT_FREQ_HZ);
    mock_mv = 300; esperar(15000);                   // ~23 °C mostrados -> apagado
    CHECK(ventPct == 0 && mock_ledc_duty == 0);
    mock_mv = 400; esperar(20000);                   // +10 °C -> ~33 °C: gira (40–100 %)
    CHECK(ventPct >= VENT_MIN_PCT && ventPct < 100);
    uint8_t medio = ventPct;
    CHECK(mock_ledc_duty == (uint32_t)ventPct * 255 / 100);   // pasado el arranque a fondo
    CHECK(tiene(ultima(cl->tx, "D,"), ("," + std::to_string(ventPct)).c_str()));
    mock_mv = 480; esperar(20000);                   // ~41 °C: más rápido
    CHECK(ventPct > medio && ventPct < 100);
    mock_mv = 550; esperar(20000);                   // ~48 °C: 100 %
    CHECK(ventPct == 100 && mock_ledc_duty == 255);
    mock_mv = 0; esperar(5000);                      // falla del sensor: 100 % (falla segura)
    CHECK(alarma == AL_SENSOR && ventPct == 100);
    mock_mv = 300; esperar(25000);                   // vuelve a ~23 °C: se apaga (histéresis 28 °C)
    CHECK(alarma == AL_NINGUNA && ventPct == 0 && mock_ledc_duty == 0);
    // arranque: al pasar de 0 a girando, 100 % un momento
    mock_mv = 400;
    for (int i = 0; i < 40 && ventPct == 0; i++) paso(500);
    CHECK(ventPct > 0 && mock_ledc_duty == 255);
    paso(VENT_ARRANQUE_MS + 50);
    CHECK(mock_ledc_duty == (uint32_t)ventPct * 255 / 100);
    std::string j = mock_peticion(web, HTTP_GET, "/api/estado");
    CHECK(tiene(j, ("\"v\":" + std::to_string(ventPct)).c_str()));
    mock_mv = 300; esperar(25000);
    CHECK(ventPct == 0);
  }
#else
  {                                                  // sin ventilador: GPIO 27 sin PWM y siempre 0 %
    mock_mv = 550; esperar(20000);
    CHECK(ventPct == 0 && mock_ledc_pin != VENT_PIN);
    CHECK(tiene(ultima(cl->tx, "D,"), ",0"));
    mock_mv = 300; esperar(25000);
  }
#endif

  // ---- Página web (celular): estado JSON, órdenes y aviso de puerta
  {
    mock_al_esperar = [] { una_vuelta(); };          // el loop corre mientras la web espera respuesta
    CHECK(mock_tareas >= 1);                         // la web corre en su propia tarea
    std::string pag = mock_peticion(web, HTTP_GET, "/");
    CHECK(tiene(pag, "<!DOCTYPE html>") && tiene(pag, "/api/estado") && tiene(pag, "viewport"));
    CHECK(tiene(mock_peticion(web, HTTP_GET, "/generate_204"), "<!DOCTYPE html>"));
    paso(20);
    std::string j = mock_peticion(web, HTTP_GET, "/api/estado");
    CHECK(tiene(j, "\"e\":0") && tiene(j, "\"p\":0") && tiene(j, "\"a\":0"));
    std::string r = mock_peticion(web, HTTP_POST, "/api/cmd", "START:12");
    CHECK(tiene(r, "\"ok\":true") && rele_on() && ctl.totalS == 720);
    paso(20);
    j = mock_peticion(web, HTTP_GET, "/api/estado");
    CHECK(tiene(j, "\"e\":1") && tiene(j, "\"d\":720") && tiene(j, "\"m\":12"));
    r = mock_peticion(web, HTTP_POST, "/api/cmd", "START:12");
    CHECK(tiene(r, "\"ok\":false") && tiene(r, "ERR,BUSY"));
    r = mock_peticion(web, HTTP_POST, "/api/cmd", "HORAS:0");      // órdenes avanzadas: no por la web
    CHECK(tiene(r, "ERR,CMD") && ctl.focosS != 0);
    uint32_t n0 = avisosPuerta;
    puerta(true); una_vuelta();
    CHECK(!rele_on());
    paso(20);
    j = mock_peticion(web, HTTP_GET, "/api/estado");
    CHECK(tiene(j, "\"e\":2") && tiene(j, ("\"n\":" + std::to_string(n0 + 1)).c_str()));
    puerta(false); paso(500);
    r = mock_peticion(web, HTTP_POST, "/api/cmd", "CONTINUE");
    CHECK(tiene(r, "\"ok\":true") && rele_on());
    r = mock_peticion(web, HTTP_POST, "/api/cmd", "STOP");
    CHECK(tiene(r, "\"ok\":true") && !rele_on() && ctl.estado == E_REPOSO);
    mock_al_esperar = nullptr;
  }

  // ---- Registro de ciclos en la memoria del ESP32 (PC por USB/WiFi y celular, con y sin hora)
  {
    mock_al_esperar = [] { una_vuelta(); };
    mock_mv = 300; puerta(false); paso(500);
    CHECK(idEquipo != 0 && arranqueActual >= 1);
    uint32_t base = regUltimo;
    // a) ciclo SIN hora conocida, iniciado desde la PC por WiFi y detenido
    relojBase = 0;
    cl->tx.clear();
    enviar("START:3");
    CHECK(rele_on() && regActivo >= 0 && registro[regActivo].origen == ORIGEN_WIFI);
    esperar(65000);
    enviar("STOP");
    CHECK(regUltimo == base + 1 && regActivo < 0);
    const RegCiclo &a = registro[(base) % REG_MAX];
    CHECK(a.resultado == RES_DETENIDO && a.minutos == 3 && a.segFocos >= 64 && a.segFocos <= 66 && a.inicio == 0 && a.fin == 0);
    // b) llega la hora (como la manda la PC): se completa la fecha del ciclo anterior
    enviar("TIME:1796650000");
    CHECK(tiene(cl->tx, "OK,TIME") && relojBase != 0);
    CHECK(a.inicio != 0 && a.fin > a.inicio && a.fin - a.inicio >= 64 && a.fin - a.inicio <= 67);
    // c) ciclo desde el CELULAR, con aperturas de puerta, hasta completarse
    std::string r = mock_peticion(web, HTTP_POST, "/api/cmd", "START:1");
    CHECK(tiene(r, "\"ok\":true"));
    CHECK(registro[regActivo].origen == ORIGEN_WEB && registro[regActivo].inicio != 0);
    puerta(true); paso(200); puerta(false); paso(500);
    mock_peticion(web, HTTP_POST, "/api/cmd", "CONTINUE");
    mock_mv = 330; esperar(70000);                       // termina el minuto
    CHECK(ctl.estado == E_REPOSO && regUltimo == base + 2);
    const RegCiclo &b = registro[(base + 1) % REG_MAX];
    CHECK(b.resultado == RES_COMPLETADO && b.aperturas == 1 && b.tmax10 > 230 && b.segFocos >= 59 && b.segFocos <= 61);
    // d) la PC pide el registro: llegan los 2 ciclos y la marca de fin
    cl->tx.clear();
    enviar(("LOG:" + std::to_string(base)).c_str());
    std::string la = "L," + std::to_string(base + 1) + ",";
    std::string lb = "L," + std::to_string(base + 2) + ",";
    CHECK(tiene(cl->tx, la.c_str()) && tiene(cl->tx, lb.c_str()));
    CHECK(tiene(cl->tx, ("L,END," + std::to_string(base + 2) + "," + std::to_string(idEquipo)).c_str()));
    cl->tx.clear();
    enviar(("LOG:" + std::to_string(base + 2)).c_str());     // nada nuevo
    CHECK(!tiene(cl->tx, la.c_str()) && tiene(cl->tx, "L,END,"));
    // e) el celular da la hora al pedir el estado
    relojBase = 0;
    mock_peticion(web, HTTP_GET, "/api/estado", nullptr, "1796660000");
    paso(20);
    CHECK(ahoraEpoch() >= 1796660000UL && ahoraEpoch() < 1796660010UL);
    // f) ciclo en curso al cortarse la energía: al arrancar queda "interrumpido"
    mock_mv = 300; esperar(3000);
    enviar("START:5");
    CHECK(rele_on());
    uint32_t nCorte = regUltimo;
    uint16_t arr = arranqueActual;
    mock_al_esperar = nullptr;
    ctl = ControlCiclo();
    regActivo = -1; relojBase = 0;
    setup();                                          // vuelve la energía
    CHECK(!rele_on() && arranqueActual == arr + 1 && regUltimo == nCorte);
    CHECK(registro[(nCorte - 1) % REG_MAX].resultado == RES_INTERRUMPIDO);
    // g) el anillo conserva los últimos REG_MAX ciclos
    mock_al_esperar = [] { una_vuelta(); };
    for (int i = 0; i < REG_MAX + 5; i++) { mock_peticion(web, HTTP_POST, "/api/cmd", "START:1"); paso(20); mock_peticion(web, HTTP_POST, "/api/cmd", "STOP"); paso(20); }
    cl->tx.clear();
    enviar("LOG:0");
    int lineas = 0; size_t pos = 0;
    while ((pos = cl->tx.find("\nL,", pos)) != std::string::npos) { lineas++; pos++; }
    if (empieza(cl->tx, "L,")) lineas++;
    CHECK(lineas == REG_MAX + 1);                     // REG_MAX ciclos + L,END
    mock_al_esperar = nullptr;
  }

  // ---- Reinicio del equipo: arranca con focos apagados y conserva las horas
  uint32_t guardadas = Preferences::nvs()["focos"];
  ctl = ControlCiclo();
  setup();
  CHECK(mock_pin_out[RELE_PIN] == NIVEL_OFF);
  CHECK(ctl.focosS == guardadas && ctl.estado == E_REPOSO);

  // ---- Invariante aleatoria sobre el sketch completo: relé ON => puerta leída cerrada y ciclo activo
  {
    srand(7);
    auto c3 = std::make_shared<ClienteImpl>();
    mock_pending_client = c3;
    bool pa = false; puerta(pa);
    long encendidos = 0;
    const char* cmds[] = {"START:1", "START:2", "CONTINUE", "STOP", "PING", "STATUS", "START:15"};
    for (long i = 0; i < 400000; i++) {
      if (rand() % 300 == 0) { pa = !pa; puerta(pa); }
      if (rand() % 2500 == 0) { c3->rx += cmds[rand() % 7]; c3->rx += "\n"; }
      if (rand() % 5000 == 0) c3->rx += "PING\n";
      if (rand() % 20000 == 0) mock_mv = (rand() % 3 == 0) ? 600 : 280;   // sobrecalentamiento a ratos
      una_vuelta(5 + rand() % 20);
      if (!c3->conectado) { c3 = std::make_shared<ClienteImpl>(); mock_pending_client = c3; }
      if (rele_on()) {
        encendidos++;
        if (mock_pin_in[PUERTA_PIN] != PUERTA_CERRADA_EN || ctl.estado != E_CICLO || alarma != AL_NINGUNA) { printf("INVARIANTE ROTO i=%ld\n", i); fallos++; break; }
      }
    }
    printf("fuzz sketch: relé encendido en %ld vueltas\n", encendidos);
    CHECK(encendidos > 0);
  }

  if (fallos == 0) printf("sketch: TODAS LAS PRUEBAS OK\n");
  else printf("sketch: %d FALLOS\n", fallos);
  return fallos ? 1 : 0;
}
