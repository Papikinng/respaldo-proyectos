/*
  Lógica del ciclo de desinfección (SIN hardware).
  Está separada del .ino para poder probarla en una PC.

  Estados:
    E_REPOSO  focos apagados, listo para iniciar un ciclo
    E_CICLO   focos ENCENDIDOS, cuenta regresiva
    E_PUERTA  se abrió la puerta durante el ciclo: focos APAGADOS, tiempo en pausa
    E_ESPERA  puerta cerrada otra vez: focos apagados, espera "continuar" o "apagar"
    E_ALARMA  sobrecalentamiento o fallo del sensor durante el ciclo: focos APAGADOS, tiempo en pausa

  Reglas de seguridad:
    - Los focos solo se encienden en E_CICLO y con la puerta cerrada.
    - Al abrirse la puerta los focos se apagan de inmediato (sin esperar a la PC).
    - Un ciclo pausado NUNCA se reanuda solo: hay que pulsar "continuar".
    - La puerta se considera abierta hasta que el sensor lleve estable 300 ms cerrado.
    - Con una alarma activa (sobrecalentamiento o fallo del sensor) los focos no se encienden;
      al terminar la alarma el ciclo queda en espera de "continuar", igual que con la puerta.
*/
#pragma once
#include <stdint.h>

enum Estado : uint8_t { E_REPOSO = 0, E_CICLO, E_PUERTA, E_ESPERA, E_ALARMA };

enum TipoEvento : uint8_t {
  EV_INICIO,          // a = segundos totales, b = número de ciclo
  EV_PUERTA_ABIERTA,  // a = segundos restantes, b = 1 si había un ciclo activo
  EV_PUERTA_CERRADA,
  EV_REANUDA,         // a = segundos restantes
  EV_FIN_COMPLETO,    // a = segundos totales, b = segundos reales con focos
  EV_FIN_DETENIDO     // a = segundos totales, b = segundos reales con focos
};

struct Evento {
  TipoEvento tipo;
  uint32_t a;
  uint32_t b;
};

class ControlCiclo {
 public:
  static const uint32_t MIN_MINUTOS = 1;
  static const uint32_t MAX_MINUTOS = 120;
  static const uint32_t ANTIREBOTE_CIERRE_MS = 300;

  Estado   estado = E_REPOSO;
  bool     puertaAbierta = true;   // hasta leer el sensor se asume ABIERTA
  bool     bloqueo = false;        // alarma activa: sobrecalentamiento o fallo del sensor
  uint32_t totalS = 0;             // duración del ciclo actual
  uint32_t restanteS = 0;          // segundos que faltan
  uint32_t realS = 0;              // segundos con focos encendidos en este ciclo
  uint32_t focosS = 0;             // horas de focos acumuladas (segundos, se guarda en memoria)
  uint32_t ciclos = 0;             // ciclos iniciados desde siempre

  // Única salida hacia el relé de los focos.
  bool focosEncendidos() const { return estado == E_CICLO && !puertaAbierta && !bloqueo; }

  // Ciclo en curso o en pausa (no en reposo).
  bool cicloActivo() const { return estado != E_REPOSO; }

  // Devuelve nullptr si todo bien, o el motivo del rechazo.
  const char* iniciar(uint32_t minutos, uint32_t ahoraMs) {
    if (minutos < MIN_MINUTOS || minutos > MAX_MINUTOS) return "ARG";
    if (estado != E_REPOSO) return "BUSY";
    if (puertaAbierta) return "DOOR";
    if (bloqueo) return "ALARM";
    totalS = minutos * 60UL;
    restanteS = totalS;
    realS = 0;
    ciclos++;
    estado = E_CICLO;
    tickMs_ = ahoraMs;
    poner(EV_INICIO, totalS, ciclos);
    return nullptr;
  }

  // Solo válido en E_ESPERA (puerta cerrada tras una interrupción).
  const char* continuar(uint32_t ahoraMs) {
    if (estado != E_ESPERA) return "STATE";
    if (puertaAbierta) return "DOOR";
    if (bloqueo) return "ALARM";
    estado = E_CICLO;
    tickMs_ = ahoraMs;
    poner(EV_REANUDA, restanteS, 0);
    return nullptr;
  }

