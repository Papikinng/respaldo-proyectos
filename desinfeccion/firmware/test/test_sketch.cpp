// Prueba el .ino COMPLETO (WiFi, relé, puerta, protocolo, memoria) con librerías falsas.
// g++ -std=c++17 -Wall -Wextra -Imocks test_sketch.cpp -o t && ./t
#include "Arduino.h"
#include "../esp32_desinfeccion/esp32_desinfeccion.ino"

static int fallos = 0;
#define CHECK(c) do { if (!(c)) { printf("FALLA línea %d: %s\n", __LINE__, #c); fallos++; } } while (0)

static std::shared_ptr<ClienteImpl> cl;

static void una_vuelta(uint32_t ms = 5) { mock_millis += ms; loop(); }
static void paso(uint32_t ms) { uint32_t fin = mock_millis + ms; while (mock_millis < fin) una_vuelta(); }
static bool rele_on() { return mock_pin_out[RELE_PIN] == NIVEL_ON; }
static void puerta(bool abierta) { mock_pin_in[PUERTA_PIN] = abierta ? HIGH : PUERTA_CERRADA_EN; }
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
      una_vuelta(5 + rand() % 20);
      if (!c3->conectado) { c3 = std::make_shared<ClienteImpl>(); mock_pending_client = c3; }
      if (rele_on()) {
        encendidos++;
        if (mock_pin_in[PUERTA_PIN] != PUERTA_CERRADA_EN || ctl.estado != E_CICLO) { printf("INVARIANTE ROTO i=%ld\n", i); fallos++; break; }
      }
    }
    printf("fuzz sketch: relé encendido en %ld vueltas\n", encendidos);
    CHECK(encendidos > 0);
  }

  if (fallos == 0) printf("sketch: TODAS LAS PRUEBAS OK\n");
  else printf("sketch: %d FALLOS\n", fallos);
  return fallos ? 1 : 0;
}
