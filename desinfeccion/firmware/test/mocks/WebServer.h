#pragma once
#include "Arduino.h"
// WebServer FALSO: las pruebas llaman a mock_peticion() y leen la respuesta.
struct String {
  std::string s;
  String() {}
  String(const char* c) : s(c ? c : "") {}
  const char* c_str() const { return s.c_str(); }
};
enum HTTPMethod { HTTP_ANY, HTTP_GET, HTTP_POST };
struct WebServer {
  std::map<std::string, std::function<void()>> rutas;
  std::function<void()> noEncontrada;
  std::map<std::string, std::string> args;
  int codigo = 0;
  std::string tipo, cuerpo;
  explicit WebServer(int) {}
  void on(const char* r, HTTPMethod m, void (*h)()) { rutas[std::to_string((int)m) + r] = h; }
  void onNotFound(void (*h)()) { noEncontrada = h; }
  void begin() {}
  void handleClient() {}
  void sendHeader(const char*, const char*) {}
  void send(int c, const char* t, const char* b) { codigo = c; tipo = t; cuerpo = b; }
  bool hasArg(const char* k) { return args.count(k) > 0; }
  String arg(const char* k) { auto it = args.find(k); return it == args.end() ? String("") : String(it->second.c_str()); }
};
// Simula una petición HTTP. Devuelve el cuerpo de la respuesta.
inline std::string mock_peticion(WebServer& w, HTTPMethod m, const char* ruta, const char* c = nullptr,
                                 const char* t = nullptr) {
  w.args.clear();
  if (c) w.args["c"] = c;
  if (t) w.args["t"] = t;
  w.codigo = 0; w.cuerpo.clear();
  auto it = w.rutas.find(std::to_string((int)m) + ruta);
  if (it != w.rutas.end()) it->second(); else if (w.noEncontrada) w.noEncontrada();
  return w.cuerpo;
}
