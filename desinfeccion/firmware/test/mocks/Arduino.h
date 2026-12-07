// Librerías FALSAS de Arduino/ESP32 para compilar y probar el .ino en una PC.
// Solo sirven para las pruebas: NO se usan al cargar el firmware en el ESP32.
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdarg.h>
#include <strings.h>
#include <math.h>
#include <map>
#include <memory>
#include <string>

#define HIGH 1
#define LOW 0
#define OUTPUT 1
#define INPUT 0
#define INPUT_PULLUP 2
#define INPUT_PULLDOWN 3
#define ADC_11db 3
#define WIFI_AP 2

inline uint32_t mock_millis = 0;
inline int mock_pin_out[48] = {0};
inline int mock_pin_in[48] = {0};
inline uint32_t mock_mv = 280;          // lo que "lee" el ADC (280 mV = 28.0 °C)
inline int mock_relay_writes = 0;

inline uint32_t millis() { return mock_millis; }
inline void delay(uint32_t ms) { mock_millis += ms; }
inline void pinMode(int, int) {}
inline void digitalWrite(int p, int v) { mock_pin_out[p] = v; mock_relay_writes++; }
inline int digitalRead(int p) { return mock_pin_in[p]; }
inline void analogReadResolution(int) {}
inline void analogSetPinAttenuation(int, int) {}
inline uint32_t analogReadMilliVolts(int) { return mock_mv; }

struct MockSerial {
  std::string out;
  std::string in;
  size_t pos = 0;
  void begin(int) {}
  void println(const char* s) { out += s; out += "\n"; }
  void printf(const char* fmt, ...) {
    char b[256];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(b, sizeof(b), fmt, ap);
    va_end(ap);
    out += b;
  }
  int available() { return (int)(in.size() - pos); }
  int read() { return pos < in.size() ? (unsigned char)in[pos++] : -1; }
};
inline MockSerial Serial;

struct TwoWire { void begin(int, int) {} };
inline TwoWire Wire;

#include <vector>
#include <cstring>
inline uint32_t esp_random() { return 0x12345678u; }
struct Preferences {
  void begin(const char*, bool) {}
  uint32_t getUInt(const char* k, uint32_t d) { auto it = nvs().find(k); return it == nvs().end() ? d : it->second; }
  void putUInt(const char* k, uint32_t v) { nvs()[k] = v; }
  static std::map<std::string, uint32_t>& nvs() { static std::map<std::string, uint32_t> m; return m; }
  // blobs (registro de ciclos)
  static std::map<std::string, std::vector<uint8_t>>& blobs() { static std::map<std::string, std::vector<uint8_t>> m; return m; }
  size_t putBytes(const char* k, const void* v, size_t n) { auto p = (const uint8_t*)v; blobs()[k].assign(p, p + n); return n; }
  size_t getBytesLength(const char* k) { auto it = blobs().find(k); return it == blobs().end() ? 0 : it->second.size(); }
  size_t getBytes(const char* k, void* v, size_t n) {
    auto it = blobs().find(k);
    if (it == blobs().end()) return 0;
    size_t m = it->second.size() < n ? it->second.size() : n;
    memcpy(v, it->second.data(), m);
    return m;
  }
};

inline char mock_lcd[2][17] = {"                ", "                "};
struct LiquidCrystal_I2C {
  int col = 0, row = 0;
  LiquidCrystal_I2C(uint8_t, uint8_t, uint8_t) {}
  void init() {}
  void backlight() {}
  void setCursor(int c, int r) { col = c; row = r; }
  void print(const char* s) {
    for (int i = 0; s[i] && col + i < 16; i++) mock_lcd[row][col + i] = s[i];
  }
};

struct IPAddress {
  uint8_t o[4] = {0, 0, 0, 0};
  uint8_t operator[](int i) const { return o[i]; }
};

