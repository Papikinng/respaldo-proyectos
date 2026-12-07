"""Enlace con el ESP32 del equipo de desinfección: por cable USB (serial) o por WiFi (TCP).

- USB (serial, recomendado): el mismo cable USB-C que alimenta el ESP32. El chip USB-serie de la
  placa (CP2102 / CH340) aparece en la PC como un puerto COM. 115200 baudios.
- WiFi (TCP): la PC se conecta a la red del ESP32 y abre un socket a 192.168.4.1:5000.

Los dos hablan el mismo protocolo de líneas de texto y se reconectan solos si se pierde el enlace.
"""

import queue
import re
import socket
import threading
import time

WIFI_SSID = "DESINFECCION-ESP32"   # debe coincidir con WIFI_SSID del firmware
HOST_DEFECTO = "192.168.4.1"
PUERTO_DEFECTO = 5000
BAUDIOS = 115200

# Chips USB-serie de las placas ESP32 (VID USB): Silicon Labs CP210x, WCH CH340/CH9102, FTDI, Espressif
VID_ESP32 = (0x10C4, 0x1A86, 0x0403, 0x303A)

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
        if tag == "L" and len(partes) >= 3 and partes[1] == "END":
            return ("registro_fin", {"ultimo": int(partes[2]), "equipo": int(partes[3]) if len(partes) > 3 else 0})
        if tag == "L" and len(partes) >= 11:
            return (
                "registro",
                {
                    "n": int(partes[1]),
                    "inicio": int(partes[2]),
                    "fin": int(partes[3]),
                    "minutos": int(partes[4]),
                    "segundos": int(partes[5]),
                    "resultado": int(partes[6]),
                    "aperturas": int(partes[7]),
                    "origen": int(partes[8]),
                    "temp_max": int(partes[9]) / 10.0,
                    "alarma": int(partes[10]),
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


class SerialLink:
    """Igual que WifiLink, pero por el cable USB (puerto serie). Misma cola de eventos y misma API.

    `destino`: "USB" (busca solo el puerto del ESP32) o el nombre del puerto ("COM5", "/dev/ttyUSB0").
    """

    def __init__(self, destino="USB", baudios=BAUDIOS):
        self.destino = destino.strip() or "USB"
        self.baudios = int(baudios)
        self.events = queue.Queue()
        self._ser = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _elegir_puerto(self):
        if not es_auto(self.destino):
            return self.destino
        candidatos = puertos_esp32()
        return candidatos[0] if candidatos else None

    def _abrir(self, puerto):
        import serial
        ser = serial.Serial()
        ser.port = puerto
        ser.baudrate = self.baudios
        ser.timeout = 0.5
        ser.write_timeout = 1.0
        # DTR/RTS en falso ANTES de abrir: en las placas ESP32 esas líneas manejan EN/BOOT
        # y abrir el puerto con ellas activas reinicia el ESP32 (cortaría un ciclo en curso).
        ser.dtr = False
        ser.rts = False
        ser.open()
        return ser

    def _run(self):
        try:
            import serial  # noqa: F401
        except ImportError:
            self.events.put(("perdido", "Falta la librería pyserial: ejecuta iniciar.py o "
                                        "python -m pip install -r requirements.txt"))
            return
        avisado = False
        while not self._stop.is_set():
            puerto = self._elegir_puerto()
            if puerto is None:
                if not avisado:
                    self.events.put(("perdido", "No se encuentra el ESP32 por USB. Revisa el cable "
                                                "(debe ser de datos, no solo de carga) y el driver CP210x/CH340."))
                    avisado = True
                self._stop.wait(REINTENTO_S)
                continue
            if not avisado:
                self.events.put(("status", f"Conectando por USB ({puerto})…"))
            try:
                ser = self._abrir(puerto)
            except Exception as e:   # SerialException, OSError, PermissionError (puerto ocupado)
                if not avisado:
                    self.events.put(("perdido", f"No se pudo abrir {puerto}: {_motivo(e)}. "
                                                "Cierra el Monitor Serie de Arduino si está abierto."))
                    avisado = True
                self._stop.wait(REINTENTO_S)
                continue
            with self._lock:
                self._ser = ser
            avisado = False
            self.events.put(("enlace", f"USB ({puerto})"))
            motivo = self._leer(ser)
            with self._lock:
                self._ser = None
            try:
                ser.close()
            except Exception:
                pass
            if self._stop.is_set():
                break
            self.events.put(("perdido", motivo))
            avisado = True
            self._stop.wait(REINTENTO_S)

    def _leer(self, ser):
        buf = b""
        ultimo_rx = time.time()
        ultimo_ping = 0.0
        while not self._stop.is_set():
            ahora = time.time()
            if ahora - ultimo_ping >= PING_CADA_S:
                ultimo_ping = ahora
                try:
                    with self._lock:
                        ser.write(b"PING\n")
                except Exception as e:
                    return f"Se perdió el enlace USB: {_motivo(e)}"
            try:
                datos = ser.read(ser.in_waiting or 1)
            except Exception as e:
                return f"Se desconectó el cable USB: {_motivo(e)}"
            if not datos:
                if time.time() - ultimo_rx > SIN_DATOS_S:
                    return "El equipo dejó de responder por USB."
                continue
            ultimo_rx = time.time()
            buf += datos
            while b"\n" in buf:
                linea, buf = buf.split(b"\n", 1)
                ev = parsear_linea(linea.decode("utf-8", errors="ignore"))
                if ev:
                    self.events.put(ev)
            if len(buf) > 4096:      # basura sin saltos de línea (arranque del ESP32): se descarta
                buf = b""
        return "Cerrado."

    def send(self, cmd):
        with self._lock:
            ser = self._ser
            if ser is None:
                return False
            try:
                ser.write((cmd.strip() + "\n").encode("ascii", errors="ignore"))
                return True
            except Exception:
                return False

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        with self._lock:
            if self._ser:
                try:
                    self._ser.close()
                except Exception:
                    pass


def es_auto(destino):
    return destino.strip().upper() in ("", "USB", "AUTO")


def es_ip(destino):
    """True si el destino es una dirección de red (IP o nombre con punto), no un puerto serie."""
    d = destino.strip()
    return bool(re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", d)) or ("." in d and not d.startswith("/"))


def puertos_esp32():
    """Puertos serie que parecen un ESP32 (por el chip USB de la placa); si no hay, todos los USB."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    todos = list(list_ports.comports())
    esp = [p.device for p in todos if p.vid in VID_ESP32]
    if esp:
        return esp
    return [p.device for p in todos if p.vid is not None]


def crear_enlace(destino, puerto_tcp=PUERTO_DEFECTO):
    """USB / COMx / /dev/tty… → SerialLink;  192.168.4.1 → WifiLink."""
    if es_ip(destino):
        return WifiLink(destino.strip(), puerto_tcp)
    return SerialLink(destino)


def _motivo(e):
    return str(e) or e.__class__.__name__
