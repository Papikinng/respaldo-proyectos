// Pruebas de la lógica de seguridad (control_ciclo.h) en una PC.
// Compilar y ejecutar:  g++ -std=c++17 -Wall -Wextra -I../esp32_desinfeccion test_control_ciclo.cpp -o t && ./t
#include <stdio.h>
#include <stdlib.h>
#include <string>
#include "control_ciclo.h"

static int fallos = 0;
#define CHECK(c) do { if (!(c)) { printf("FALLA línea %d: %s\n", __LINE__, #c); fallos++; } } while (0)

// Avanza el reloj de a 5 ms, leyendo la puerta cruda y actualizando
static uint32_t t = 0;
static bool puerta_cruda_abierta = false;
static void paso(ControlCiclo &c, uint32_t ms) {
  uint32_t fin = t + ms;
  while (t < fin) {
    t += 5;
    c.leerPuerta(puerta_cruda_abierta, t);
    c.actualizar(t);
  }
}
static void vaciar(ControlCiclo &c) { Evento e; while (c.sacarEvento(e)) {} }
static int contar(ControlCiclo &c, TipoEvento tipo) {
  int n = 0; Evento e;
  while (c.sacarEvento(e)) if (e.tipo == tipo) n++;
  return n;
}

int main() {
  // ---- Arranque: puerta se asume abierta hasta leer el sensor
  {
    ControlCiclo c;
    CHECK(c.puertaAbierta);
    CHECK(!c.focosEncendidos());
    CHECK(std::string(c.iniciar(10, 0)) == "DOOR");
    puerta_cruda_abierta = false; t = 0;
    paso(c, 200);
    CHECK(c.puertaAbierta);             // aún no pasan 300 ms estables
    paso(c, 200);
    CHECK(!c.puertaAbierta);
  }

  // ---- Ciclo completo sin interrupciones
  {
    ControlCiclo c; t = 0; puerta_cruda_abierta = false; paso(c, 400);
    vaciar(c);
    CHECK(c.iniciar(10, t) == nullptr);
    CHECK(c.estado == E_CICLO && c.focosEncendidos());
    CHECK(c.totalS == 600 && c.restanteS == 600);
    paso(c, 100000);
    CHECK(c.restanteS == 500);
    CHECK(c.focosS == 100);
    paso(c, 500000 + 2000);
    CHECK(c.estado == E_REPOSO && !c.focosEncendidos());
    CHECK(c.focosS == 600);
    Evento e; bool vio = false;
    while (c.sacarEvento(e)) if (e.tipo == EV_FIN_COMPLETO) { vio = true; CHECK(e.b == 600 && e.a == 600); }
    CHECK(vio);
  }

  // ---- Abrir la puerta apaga al instante; cerrar NO reanuda; continuar reanuda con lo que faltaba
  {
    ControlCiclo c; t = 0; puerta_cruda_abierta = false; paso(c, 400);
    vaciar(c);
    c.iniciar(10, t);
    paso(c, 60000);                      // 60 s con focos
    puerta_cruda_abierta = true;
    t += 5; c.leerPuerta(true, t); c.actualizar(t);   // UNA sola vuelta de loop
    CHECK(c.estado == E_PUERTA);
    CHECK(!c.focosEncendidos());         // apagado en la misma vuelta
    uint32_t rest = c.restanteS, real = c.realS, focos = c.focosS;
    paso(c, 30000);                      // puerta abierta 30 s: el tiempo NO corre
    CHECK(c.restanteS == rest && c.realS == real && c.focosS == focos);
    CHECK(std::string(c.continuar(t)) == "STATE");     // no se puede continuar con puerta abierta
    puerta_cruda_abierta = false;
    paso(c, 100);
    CHECK(c.estado == E_PUERTA && c.puertaAbierta);    // antirrebote de cierre
    paso(c, 300);
    CHECK(c.estado == E_ESPERA && !c.puertaAbierta);
    CHECK(!c.focosEncendidos());
    paso(c, 120000);                     // 2 min esperando: NO se reanuda solo
    CHECK(c.estado == E_ESPERA && !c.focosEncendidos() && c.restanteS == rest);
    CHECK(std::string(c.iniciar(5, t)) == "BUSY");
    CHECK(c.continuar(t) == nullptr);
    CHECK(c.estado == E_CICLO && c.focosEncendidos());
    paso(c, 10000);
    CHECK(c.restanteS == rest - 10);
    CHECK(contar(c, EV_PUERTA_ABIERTA) == 1);
  }

  // ---- Rebote del sensor: aperturas breves en cierre no dejan los focos prendidos con la puerta mal cerrada
  {
    ControlCiclo c; t = 0; puerta_cruda_abierta = false; paso(c, 400);
    c.iniciar(10, t);
    puerta_cruda_abierta = true;  paso(c, 5);
    for (int i = 0; i < 20; i++) {       // la puerta "rebota" entre abierta y cerrada
      puerta_cruda_abierta = false; paso(c, 100);
      puerta_cruda_abierta = true;  paso(c, 20);
      CHECK(!c.focosEncendidos());
    }
    puerta_cruda_abierta = false; paso(c, 400);
    CHECK(c.estado == E_ESPERA && !c.focosEncendidos());   // sigue pidiendo confirmación
  }

  // ---- Abrir la puerta durante la espera vuelve a E_PUERTA
  {
    ControlCiclo c; t = 0; puerta_cruda_abierta = false; paso(c, 400);
    c.iniciar(10, t); paso(c, 5000);
    puerta_cruda_abierta = true; paso(c, 50);
    puerta_cruda_abierta = false; paso(c, 400);
    CHECK(c.estado == E_ESPERA);
    puerta_cruda_abierta = true; paso(c, 50);
    CHECK(c.estado == E_PUERTA);
    CHECK(std::string(c.continuar(t)) == "STATE");
    puerta_cruda_abierta = false; paso(c, 400);
  }

  // ---- Detener desde cualquier estado
  {
    ControlCiclo c; t = 0; puerta_cruda_abierta = false; paso(c, 400);
    CHECK(!c.detener());                 // en reposo no hace nada
    c.iniciar(15, t); paso(c, 20000);
    vaciar(c);
    CHECK(c.detener());
    CHECK(c.estado == E_REPOSO && !c.focosEncendidos());
    Evento e; bool vio = false;
    while (c.sacarEvento(e)) if (e.tipo == EV_FIN_DETENIDO) { vio = true; CHECK(e.b == 20 && e.a == 900); }
    CHECK(vio);
    // detener con la puerta abierta
    c.iniciar(10, t); puerta_cruda_abierta = true; paso(c, 50);
    CHECK(c.estado == E_PUERTA);
    CHECK(c.detener() && c.estado == E_REPOSO);
    puerta_cruda_abierta = false; paso(c, 400);
  }

  // ---- Validación de minutos
  {
    ControlCiclo c; t = 0; puerta_cruda_abierta = false; paso(c, 400);
    CHECK(std::string(c.iniciar(0, t)) == "ARG");
    CHECK(std::string(c.iniciar(121, t)) == "ARG");
    CHECK(std::string(c.iniciar(-5, t)) == "ARG");
    CHECK(c.iniciar(1, t) == nullptr);
    c.detener();
    CHECK(c.iniciar(120, t) == nullptr);
  }

  // ---- Alarma (sobrecalentamiento / falla del sensor): apaga focos, pausa y NO reanuda sola
  {
    ControlCiclo c; t = 0; puerta_cruda_abierta = false;
    paso(c, 400);
    c.ponerBloqueo(true);
    CHECK(std::string(c.iniciar(10, t)) == "ALARM");
    c.ponerBloqueo(false);
    CHECK(c.iniciar(10, t) == nullptr && c.focosEncendidos());
    paso(c, 3000);
    uint32_t rest = c.restanteS;
    c.ponerBloqueo(true);
    CHECK(c.estado == E_ALARMA && !c.focosEncendidos());
    paso(c, 20000);
    CHECK(c.restanteS == rest);                      // el tiempo no corre
    CHECK(std::string(c.continuar(t)) == "STATE");
    c.ponerBloqueo(false);
    CHECK(c.estado == E_ESPERA && !c.focosEncendidos());   // no reanuda sola
    c.ponerBloqueo(true);
    CHECK(c.estado == E_ALARMA);
    // puerta abierta durante la alarma -> pausa por puerta; al cerrar sigue la alarma
    vaciar(c);
    puerta_cruda_abierta = true; paso(c, 10);
    CHECK(c.estado == E_PUERTA);
    Evento e; bool hay = false;
    while (c.sacarEvento(e)) if (e.tipo == EV_PUERTA_ABIERTA) { hay = true; CHECK(e.b == 1); }
    CHECK(hay);
    puerta_cruda_abierta = false; paso(c, 400);
    CHECK(c.estado == E_ALARMA && !c.focosEncendidos());
    c.ponerBloqueo(false);
    CHECK(c.estado == E_ESPERA);
    CHECK(c.continuar(t) == nullptr && c.focosEncendidos());
    c.detener();
    // puerta abierta SIN ciclo: el evento no marca ciclo activo (sin aviso sonoro)
    vaciar(c);
    puerta_cruda_abierta = true; paso(c, 10);
    hay = false;
    while (c.sacarEvento(e)) if (e.tipo == EV_PUERTA_ABIERTA) { hay = true; CHECK(e.b == 0); }
    CHECK(hay);
    puerta_cruda_abierta = false; paso(c, 400);
  }

  // ---- Prueba aleatoria: INVARIANTE DE SEGURIDAD
  //      Si el relé estaría encendido, la puerta cruda debe leerse CERRADA, sin alarma y el estado ser E_CICLO.
  {
    srand(12345);
    ControlCiclo c; t = 0; puerta_cruda_abierta = true;
    long encendidos = 0, vueltas = 0;
    for (long i = 0; i < 3000000; i++) {
      uint32_t d = 1 + rand() % 40;
      t += d;
      if (rand() % 400 == 0) puerta_cruda_abierta = !puerta_cruda_abierta;
      if (rand() % 3000 == 0) { puerta_cruda_abierta = !puerta_cruda_abierta; }   // rebote
      c.leerPuerta(puerta_cruda_abierta, t);
      c.actualizar(t);
      switch (rand() % 3000) {
        case 0: c.iniciar(1 + rand() % 3, t); break;
        case 1: c.continuar(t); break;
        case 2: if (rand() % 4 == 0) c.detener(); break;
        case 3: c.ponerBloqueo(rand() % 3 == 0); break;
        default: break;
      }
      if (c.focosEncendidos()) {
        encendidos++;
        if (puerta_cruda_abierta || c.estado != E_CICLO || c.puertaAbierta || c.bloqueo) { printf("INVARIANTE ROTO i=%ld\n", i); fallos++; break; }
      }
      // un ciclo en pausa nunca avanza el reloj
      Evento e; while (c.sacarEvento(e)) {}
      vueltas++;
    }
    printf("fuzz: %ld vueltas, focos encendidos en %ld\n", vueltas, encendidos);
    CHECK(encendidos > 0);
  }

  if (fallos == 0) printf("control_ciclo: TODAS LAS PRUEBAS OK\n");
  else printf("control_ciclo: %d FALLOS\n", fallos);
  return fallos ? 1 : 0;
}