struct ClienteImpl {
  std::string rx;      // lo que la PC envía al ESP32
  size_t rxpos = 0;
  std::string tx;      // lo que el ESP32 envía a la PC
  bool conectado = true;
};
inline std::shared_ptr<ClienteImpl> mock_pending_client;

struct WiFiClient {
  std::shared_ptr<ClienteImpl> p;
  WiFiClient() {}
  explicit WiFiClient(std::shared_ptr<ClienteImpl> q) : p(q) {}
  operator bool() const { return p && p->conectado; }
  bool connected() { return p && p->conectado; }
  int available() { return p ? (int)(p->rx.size() - p->rxpos) : 0; }
  int read() { return (p && p->rxpos < p->rx.size()) ? (unsigned char)p->rx[p->rxpos++] : -1; }
  void stop() { if (p) p->conectado = false; p.reset(); }
  void setNoDelay(bool) {}
  void println(const char* s) { if (p && p->conectado) { p->tx += s; p->tx += "\r\n"; } }
};

struct WiFiServer {
  explicit WiFiServer(int) {}
  void begin() {}
  WiFiClient available() {
    WiFiClient c(mock_pending_client);
    mock_pending_client.reset();
    return c;
  }
};

struct WiFiClass {
  void mode(int) {}
  bool softAP(const char*, const char*, int, int, int) { return true; }
  IPAddress softAPIP() { IPAddress a; a.o[0] = 192; a.o[1] = 168; a.o[2] = 4; a.o[3] = 1; return a; }
};
inline WiFiClass WiFi;

// ---- FreeRTOS falso (colas sin hilos; las pruebas llaman a la web en el mismo hilo) ----
#include <deque>
#include <vector>
#include <functional>
typedef int BaseType_t;
typedef uint32_t TickType_t;
#define pdTRUE 1
#define pdFALSE 0
#define pdMS_TO_TICKS(ms) ((TickType_t)(ms))
#define PROGMEM
struct MockCola { size_t tam; size_t cap; std::deque<std::vector<char>> d; };
typedef MockCola* QueueHandle_t;
typedef int portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED 0
inline void portENTER_CRITICAL(portMUX_TYPE*) {}
inline void portEXIT_CRITICAL(portMUX_TYPE*) {}
inline void vTaskDelay(TickType_t) {}
// Se llama cuando alguien espera en una cola vacía (simula que el loop corre mientras tanto)
inline std::function<void()> mock_al_esperar;
inline QueueHandle_t xQueueCreate(size_t cap, size_t tam) { return new MockCola{tam, cap, {}}; }
inline BaseType_t xQueueSend(QueueHandle_t q, const void* item, TickType_t) {
  if (q->d.size() >= q->cap) return pdFALSE;
  const char* c = (const char*)item;
  q->d.emplace_back(c, c + q->tam);
  return pdTRUE;
}
inline BaseType_t xQueueReceive(QueueHandle_t q, void* item, TickType_t espera) {
  if (q->d.empty() && espera > 0 && mock_al_esperar) mock_al_esperar();
  if (q->d.empty()) return pdFALSE;
  memcpy(item, q->d.front().data(), q->tam);
  q->d.pop_front();
  return pdTRUE;
}
inline void xQueueReset(QueueHandle_t q) { q->d.clear(); }
inline int mock_tareas = 0;
inline BaseType_t xTaskCreatePinnedToCore(void (*)(void*), const char*, uint32_t, void*, int, void*, int) { mock_tareas++; return pdTRUE; }

// ---- PWM (LEDC) falso: guarda el último duty escrito ----
inline uint32_t mock_ledc_duty = 0;
inline uint32_t mock_ledc_freq = 0;
inline int mock_ledc_pin = -1;
inline uint32_t ledcSetup(uint8_t, uint32_t f, uint8_t) { mock_ledc_freq = f; return f; }
inline void ledcAttachPin(uint8_t pin, uint8_t) { mock_ledc_pin = pin; }
inline void ledcWrite(uint8_t, uint32_t duty) { mock_ledc_duty = duty; }
