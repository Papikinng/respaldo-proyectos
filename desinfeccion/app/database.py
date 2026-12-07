"""Base de datos SQLite: lecturas de temperatura, ciclos, horas de focos, mantenimientos y acceso."""

import calendar
import csv
import hashlib
import hmac
import os
import sqlite3
from datetime import datetime, timedelta

FMT = "%Y-%m-%d %H:%M:%S"

DEFAULTS = {
    "intervalo_horas": "1000",    # mantenimiento cada N horas de focos encendidos...
    "intervalo_meses": "6",       # ...o cada N meses, lo que ocurra primero
    "horas_totales_s": "0",       # segundos acumulados con los focos encendidos (lo reporta el ESP32)
    "horas_ref": "0",             # horas del equipo en el último mantenimiento
    "fecha_ref": None,            # fecha del último mantenimiento (o puesta en servicio)
    "temp_base": "23.0",
    "usar_base": "1",
    "guardar_cada_s": "10",       # cada cuántos segundos se guarda una lectura
    "esp_host": "USB",            # USB (cable, busca el puerto solo), un puerto (COM5) o la IP 192.168.4.1
    "esp_port": "5000",
    "esp_equipo": "0",            # id del ESP32 cuyo registro de ciclos se descarga (0 = aún ninguno)
    "esp_ultimo": "0",            # último número de ciclo que informó ese ESP32
}


# ---------------- exportación CSV ----------------
CABECERA_CSV = [
    "Fecha",
    "Hora",
    "Temperatura (°C)",
    "Temperatura sin calibrar (°C)",
    "Uso de focos (horas)",
    "Estado del equipo",
    "Focos",
    "Puerta",
    "Alarma",
]
ESTADOS_CSV = {
    0: "Listo (sin ciclo)",
    1: "Ciclo en curso",
    2: "Ciclo en pausa: puerta abierta",
    3: "Ciclo en pausa: esperando decisión",
    4: "Ciclo en pausa: alarma",
}
ALARMAS_CSV = {0: "Ninguna", 1: "Sobrecalentamiento", 2: "Falla del sensor"}

# ---------------- registro de ciclos del ESP32 ----------------
SIN_FECHA = "Sin fecha"
RESULTADOS_ESP = {1: "Completado", 2: "Detenido", 3: "Interrumpido"}
ORIGENES_ESP = {1: "PC (USB)", 2: "PC (WiFi)", 3: "Celular"}


def _fecha_local(epoch):
    """El ESP32 guarda la hora LOCAL como segundos desde 1970: se convierte sin zona horaria."""
    return (datetime(1970, 1, 1) + timedelta(seconds=int(epoch))).strftime(FMT)


def epoch_local(ahora=None):
    """Hora local actual como segundos desde 1970 (lo que se manda al ESP32 con TIME:)."""
    ahora = ahora or datetime.now()
    return int((ahora - datetime(1970, 1, 1)).total_seconds())


def _num(valor, decimales):
    """Número con coma decimal (como lo espera Excel en español); vacío si no hay dato."""
    if valor is None:
        return ""
    return f"{valor:.{decimales}f}".replace(".", ",")


def fila_csv(f):
    """Convierte una fila de 'lecturas' en una fila legible del CSV."""
    ts = datetime.strptime(f["ts"], FMT)
    estado, puerta, alarma = f["estado"], f["puerta"], f["alarma"]
    sin_dato = estado is None   # lecturas guardadas antes de registrar el estado
    return [
        ts.strftime("%d/%m/%Y"),
        ts.strftime("%H:%M:%S"),
        _num(f["temp"], 1),
        _num(f["temp_real"], 1),
        _num(f["horas"], 2),
        "" if sin_dato else ESTADOS_CSV.get(estado, f"Desconocido ({estado})"),
        "" if sin_dato else ("Encendidos" if estado == 1 and not puerta and not alarma else "Apagados"),
        "" if puerta is None else ("Abierta" if puerta else "Cerrada"),
        "" if alarma is None else ALARMAS_CSV.get(alarma, f"Desconocida ({alarma})"),
    ]


