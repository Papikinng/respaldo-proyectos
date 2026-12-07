// ESP32 SIMULADO en una PC: ejecuta el .ino REAL (con librerías falsas) y lo expone por un
// socket TCP verdadero, para probar la interfaz de VS Code contra el firmware de verdad.
// SOLO PARA PRUEBAS. No es parte del equipo ni de la interfaz.
//   g++ -std=c++17 -Imocks sim_esp32.cpp -o sim_esp32 && ./sim_esp32 <puerto> <velocidad>
//
// Órdenes por stdin:  "door open" | "door closed" | "mv <milivolts>" | "rele" | "quit"
#include <chrono>
#include <string>
#include <thread>
#include <fcntl.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>
#include "Arduino.h"

static double VELOCIDAD = 1.0;
#define SIN_ACTIVIDAD_MS ((uint32_t)(10000.0 * VELOCIDAD))
#ifndef USAR_LCD
#define USAR_LCD 1   // las pruebas revisan también los textos de la pantalla opcional
#endif
#include "../esp32_desinfeccion/esp32_desinfeccion.ino"

static void no_bloquear(int fd) { fcntl(fd, F_SETFL, fcntl(fd, F_GETFL, 0) | O_NONBLOCK); }

int main(int argc, char** argv) {
  int puerto = argc > 1 ? atoi(argv[1]) : 5000;
  VELOCIDAD = argc > 2 ? atof(argv[2]) : 1.0;

  int lfd = socket(AF_INET, SOCK_STREAM, 0);
  int uno = 1;
  setsockopt(lfd, SOL_SOCKET, SO_REUSEADDR, &uno, sizeof(uno));
  sockaddr_in a{};
  a.sin_family = AF_INET;
  a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  a.sin_port = htons(puerto);
  if (bind(lfd, (sockaddr*)&a, sizeof(a)) != 0 || listen(lfd, 2) != 0) { perror("bind/listen"); return 1; }
  no_bloquear(lfd);
  no_bloquear(0);

  mock_pin_in[PUERTA_PIN] = PUERTA_CERRADA_EN;     // puerta cerrada
  mock_mv = 280;
  setup();

  auto t0 = std::chrono::steady_clock::now();
  uint32_t base = mock_millis;
  int cfd = -1;
  std::shared_ptr<ClienteImpl> impl;
  std::string stdin_buf;
  printf("LISTO %d\n", puerto);
  fflush(stdout);

  while (true) {
    double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
    uint32_t objetivo = base + (uint32_t)(ms * VELOCIDAD);
    if (objetivo > mock_millis) mock_millis = objetivo;

    // nueva conexión TCP
    int nfd = accept(lfd, nullptr, nullptr);
    if (nfd >= 0) {
      if (cfd >= 0) close(cfd);
      no_bloquear(nfd);
      int nd = 1;
      setsockopt(nfd, IPPROTO_TCP, 1 /*TCP_NODELAY*/, &nd, sizeof(nd));
      cfd = nfd;
      impl = std::make_shared<ClienteImpl>();
      mock_pending_client = impl;
    }
    // entrada/salida del cliente
    if (cfd >= 0 && impl) {
      char buf[1024];
      ssize_t n = read(cfd, buf, sizeof(buf));
      if (n > 0) impl->rx.append(buf, n);
      else if (n == 0) impl->conectado = false;
      if (!impl->tx.empty()) {
        ssize_t w = send(cfd, impl->tx.data(), impl->tx.size(), MSG_NOSIGNAL);
        if (w > 0) impl->tx.erase(0, w);
        else if (w < 0 && errno != EAGAIN) impl->conectado = false;
      }
      if (!impl->conectado) { close(cfd); cfd = -1; impl.reset(); }
    }
    // órdenes de prueba por stdin
    char sb[256];
    ssize_t k = read(0, sb, sizeof(sb));
    if (k > 0) stdin_buf.append(sb, k);
    size_t nl;
    while ((nl = stdin_buf.find('\n')) != std::string::npos) {
      std::string l = stdin_buf.substr(0, nl);
      stdin_buf.erase(0, nl + 1);
      if (l == "door open") mock_pin_in[PUERTA_PIN] = (PUERTA_CERRADA_EN == LOW) ? HIGH : LOW;
      else if (l == "door closed") mock_pin_in[PUERTA_PIN] = PUERTA_CERRADA_EN;
      else if (l.rfind("mv ", 0) == 0) mock_mv = (uint32_t)atoi(l.c_str() + 3);
      else if (l == "rele") { printf("RELE %d\n", mock_pin_out[RELE_PIN] == NIVEL_ON ? 1 : 0); fflush(stdout); }
      else if (l == "lcd") { printf("LCD [%.16s] [%.16s]\n", mock_lcd[0], mock_lcd[1]); fflush(stdout); }
      else if (l.rfind("web ", 0) == 0) {          // orden desde el "celular" (página web)
        mock_al_esperar = [] { loop(); };
        std::string r = mock_peticion(web, HTTP_POST, "/api/cmd", l.c_str() + 4);
        mock_al_esperar = nullptr;
        printf("WEB %s\n", r.c_str()); fflush(stdout);
      }
      else if (l == "quit") return 0;
    }

    loop();
    std::this_thread::sleep_for(std::chrono::microseconds(500));
  }
}
