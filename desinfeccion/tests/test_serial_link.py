"""Prueba del enlace USB (SerialLink) contra el firmware REAL simulado. Uso: python test_serial_link.py <ruta_a_sim_esp32>

No necesita pyserial ni el ESP32: usa un "pyserial" falso cuyo puerto es un socket al simulador.
"""
import os, socket, subprocess, sys, time, types
SIM = sys.argv[1]
APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app")
sys.path.insert(0, APP)
s = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]; s.close()
sim = subprocess.Popen([SIM, str(PORT), "20"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(0.8)
abiertos = []
class FakeSerial:
    def __init__(self): self.port=None; self.dtr=True; self.rts=True; self.sock=None
    def open(self):
        abiertos.append((self.port, self.dtr, self.rts))
        self.sock = socket.create_connection(("127.0.0.1", PORT)); self.sock.settimeout(self.timeout)
    @property
    def in_waiting(self): return 0
    def read(self, n):
        try: return self.sock.recv(4096)
        except socket.timeout: return b""
    def write(self, b): self.sock.sendall(b)
    def close(self): self.sock.close()
class P:  # puerto listado
    def __init__(self, d, v): self.device=d; self.vid=v
serial = types.ModuleType("serial"); serial.Serial = FakeSerial
tools = types.ModuleType("serial.tools"); lp = types.ModuleType("serial.tools.list_ports")
lp.comports = lambda: [P("COM3", None), P("COM7", 0x10C4)]
tools.list_ports = lp; serial.tools = tools
sys.modules.update({"serial": serial, "serial.tools": tools, "serial.tools.list_ports": lp})
import link
fallos = []
def check(c, t):
    if not c: fallos.append(t); print("FALLA:", t)
check(isinstance(link.crear_enlace("USB"), link.SerialLink), "USB -> SerialLink")
check(isinstance(link.crear_enlace("COM5"), link.SerialLink), "COM5 -> SerialLink")
check(isinstance(link.crear_enlace("/dev/ttyUSB0"), link.SerialLink), "/dev -> SerialLink")
check(isinstance(link.crear_enlace("192.168.4.1"), link.WifiLink), "IP -> WifiLink")
L = link.SerialLink("USB"); L.start()
def esperar(pred, t=8):
    fin = time.time() + t; vistos = []
    while time.time() < fin:
        try: ev = L.events.get(timeout=0.2)
        except Exception: continue
        vistos.append(ev)
        if pred(ev): return ev, vistos
    return None, vistos
ev, _ = esperar(lambda e: e[0] == "enlace")
check(ev and ev[1] == "USB (COM7)", f"enlace por el puerto del ESP32: {ev}")
check(abiertos and abiertos[0][1:] == (False, False), f"DTR/RTS en falso al abrir: {abiertos}")
ev, _ = esperar(lambda e: e[0] == "estado")
check(ev is not None, "recibe estado S")
ev, _ = esperar(lambda e: e[0] == "data")
check(ev is not None, "recibe datos D")
check(L.send("START:1"), "envía START")
ev, v = esperar(lambda e: e[0] == "estado" and e[1].get("estado") == link.E_CICLO)
check(ev is not None, f"el ESP32 entra en ciclo tras START por USB")
L.send("STOP")
L.stop(); sim.terminate()
print("SERIAL: TODO OK" if not fallos else f"SERIAL: {len(fallos)} FALLAS")