USUARIO_DEFECTO = "admin"
CLAVE_DEFECTO = "1234"


def _hash_clave(clave, salt):
    return hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), salt, 200_000).hex()


def add_months(fecha, meses):
    """Suma meses a una fecha respetando el último día del mes."""
    y = fecha.year + (fecha.month - 1 + meses) // 12
    m = (fecha.month - 1 + meses) % 12 + 1
    dia = min(fecha.day, calendar.monthrange(y, m)[1])
    return fecha.replace(year=y, month=m, day=dia)


class Database:
    def __init__(self, ruta="equipo.db"):
        self.ruta = ruta
        self.con = sqlite3.connect(ruta)
        self.con.row_factory = sqlite3.Row
        self._crear_tablas()

    def _crear_tablas(self):
        c = self.con
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS config (
                clave TEXT PRIMARY KEY,
                valor TEXT
            );
            CREATE TABLE IF NOT EXISTS lecturas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                temp REAL,
                temp_real REAL,
                horas REAL
            );
            CREATE INDEX IF NOT EXISTS idx_lecturas_ts ON lecturas(ts);
            CREATE TABLE IF NOT EXISTS mantenimientos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                horas_equipo REAL NOT NULL,
                tipo TEXT,
                notas TEXT
            );
            CREATE TABLE IF NOT EXISTS ciclos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                inicio TEXT NOT NULL,
                fin TEXT,
                minutos INTEGER NOT NULL,
                segundos INTEGER NOT NULL DEFAULT 0,
                aperturas INTEGER NOT NULL DEFAULT 0,
                resultado TEXT NOT NULL
            );
            """
        )
        ahora = datetime.now().strftime(FMT)

        # Migración: estado del equipo en cada lectura (las lecturas antiguas quedan sin estado)
        columnas = {f["name"] for f in c.execute("PRAGMA table_info(lecturas)")}
        for col in ("estado", "puerta", "alarma"):
            if col not in columnas:
                c.execute(f"ALTER TABLE lecturas ADD COLUMN {col} INTEGER")

        # Migración: antes las horas contaban el tiempo con el equipo energizado; ahora cuentan
        # solo el tiempo con los focos encendidos. Se reinicia el contador una única vez.
        existia = c.execute("SELECT 1 FROM config WHERE clave = 'horas_totales_s'").fetchone()
        migrado = c.execute("SELECT 1 FROM config WHERE clave = 'horas_focos'").fetchone()
        if existia and not migrado:
            c.execute("UPDATE config SET valor = '0' WHERE clave IN ('horas_totales_s', 'horas_ref')")
            c.execute("INSERT OR REPLACE INTO config(clave, valor) VALUES ('fecha_ref', ?)", (ahora,))
        c.execute("INSERT OR IGNORE INTO config(clave, valor) VALUES ('horas_focos', '1')")

        for clave, valor in DEFAULTS.items():
            if valor is None:
                valor = ahora
            c.execute("INSERT OR IGNORE INTO config(clave, valor) VALUES (?, ?)", (clave, valor))

        # Migración: ciclos que vienen del registro del ESP32 (también los iniciados desde el celular)
        cols = {f["name"] for f in c.execute("PRAGMA table_info(ciclos)")}
        for col, tipo in (("esp_equipo", "INTEGER"), ("esp_n", "INTEGER"), ("origen", "TEXT"),
                          ("temp_max", "REAL"), ("alarma", "TEXT")):
            if col not in cols:
                c.execute(f"ALTER TABLE ciclos ADD COLUMN {col} {tipo}")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS ciclos_esp ON ciclos(esp_equipo, esp_n)")

        # Ciclos que quedaron "en curso" porque se cerró la app: se marcan como interrumpidos
        c.execute("UPDATE ciclos SET resultado = 'Interrumpido', fin = ? WHERE resultado = 'En curso'", (ahora,))
        c.commit()

        if not c.execute("SELECT 1 FROM config WHERE clave = 'usuario'").fetchone():
            self.establecer_credenciales(USUARIO_DEFECTO, CLAVE_DEFECTO, por_defecto=True)

    # ---------------- acceso a opciones avanzadas ----------------
    def establecer_credenciales(self, usuario, clave, por_defecto=False):
        salt = os.urandom(16)
        self.set("usuario", usuario.strip())
        self.set("clave_salt", salt.hex())
        self.set("clave_hash", _hash_clave(clave, salt))
        self.set("clave_defecto", 1 if por_defecto else 0)

    def verificar_credenciales(self, usuario, clave):
        salt = bytes.fromhex(self.get("clave_salt"))
        ok_usuario = hmac.compare_digest(usuario.strip().encode("utf-8"), self.get("usuario").encode("utf-8"))
        ok_clave = hmac.compare_digest(_hash_clave(clave, salt), self.get("clave_hash"))
        return ok_usuario and ok_clave

    def credenciales_por_defecto(self):
        return self.get("clave_defecto", int) == 1

    # ---------------- ciclos de desinfección ----------------
    def iniciar_ciclo(self, minutos):
        cur = self.con.execute(
            "INSERT INTO ciclos(inicio, minutos, segundos, aperturas, resultado) VALUES (?, ?, 0, 0, 'En curso')",
            (datetime.now().strftime(FMT), int(minutos)),
        )
        self.con.commit()
        return cur.lastrowid

    def cerrar_ciclo(self, ciclo_id, segundos, aperturas, resultado):
        self.con.execute(
            "UPDATE ciclos SET fin = ?, segundos = ?, aperturas = ?, resultado = ? WHERE id = ?",
            (datetime.now().strftime(FMT), int(segundos), int(aperturas), resultado, ciclo_id),
        )
        self.con.commit()

    def listar_ciclos(self, limite=500):
        # Ordenados por fecha de inicio (los "sin fecha" al final de su tanda)
        return self.con.execute(
            "SELECT id, inicio, fin, minutos, segundos, aperturas, resultado, origen, temp_max, alarma "
            "FROM ciclos ORDER BY CASE WHEN inicio = ? THEN 1 ELSE 0 END, inicio DESC, id DESC LIMIT ?",
            (SIN_FECHA, limite),
        ).fetchall()

    # ---------------- registro de ciclos del ESP32 ----------------
    def ultimo_registro_esp(self, equipo):
        """Último número de ciclo del ESP32 `equipo` que ya está en la base (o que se borró a propósito)."""
        f = self.con.execute("SELECT MAX(esp_n) m FROM ciclos WHERE esp_equipo = ?", (int(equipo),)).fetchone()
        borrado = self.get(f"esp_borrado_{int(equipo)}", int) if self.get(f"esp_borrado_{int(equipo)}") != "None" else 0
        return max(int(f["m"] or 0), borrado)

    def borrar_ciclos(self):
        """Borra todo el historial de ciclos. Para que no vuelvan a bajar del registro del ESP32,
        se recuerda hasta qué número de ciclo se borró."""
        equipo = self.get("esp_equipo", int)
        if equipo:
            hasta = max(self.ultimo_registro_esp(equipo), self.get("esp_ultimo", int))
            self.set(f"esp_borrado_{equipo}", hasta)
        self.con.execute("DELETE FROM ciclos")
        self.con.commit()

    def importar_ciclo_esp(self, equipo, d):
        """Guarda un ciclo del registro del ESP32. Si ya estaba (mismo equipo y número), lo actualiza."""
        def fecha(epoch):
            return _fecha_local(epoch) if epoch else None
        inicio = fecha(d["inicio"]) or SIN_FECHA
        fin = fecha(d["fin"])
        self.con.execute(
            "INSERT INTO ciclos(inicio, fin, minutos, segundos, aperturas, resultado, esp_equipo, esp_n, origen, temp_max, alarma) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(esp_equipo, esp_n) DO UPDATE SET inicio = excluded.inicio, fin = excluded.fin, "
            "minutos = excluded.minutos, segundos = excluded.segundos, aperturas = excluded.aperturas, "
            "resultado = excluded.resultado, origen = excluded.origen, temp_max = excluded.temp_max, alarma = excluded.alarma",
            (
                inicio,
                fin,
                int(d["minutos"]),
                int(d["segundos"]),
                int(d["aperturas"]),
                RESULTADOS_ESP.get(d["resultado"], f"Desconocido ({d['resultado']})"),
                int(equipo),
                int(d["n"]),
                ORIGENES_ESP.get(d["origen"], "—"),
                d["temp_max"],
                ALARMAS_CSV.get(d["alarma"], "Ninguna"),
            ),
        )
        self.con.commit()

    def resumen_ciclos(self):
        f = self.con.execute(
            "SELECT COUNT(*) n, COALESCE(SUM(segundos), 0) s, "
            "COALESCE(SUM(CASE WHEN resultado = 'Completado' THEN 1 ELSE 0 END), 0) ok FROM ciclos"
        ).fetchone()
        return {"total": f["n"], "completados": f["ok"], "segundos": f["s"]}

    def cerrar(self):
        self.con.close()

    # ---------------- configuración ----------------
    def get(self, clave, tipo=str):
        fila = self.con.execute("SELECT valor FROM config WHERE clave = ?", (clave,)).fetchone()
        valor = fila["valor"] if fila else DEFAULTS.get(clave)
        return tipo(valor)

    def set(self, clave, valor):
        self.con.execute("INSERT OR REPLACE INTO config(clave, valor) VALUES (?, ?)", (clave, str(valor)))
        self.con.commit()

    # ---------------- horas de uso ----------------
    def guardar_horas_s(self, segundos):
        self.set("horas_totales_s", int(segundos))

    def horas_totales(self):
        return self.get("horas_totales_s", float) / 3600.0

    # ---------------- lecturas ----------------
    def insertar_lectura(self, temp, real, horas, estado=None, puerta=None, alarma=None):
        """Guarda una lectura. estado: 0 listo, 1 ciclo, 2 puerta abierta, 3 en espera, 4 alarma."""
        self.con.execute(
            "INSERT INTO lecturas(ts, temp, temp_real, horas, estado, puerta, alarma) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                datetime.now().strftime(FMT),
                temp,
                real,
                horas,
                estado,
                None if puerta is None else int(bool(puerta)),
                alarma,
            ),
        )
        self.con.commit()

    def lecturas_recientes(self, n=150):
        filas = self.con.execute(
            "SELECT ts, temp FROM lecturas ORDER BY id DESC LIMIT ?", (n,)
        ).fetchall()
        return [(datetime.strptime(f["ts"], FMT), f["temp"]) for f in reversed(filas)]

    def estadisticas(self, horas=24):
        desde = (datetime.now() - timedelta(hours=horas)).strftime(FMT)
        f = self.con.execute(
            "SELECT MIN(temp) mn, MAX(temp) mx, AVG(temp) av, COUNT(*) n FROM lecturas WHERE ts >= ?",
            (desde,),
        ).fetchone()
        if not f or f["n"] == 0:
            return None
        return {"min": f["mn"], "max": f["mx"], "prom": f["av"], "n": f["n"]}

    def total_lecturas(self):
        return self.con.execute("SELECT COUNT(*) FROM lecturas").fetchone()[0]

    def purgar_lecturas(self, dias=30):
        limite = (datetime.now() - timedelta(days=dias)).strftime(FMT)
        cur = self.con.execute("DELETE FROM lecturas WHERE ts < ?", (limite,))
        self.con.commit()
        return cur.rowcount

    def exportar_csv(self, ruta):
        """Exporta las lecturas en un formato que Excel en español abre bien:
        separador ';', coma decimal, fecha y hora en columnas separadas y textos claros."""
        n = 0
        with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(CABECERA_CSV)
            for fila in self.con.execute(
                "SELECT ts, temp, temp_real, horas, estado, puerta, alarma FROM lecturas ORDER BY id"
            ):
                w.writerow(fila_csv(fila))
                n += 1
        return n

    # ---------------- mantenimiento ----------------
    def registrar_mantenimiento(self, horas_equipo, tipo, notas):
        """Guarda el mantenimiento y reinicia el ciclo (horas y fecha de referencia)."""
        ahora = datetime.now()
        self.con.execute(
            "INSERT INTO mantenimientos(fecha, horas_equipo, tipo, notas) VALUES (?, ?, ?, ?)",
            (ahora.strftime(FMT), float(horas_equipo), tipo, notas),
        )
        self.con.commit()
        self.set("fecha_ref", ahora.strftime(FMT))
        self.set("horas_ref", float(horas_equipo))

    def listar_mantenimientos(self):
        return self.con.execute(
            "SELECT id, fecha, horas_equipo, tipo, notas FROM mantenimientos ORDER BY id DESC"
        ).fetchall()

    def estado_mantenimiento(self, horas_totales, ahora=None):
        """Calcula cuánto falta para el próximo mantenimiento (por horas y por fecha)."""
        ahora = ahora or datetime.now()
        ih = max(1.0, self.get("intervalo_horas", float))
        im = max(1, self.get("intervalo_meses", int))
        horas_ref = self.get("horas_ref", float)
        fecha_ref = datetime.strptime(self.get("fecha_ref"), FMT)

        usadas = max(0.0, horas_totales - horas_ref)
        horas_rest = ih - usadas
        pct_horas = usadas / ih

        prox_fecha = add_months(fecha_ref, im)
        ciclo = (prox_fecha - fecha_ref).total_seconds()
        pct_tiempo = (ahora - fecha_ref).total_seconds() / ciclo
        dias_rest = (prox_fecha - ahora).total_seconds() / 86400.0

        vencido_h = horas_rest <= 0
        vencido_t = dias_rest <= 0
        proximo = pct_horas >= 0.9 or pct_tiempo >= 0.9

        if vencido_h or vencido_t:
            estado, nivel = "VENCIDO", "bad"
            motivos = []
            if vencido_h:
                motivos.append(f"los focos superaron las {ih:.0f} h de uso")
            if vencido_t:
                motivos.append(f"pasaron {im} meses desde el último mantenimiento")
            motivo = "Mantenimiento vencido: " + " y ".join(motivos) + "."
        elif proximo:
            estado, nivel = "PRÓXIMO", "warn"
            motivo = f"Faltan {horas_rest:.0f} h de focos o {max(0, int(dias_rest))} días para el mantenimiento."
        else:
            estado, nivel = "AL DÍA", "ok"
            motivo = f"Faltan {horas_rest:.0f} h de focos o {int(dias_rest)} días, lo que ocurra primero."

        return {
            "estado": estado,
            "nivel": nivel,
            "motivo": motivo,
            "horas_ref": horas_ref,
            "horas_usadas": usadas,
            "intervalo_horas": ih,
            "horas_restantes": horas_rest,
            "pct_horas": pct_horas,
            "fecha_ref": fecha_ref,
            "proxima_fecha": prox_fecha,
            "intervalo_meses": im,
            "dias_restantes": dias_rest,
            "dias_ciclo": (prox_fecha - fecha_ref).days,
            "dias_transcurridos": max(0, (ahora - fecha_ref).days),
            "pct_tiempo": pct_tiempo,
            "proximas_horas": horas_ref + ih,
        }
