"""Prueba de punta a punta: la lógica REAL de app.py + link.py + database.py contra el firmware REAL
(el .ino compilado en la PC con librerías falsas, ver firmware/test/sim_esp32.cpp) por un socket TCP.

Uso:  python test_integracion.py <ruta_a_sim_esp32>
Solo para desarrollo: no forma parte del equipo ni de la interfaz.
"""

import os
import select
import socket
import subprocess
import sys
import tempfile
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.join(AQUI, "..", "app"))

import stubs_gui  # noqa: E402

Msg, filedialog = stubs_gui.instalar()

import app as appmod  # noqa: E402
from link import AL_CALOR, AL_NINGUNA, AL_SENSOR, E_ALARMA, E_CICLO, E_ESPERA, E_LISTO, E_PUERTA, WifiLink, parsear_linea  # noqa: E402

fallos = []


def check(cond, texto):
    if not cond:
        fallos.append(texto)
        print("  FALLA:", texto)


def puerto_libre():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Sim:
    def __init__(self, ruta, puerto, velocidad):
        self.p = subprocess.Popen([ruta, str(puerto), str(velocidad)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, errors="replace")
        self.leer()  # "LISTO <puerto>"

    def leer(self, timeout=3.0):
        r, _, _ = select.select([self.p.stdout], [], [], timeout)
        return self.p.stdout.readline().strip() if r else ""

    def cmd(self, c):
        self.p.stdin.write(c + "\n")
        self.p.stdin.flush()

    def rele(self):
        self.cmd("rele")
        return self.leer() == "RELE 1"

    def lcd(self):
        self.cmd("lcd")
        return self.leer()

    def cerrar(self):
        try:
            self.cmd("quit")
            self.p.wait(timeout=3)
        except Exception:
            self.p.kill()


def main(ruta_sim):
    # ---------------------------------------------------------------- pruebas del protocolo
    check(parsear_linea("S,1,0,540,600,10") == ("estado", {"estado": 1, "puerta": False, "restante": 540, "duracion": 600, "min": 10, "alarma": 0, "silenciada": False}), "parseo S (firmware anterior)")
    check(parsear_linea("S,4,0,540,600,10,1,1") == ("estado", {"estado": 4, "puerta": False, "restante": 540, "duracion": 600, "min": 10, "alarma": 1, "silenciada": True}), "parseo S con alarma")
    check(parsear_linea("E,DOOR,431") == ("evento", {"tipo": "DOOR", "seg": 431}), "parseo E,DOOR")
    check(parsear_linea("D,23.0,28.0,3600,1")[1]["alerta"] is True, "parseo D")
    check(parsear_linea("E,DONE,600") == ("evento", {"tipo": "DONE", "seg": 600}), "parseo E")
    check(parsear_linea("ERR,DOOR") == ("err", "ERR,DOOR"), "parseo ERR")
    check(parsear_linea("S,x,y")[0] == "log" or parsear_linea("S,x,y") is None, "parseo S roto no revienta")

    # enlace a un puerto sin nadie: avisa UNA vez y sigue reintentando
    mudo = WifiLink("127.0.0.1", puerto_libre())
    mudo.start()
    time.sleep(2.8)
    tipos = []
    while not mudo.events.empty():
        tipos.append(mudo.events.get()[0])
    mudo.stop()
    check(tipos.count("perdido") == 1 and "enlace" not in tipos, f"sin equipo: un solo aviso ({tipos})")

    # ---------------------------------------------------------------- app contra el firmware
    tmp = tempfile.mkdtemp()
    appmod.DB_REAL = os.path.join(tmp, "equipo.db")
    puerto = puerto_libre()
    sim = Sim(ruta_sim, puerto, 20)      # el tiempo del equipo corre 20 veces más rápido
    a = appmod.App()
    a.db.set("esp_host", "127.0.0.1")
    a.db.set("esp_port", puerto)
    a.db.set("guardar_cada_s", 1)
    avisos_puerta = []
    a.sonido.puerta = lambda: avisos_puerta.append(time.time())

    def bombear(cond, timeout=12.0, que=""):
        fin = time.time() + timeout
        while time.time() < fin:
            a._poll()
            if cond():
                return True
            time.sleep(0.02)
        check(False, f"tiempo agotado esperando: {que}")
        return False

    def texto(w):
        return w.kw.get("text", "")

    def ciclo_db():
        f = a.db.listar_ciclos()
        return f[0] if f else None

    def res_db():
        f = ciclo_db()
        return f["resultado"] if f else None

    try:
        # 1) conexión y pantalla principal
        check(not a.enlace_ok and "SIN CONEXIÓN" in texto(a.lbl_banner), "antes de conectar muestra SIN CONEXIÓN")
        a._conectar()
        bombear(lambda: a.enlace_ok and a.estado == E_LISTO, que="conexión y primer estado")
        check(texto(a.lbl_banner) == "LISTO PARA DESINFECTAR", "banner LISTO")
        check(texto(a.chip_puerta) == "CERRADA" and texto(a.chip_focos) == "APAGADOS", "puerta cerrada, focos apagados")
        check(a.btn_ciclo[10].kw["state"] == "normal" and a.btn_ciclo_otro.kw["state"] == "normal", "botones de ciclo habilitados")
        check(a.btn_continuar.kw["state"] == "disabled" and a.btn_apagar.kw["state"] == "disabled", "continuar/apagar deshabilitados")
        bombear(lambda: "23.0" in texto(a.lbl_temp_ctl), que="temperatura base 23")
        check(not sim.rele(), "focos apagados al conectar")
        check(texto(a.lbl_conexion).startswith("Conectado"), "estado de conexión")

        # 2) ciclo de 1 minuto
        a.iniciar_ciclo(1)
        bombear(lambda: a.estado == E_CICLO, que="inicio de ciclo")
        check(sim.rele(), "focos ENCENDIDOS durante el ciclo")
        check(a.esp_registro is True, "el firmware tiene registro de ciclos propio (LOG)")
        check(ciclo_db() is None, "el ciclo en curso aún no está en la base (se guarda al terminar, desde el ESP32)")
        check("CICLO EN CURSO" in texto(a.lbl_banner) and texto(a.chip_focos) == "ENCENDIDOS", "banner de ciclo en curso")
        check(a.btn_apagar.kw["state"] == "normal" and a.btn_ciclo[10].kw["state"] == "disabled", "durante el ciclo solo se puede apagar")
        time.sleep(0.4)

        # 3) abrir la puerta: focos apagados, pantalla avisa
        sim.cmd("door open")
        bombear(lambda: a.estado == E_PUERTA, que="pausa por puerta abierta")
        check(not sim.rele(), "puerta abierta: focos APAGADOS")
        check("PUERTA ABIERTA" in texto(a.lbl_banner) and "FOCOS APAGADOS" in texto(a.lbl_banner), "banner puerta abierta + focos apagados")
        check(texto(a.chip_puerta) == "ABIERTA" and texto(a.chip_focos) == "APAGADOS", "chips puerta/focos")
        check(a.btn_continuar.kw["state"] == "disabled", "con la puerta abierta no se puede continuar")
        bombear(lambda: len(avisos_puerta) == 1, que="aviso sonoro de 2 s al abrir la puerta en pleno ciclo")
        check(a.estado == E_PUERTA, "el aviso de puerta NO cierra el registro del ciclo")
        check("PUERTA ABIERTA" in sim.lcd(), "la LCD del equipo también avisa")
        rest_pausa = a.restante
        time.sleep(0.6)
        for _ in range(10):
            a._poll(); time.sleep(0.02)
        check(a.restante == rest_pausa, "el tiempo no corre con la puerta abierta")

        # 4) cerrar la puerta: se habilitan Continuar / Apagar, los focos NO se encienden solos
        sim.cmd("door closed")
        bombear(lambda: a.estado == E_ESPERA, que="espera de decisión")
        check(a.btn_continuar.kw["state"] == "normal" and a.btn_apagar.kw["state"] == "normal", "se habilitan Continuar y Apagar")
        check("CICLO EN PAUSA" in texto(a.banner and a.lbl_banner), "banner de pausa")
        time.sleep(1.2)
        for _ in range(10):
            a._poll(); time.sleep(0.02)
        check(a.estado == E_ESPERA and not sim.rele(), "no se reanuda solo (focos siguen apagados)")

        # 5) continuar y terminar
        a.continuar_ciclo()
        bombear(lambda: a.estado == E_CICLO, que="continuar ciclo")
        check(sim.rele(), "al continuar los focos se encienden")
        bombear(lambda: a.estado == E_LISTO, timeout=15, que="fin del ciclo")
        check(not sim.rele(), "ciclo terminado: focos apagados")
        bombear(lambda: res_db() == "Completado", que="ciclo completado en la base de datos")
        f = ciclo_db()
        check(f["minutos"] == 1 and 55 <= f["segundos"] <= 61 and f["aperturas"] == 1, f"datos del ciclo guardados (seg={f['segundos']}, aperturas={f['aperturas']})")
        check(f["origen"] == "PC (WiFi)" and f["temp_max"] is not None and f["inicio"][:4] >= "2026", f"origen, temperatura máxima y fecha del ciclo ({f['origen']}, {f['temp_max']}, {f['inicio']})")
        check("completado" in a.lbl_msg.kw.get("text", "").lower(), "aviso de ciclo completado")
        bombear(lambda: 55 <= a.seg_actual <= 62, que="horas de focos = segundos con focos encendidos")
        bombear(lambda: a.db.get("horas_totales_s", float) >= 55, que="horas guardadas en la base de datos")

        # 6) duración personalizada + apagar
        a.ent_min.delete(0, "end"); a.ent_min.insert(0, "2")
        a.iniciar_ciclo_personalizado()
        bombear(lambda: a.estado == E_CICLO and a.duracion == 120, que="ciclo personalizado de 2 min")
        time.sleep(0.3)
        a.apagar_ciclo()
        bombear(lambda: a.estado == E_LISTO, que="apagar ciclo")
        check(not sim.rele(), "apagar ciclo: focos apagados")
        bombear(lambda: res_db() == "Detenido", que="ciclo detenido en la base de datos")
        check(len(a.db.listar_ciclos()) == 2, "dos ciclos registrados")

        # 7) duraciones no válidas
        n = len(Msg.registro)
        for malo in ("0", "150", "abc", ""):
            a.ent_min.delete(0, "end"); a.ent_min.insert(0, malo)
            a.iniciar_ciclo_personalizado()
        check(len(Msg.registro) == n + 4 and a.estado == E_LISTO, "duraciones no válidas se rechazan")

        # 8) iniciar con la puerta abierta: la interfaz lo impide y el equipo también
        sim.cmd("door open")
        bombear(lambda: a.puerta_abierta, que="puerta abierta en reposo")
        check("PUERTA ABIERTA" in texto(a.lbl_banner) and a.btn_ciclo[10].kw["state"] == "disabled", "en reposo con puerta abierta no deja iniciar")
        a._enviar("START:10")
        bombear(lambda: "puerta está abierta" in a.lbl_msg.kw.get("text", ""), que="el equipo rechaza START con la puerta abierta")
        check(a.estado == E_LISTO and not sim.rele(), "no arrancó")
        sim.cmd("door closed")
        bombear(lambda: not a.puerta_abierta, que="puerta cerrada")
        check(len(avisos_puerta) == 1, "abrir la puerta SIN ciclo no hace sonar el aviso")

        # 8b) sobrecalentamiento en reposo: alarma, no deja iniciar, se puede silenciar
        sim.cmd("mv 600")
        bombear(lambda: a.alarma == AL_CALOR, timeout=15, que="alarma de sobrecalentamiento")
        check("SOBRECALENTAMIENTO" in texto(a.lbl_banner), "banner de sobrecalentamiento")
        check(a.btn_ciclo[10].kw["state"] == "disabled", "con alarma no se puede iniciar")
        check(a._silenciar_visible and a.sonido._alarma, "suena la alarma y aparece Silenciar")
        a.silenciar_alarma()
        bombear(lambda: a.silenciada, que="alarma silenciada (confirmada por el equipo)")
        check(not a.sonido._alarma and not a._silenciar_visible, "silenciada: deja de sonar")
        sim.cmd("mv 280")
        bombear(lambda: a.alarma == AL_NINGUNA, timeout=15, que="alarma normalizada")
        check(a.btn_ciclo[10].kw["state"] == "normal" and not a.silenciada, "normalizada: se puede iniciar de nuevo")

        # 8c) sobrecalentamiento EN PLENO CICLO: apaga focos, pausa, no reanuda sola
        a.iniciar_ciclo(5)
        bombear(lambda: a.estado == E_CICLO, que="ciclo de 5 min")
        sim.cmd("mv 600")
        bombear(lambda: a.estado == E_ALARMA, timeout=15, que="pausa por alarma")
        check(not sim.rele(), "sobrecalentamiento: focos APAGADOS")
        check("FOCOS APAGADOS" in texto(a.lbl_banner) and a.btn_continuar.kw["state"] == "disabled", "banner de alarma y no deja continuar")
        check("SOBRECALOR" in sim.lcd(), "la LCD del equipo avisa el sobrecalentamiento")
        sim.cmd("mv 0")
        bombear(lambda: a.alarma == AL_SENSOR, timeout=15, que="falla del sensor")
        check("FALLA DEL SENSOR" in texto(a.lbl_banner) and not sim.rele(), "banner de falla del sensor")
        sim.cmd("mv 280")
        bombear(lambda: a.estado == E_ESPERA, timeout=15, que="alarma normalizada: espera decisión")
        check(not sim.rele(), "al normalizarse NO se reanuda solo")
        a.apagar_ciclo()
        bombear(lambda: a.estado == E_LISTO, que="apagar tras la alarma")
        bombear(lambda: res_db() == "Detenido", que="ciclo con alarma registrado como detenido")

        # 9) pérdida de enlace en pleno ciclo: el equipo sigue, la app se reengancha sin duplicar el registro
        a.iniciar_ciclo(3)
        bombear(lambda: a.estado == E_CICLO, que="ciclo de 3 min")
        filas = len(a.db.listar_ciclos())
        a.link._sock.close()
        bombear(lambda: not a.enlace_ok, que="detecta pérdida de enlace")
        check("Sin enlace" in texto(a.lbl_conexion) and "SIN CONEXIÓN" in texto(a.lbl_banner), "avisa que no hay enlace")
        check(sim.rele(), "sin enlace el ciclo sigue en el equipo")
        bombear(lambda: a.enlace_ok and a.estado == E_CICLO, timeout=10, que="reconexión automática")
        a.apagar_ciclo()
        bombear(lambda: a.estado == E_LISTO, que="apagar tras reconectar")
        bombear(lambda: len(a.db.listar_ciclos()) == filas + 1, que="ciclo con corte de enlace registrado una sola vez")
        check(sum(1 for f in a.db.listar_ciclos() if f["minutos"] == 3) == 1, "no se duplica el registro al reconectar")

        # 9b) ciclo desde el CELULAR con la interfaz de la PC cerrada: queda en el ESP32 y se descarga al volver
        filas = len(a.db.listar_ciclos())
        a._desconectar()
        check(a.link is None, "PC desconectada")
        sim.cmd("web START:1")
        time.sleep(1.0)
        sim.cmd("web STOP")
        time.sleep(0.5)
        a._conectar()
        bombear(lambda: len(a.db.listar_ciclos()) == filas + 1, que="ciclo hecho desde el celular descargado del ESP32")
        cel = [f for f in a.db.listar_ciclos() if f["origen"] == "Celular"]
        check(len(cel) == 1 and cel[0]["resultado"] == "Detenido" and cel[0]["minutos"] == 1 and cel[0]["inicio"] != "Sin fecha",
              "ciclo del celular en el historial, con fecha")
        a._desconectar(); a._conectar()
        bombear(lambda: a.enlace_ok and a.esp_registro is True, que="reconexión")
        check(len(a.db.listar_ciclos()) == filas + 1, "al reconectar no se duplica el ciclo del celular")

        # 10) horas distintas entre equipo y base: ofrece restaurar
        a.db.guardar_horas_s(7200)
        a.seg_actual = 7200
        a.link._sock.close()
        bombear(lambda: not a.enlace_ok, que="corte para resincronizar")
        Msg.respuesta = True
        bombear(lambda: a.enlace_ok and a.estado == E_LISTO, timeout=10, que="reconexión")
        bombear(lambda: a.seg_actual >= 7200 and any("Contador de horas distinto" in r[1] for r in Msg.registro), que="restaura horas del equipo")

        # 11) mantenimiento: el aviso llega al equipo
        a.ent["intervalo_horas"].delete(0, "end"); a.ent["intervalo_horas"].insert(0, "2")
        a.guardar_ajustes()
        bombear(lambda: a.chip_mant_ctl.kw.get("text") == "VENCIDO", que="mantenimiento vencido en pantalla")
        vio = False
        fin = time.time() + 3
        while time.time() < fin and not vio:
            a._poll()
            vio = "MANTENIMIENTO" in sim.lcd()
            time.sleep(0.05)
        check(vio, "la LCD del equipo muestra !! MANTENIMIENTO")

        # 12) registrar mantenimiento reinicia el ciclo
        a.registrar_mantenimiento()
        bombear(lambda: a.chip_mant_ctl.kw.get("text") == "AL DÍA", que="mantenimiento al día")
        check(len(a.db.listar_mantenimientos()) == 1, "mantenimiento guardado")

        # 13) acceso a opciones avanzadas
        a._abrir_avanzado()
        ok, _ = a._verificar_login("admin", "mala")
        check(not ok, "contraseña incorrecta rechazada")
        ok, _ = a._verificar_login("admin", "1234")
        check(ok, "admin/1234 entra la primera vez")
        a._entrar_avanzado()
        check(a.avanzado, "entra a opciones avanzadas")
        for e, v in (("usuario", "tecnico"), ("actual", "1234"), ("nueva", "claveNueva9"), ("repetir", "claveNueva9")):
            a.ent_acceso[e].delete(0, "end"); a.ent_acceso[e].insert(0, v)
        a.cambiar_acceso()
        check(a.db.verificar_credenciales("tecnico", "claveNueva9") and not a.db.verificar_credenciales("admin", "1234"), "cambio de usuario y contraseña")
        a._salir_avanzado()
        for _ in range(5):
            res = a._verificar_login("tecnico", "x")
        check("Espera" in res[1] and not a._verificar_login("tecnico", "claveNueva9")[0], "5 intentos fallidos bloquean el acceso")

        # 14) exportar y cerrar
        destino = os.path.join(tmp, "lecturas.csv")
        filedialog.asksaveasfilename = lambda **k: destino
        appmod.filedialog = filedialog
        a.exportar_csv()
        check(os.path.exists(destino) and open(destino, encoding="utf-8-sig").read().count("\n") > 1, "exportación a CSV")
        import csv as _csv
        filas = list(_csv.reader(open(destino, encoding="utf-8-sig", newline=""), delimiter=";"))
        check(filas[0][:3] == ["Fecha", "Hora", "Temperatura (°C)"], "CSV: fecha y hora en columnas separadas")
        f1 = filas[-1]
        check(len(f1[0]) == 10 and f1[0][2] == "/" and len(f1[1]) == 8 and f1[1][2] == ":", "CSV: fecha DD/MM/AAAA y hora HH:MM:SS")
        check("," in f1[2] and "." not in f1[2], "CSV: coma decimal en la temperatura")
        check(f1[5] in ("Listo (sin ciclo)",) and f1[6] == "Apagados" and f1[7] in ("Abierta", "Cerrada") and f1[8] == "Ninguna", "CSV: estado, focos, puerta y alarma en texto")
        check(any(r[5] == "Ciclo en curso" and r[6] == "Encendidos" for r in filas[1:]), "CSV: lecturas durante un ciclo marcan focos encendidos")
        check(a.db.total_lecturas() > 0, "lecturas de temperatura guardadas")
        check(not sim.rele(), "focos apagados al final")
        a._cerrar()

        # 15) la app cerrada no afecta al equipo: reabrir la base conserva todo
        db2 = appmod.Database(appmod.DB_REAL)
        res = sorted((f["minutos"], f["resultado"], f["origen"]) for f in db2.listar_ciclos())
        esperado = sorted([(1, "Completado", "PC (WiFi)"), (2, "Detenido", "PC (WiFi)"), (5, "Detenido", "PC (WiFi)"),
                           (3, "Detenido", "PC (WiFi)"), (1, "Detenido", "Celular")])
        check(res == esperado, f"los ciclos siguen en la base de datos al reabrir: {res}")
        db2.cerrar()

    finally:
        sim.cerrar()

    # ---------------------------------------------------------------- fallback sin aviso E
    tmp2 = tempfile.mkdtemp()
    appmod.DB_REAL = os.path.join(tmp2, "equipo.db")
    b = appmod.App()
    b.enlace_ok = True
    b.esp_registro = False      # firmware antiguo, sin registro propio: la PC anota lo que ve
    b._on_estado({"estado": E_CICLO, "puerta": False, "restante": 30, "duracion": 60, "min": 1})
    check(b.ciclo_id is not None, "fallback: ciclo abierto")
    b._hubo_corte = True
    b._on_estado({"estado": E_LISTO, "puerta": False, "restante": 0, "duracion": 0, "min": 0})
    check(b.db.listar_ciclos()[0]["resultado"] == "Sin conexión", "fallback: ciclo terminado sin enlace queda como 'Sin conexión'")
    # app abierta con un ciclo YA en marcha en pausa por puerta: se registra igual
    b._on_estado({"estado": E_PUERTA, "puerta": True, "restante": 40, "duracion": 60, "min": 1})
    check(b.ciclo_id is not None, "ciclo ya en marcha al abrir la app se registra")

    # ---------------------------------------------------------------- borrar historial: pide contraseña
    check(not hasattr(b, "purgar"), "ya no existe la opción de borrar lecturas")
    b.db.set("esp_equipo", 777)
    b.db.importar_ciclo_esp(777, {"n": 5, "inicio": 0, "fin": 0, "minutos": 1, "segundos": 60, "resultado": 1,
                                  "aperturas": 0, "origen": 3, "temp_max": 25.0, "alarma": 0})
    b.db.set("esp_ultimo", 6)
    total = b.db.resumen_ciclos()["total"]
    check(total >= 2, "hay ciclos para borrar")
    Msg.texto = None
    b.borrar_historial_ciclos()
    check(b.db.resumen_ciclos()["total"] == total, "cancelar la contraseña no borra nada")
    Msg.texto = "mala"
    b.borrar_historial_ciclos()
    check(b.db.resumen_ciclos()["total"] == total and Msg.registro[-1][0] == "showerror", "contraseña incorrecta: no borra")
    Msg.texto, Msg.respuesta = "1234", False
    b.borrar_historial_ciclos()
    check(b.db.resumen_ciclos()["total"] == total, "contraseña correcta pero dice que no: no borra")
    Msg.texto, Msg.respuesta = "1234", True
    b.borrar_historial_ciclos()
    check(b.db.resumen_ciclos()["total"] == 0, "con la contraseña correcta se borra el historial")
    check(b.db.ultimo_registro_esp(777) == 6, "los ciclos borrados no vuelven a bajar del ESP32")
    Msg.texto = None
    b._cerrar()

    print()
    if fallos:
        print(f"{len(fallos)} FALLOS")
        return 1
    print("INTEGRACIÓN: TODAS LAS PRUEBAS OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
