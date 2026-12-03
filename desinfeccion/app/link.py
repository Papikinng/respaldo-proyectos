"""Enlace WiFi (TCP) con el ESP32 del equipo de desinfección.

El ESP32 crea su propia red WiFi; la PC se conecta a ella y este módulo abre un
socket TCP a 192.168.4.1:5000. Se reconecta solo si se pierde el enlace.
"""

import queue
import socket
import threading
import time

WIFI_SSID = "DESINFECCION-ESP32"   # debe coincidir con WIFI_SSID del firmware
HOST_DEFECTO = "192.168.4.1"
PUERTO_DEFECTO = 5000

# Estados del equipo (los mismos que el firmware)
E_LISTO, E_CICLO, E_PUERTA, E_ESPERA, E_ALARMA = 0, 1, 2, 3, 4
ACTIVOS = (E_CICLO, E_PUERTA, E_ESPERA, E_ALARMA)      # hay un ciclo (en curso o en pausa)

# Alarmas de temperatura (campo 7 de la línea S)
AL_NINGUNA, AL_CALOR, AL_SENSOR = 0, 1, 2

PING_CADA_S = 2.0          # el firmware corta la conexión si pasan 10 s sin recibir nada
SIN_DATOS_S = 6.0          # sin recibir nada del ESP32 en este tiempo se da el enlace por perdido
REINTENTO_S = 2.0
TIMEOUT_CONEXION_S = 4.0


def parsear_linea(linea):
    """Convierte una línea del ESP32 en un evento (tipo, contenido) o None."""
    linea = linea.strip()
    if not linea:
        return None
    partes = linea.split(",")
    tag = partes[0]
    try:
        if tag == "D" and len(partes) >= 5:
            return (
                "data",
                {
                    "temp": float(partes[1]),
                    "real": float(partes[2]),
                    "seg": int(partes[3]),
                    "alerta": partes[4].strip() == "1",
                    "ventilador": int(partes[5]) if len(partes) > 5 else None,
                },
            )
        if tag == "S" and len(partes) >= 6:
            return (
                "estado",
                {
                    "estado": int(partes[1]),
                    "puerta": partes[2].strip() == "1",
                    "restante": int(partes[3]),
                    "duracion": int(partes[4]),
                    "min": int(partes[5]),
                    "alarma": int(partes[6]) if len(partes) > 6 else AL_NINGUNA,
                    "silenciada": partes[7].strip() == "1" if len(partes) > 7 else False,
                },
            )
        if tag == "E" and len(partes) >= 2:
            seg = int(partes[2]) if len(partes) > 2 else 0
            return ("evento", {"tipo": partes[1].strip(), "seg": seg})
    except ValueError:
        return ("log", linea)
    if tag == "ERR":
        return ("err", linea)
    if tag == "READY":
        return ("ready", linea)
    return ("log", linea)


class WifiLink:
    """Mantiene la conexión TCP con el ESP32 en un hilo y deja los eventos en `events`.

    Eventos en la cola:
      ("status", texto)    progreso de la conexión ("Conectando…")
      ("enlace", host)     conexión establecida
      ("perdido", motivo)  se perdió el enlace (se reintenta solo)
      ("data" | "estado" | "evento" | "err" | "ready" | "log", contenido)   mensajes del ESP32
    """

    def __init__(self, host=HOST_DEFECTO, puerto=PUERTO_DEFECTO):
        self.host = host
        self.puerto = int(puerto)
        self.events = queue.Queue()
        self._sock = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    # ---------------------------------------------------------------- hilo
    def _run(self):
        avisado = False
        while not self._stop.is_set():
            if not avisado:
                self.events.put(("status", f"Conectando a {self.host}…"))
            try:
                sock = socket.create_connection((self.host, self.puerto), timeout=TIMEOUT_CONEXION_S)
            except OSError as e:
                if not avisado:
                    self.events.put(("perdido", f"No se encuentra el equipo en {self.host}: {_motivo(e)}"))
                    avisado = True
                self._stop.wait(REINTENTO_S)
                continue

            sock.settimeout(0.5)
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            with self._lock:
                self._sock = sock
            avisado = False
            self.events.put(("enlace", self.host))
            motivo = self._leer(sock)
            with self._lock:
                self._sock = None
            try:
                sock.close()
            except OSError:
                pass
            if self._stop.is_set():
                break
            self.events.put(("perdido", motivo))
            avisado = True
            self._stop.wait(REINTENTO_S)

    def _leer(self, sock):
        """Lee líneas hasta que se pierda la conexión. Devuelve el motivo."""
        buf = b""
        ultimo_rx = time.time()
        ultimo_ping = 0.0
        while not self._stop.is_set():
            ahora = time.time()
            if ahora - ultimo_ping >= PING_CADA_S:
                ultimo_ping = ahora
                try:
                    sock.sendall(b"PING\n")
                except OSError as e:
                    return f"Se perdió la conexión: {_motivo(e)}"
            try:
                datos = sock.recv(2048)
            except socket.timeout:
                if time.time() - ultimo_rx > SIN_DATOS_S:
                    return "El equipo dejó de responder."
                continue
            except OSError as e:
                return f"Se perdió la conexión: {_motivo(e)}"
            if not datos:
                return "El equipo cerró la conexión."
            ultimo_rx = time.time()
            buf += datos
            while b"\n" in buf:
                linea, buf = buf.split(b"\n", 1)
                ev = parsear_linea(linea.decode("utf-8", errors="ignore"))
                if ev:
                    self.events.put(ev)
        return "Cerrado."

    # ---------------------------------------------------------------- API
    def send(self, cmd):
        """Envía una orden al ESP32. Devuelve True si se pudo enviar."""
        with self._lock:
            sock = self._sock
            if sock is None:
                return False
            try:
                sock.sendall((cmd.strip() + "\n").encode("ascii", errors="ignore"))
                return True
            except OSError:
                try:
                    sock.close()   # fuerza que el hilo detecte el corte y reconecte
                except OSError:
                    pass
                return False

    def stop(self):
        self._stop.set()
        with self._lock:
            if self._sock:
                try:
                    self._sock.close()
                except OSError:
                    pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)


def _motivo(e):
    return str(e) or e.__class__.__name__