  // Apagar / cancelar: siempre permitido. Devuelve true si había un ciclo activo.
  bool detener() {
    if (estado == E_REPOSO) return false;
    finalizar(EV_FIN_DETENIDO);
    return true;
  }

  // Llamar en CADA vuelta del loop con la lectura cruda del sensor.
  // Abrir se acepta al instante; cerrar exige 300 ms estable.
  void leerPuerta(bool crudoAbierta, uint32_t ahoraMs) {
    if (crudoAbierta) {
      viendoCerrada_ = false;
      if (!puertaAbierta) {
        puertaAbierta = true;
        alAbrir();
      }
    } else {
      if (!viendoCerrada_) {
        viendoCerrada_ = true;
        cerradaDesdeMs_ = ahoraMs;
      }
      if (puertaAbierta && (uint32_t)(ahoraMs - cerradaDesdeMs_) >= ANTIREBOTE_CIERRE_MS) {
        puertaAbierta = false;
        alCerrar();
      }
    }
  }

  // Llamar en cada vuelta del loop: lleva la cuenta regresiva.
  void actualizar(uint32_t ahoraMs) {
    if (estado != E_CICLO) return;
    while ((uint32_t)(ahoraMs - tickMs_) >= 1000UL) {
      tickMs_ += 1000UL;
      if (restanteS > 0) {
        restanteS--;
        realS++;
        focosS++;
      }
      if (restanteS == 0) {
        finalizar(EV_FIN_COMPLETO);
        break;
      }
    }
  }

  // Llamar en cada vuelta del loop: true mientras haya sobrecalentamiento o fallo del sensor.
  void ponerBloqueo(bool b) {
    if (b == bloqueo) return;
    bloqueo = b;
    if (b) {
      if (estado == E_CICLO || estado == E_ESPERA) estado = E_ALARMA;
    } else if (estado == E_ALARMA) {
      estado = puertaAbierta ? E_PUERTA : E_ESPERA;   // NO reanuda: espera la orden
    }
  }

  bool sacarEvento(Evento &e) {
    if (cabeza_ == cola_) return false;
    e = cola__[cola_];
    cola_ = (cola_ + 1) % TAM_;
    return true;
  }

  static const char* nombre(Estado e) {
    switch (e) {
      case E_REPOSO: return "IDLE";
      case E_CICLO:  return "RUN";
      case E_PUERTA: return "DOOR";
      case E_ALARMA: return "ALARM";
      default:       return "HOLD";
    }
  }

 private:
  static const uint8_t TAM_ = 8;
  Evento   cola__[TAM_];
  uint8_t  cabeza_ = 0, cola_ = 0;
  uint32_t tickMs_ = 0;
  uint32_t cerradaDesdeMs_ = 0;
  bool     viendoCerrada_ = false;

  void poner(TipoEvento t, uint32_t a, uint32_t b) {
    uint8_t sig = (cabeza_ + 1) % TAM_;
    if (sig == cola_) cola_ = (cola_ + 1) % TAM_;  // cola llena: descarta el más viejo
    cola__[cabeza_] = Evento{t, a, b};
    cabeza_ = sig;
  }

  void alAbrir() {
    bool activo = cicloActivo();
    if (estado == E_CICLO || estado == E_ESPERA || estado == E_ALARMA) estado = E_PUERTA;
    poner(EV_PUERTA_ABIERTA, restanteS, activo ? 1 : 0);
  }

  void alCerrar() {
    if (estado == E_PUERTA) estado = bloqueo ? E_ALARMA : E_ESPERA;   // NO reanuda: espera la orden
    poner(EV_PUERTA_CERRADA, 0, 0);
  }

  void finalizar(TipoEvento t) {
    poner(t, totalS, realS);
    estado = E_REPOSO;
    restanteS = 0;
    totalS = 0;
  }
};
