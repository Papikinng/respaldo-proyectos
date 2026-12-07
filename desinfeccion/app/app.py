"""Equipo de desinfección: control de ciclos + opciones avanzadas (CustomTkinter).

Ejecutar:  python app.py
"""

import os
import queue
import threading
import re
import time
import tkinter as tk
from collections import deque
from datetime import datetime
from tkinter import filedialog, messagebox, simpledialog, ttk

import customtkinter as ctk
import matplotlib.dates as mdates
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from database import FMT, Database, epoch_local
from link import ACTIVOS, AL_CALOR, AL_NINGUNA, AL_SENSOR, E_ALARMA, E_CICLO, E_ESPERA, E_LISTO, E_PUERTA, WIFI_SSID, crear_enlace, es_ip

# La base de datos queda junto a app.py, sin importar desde qué carpeta se ejecute
DB_REAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "equipo.db")

C = dict(
    bg="#0a0e14",
    side="#0d131a",
    card="#121923",
    card2="#19222e",
    line="#232f3e",
    text="#e9eef5",
    muted="#8a97a9",
    accent="#22d3ee",
    accent_hover="#0fb6d1",
    accent_dim="#0f3a45",
    ok="#34d399",
    ok_hover="#22b382",
    ok_dim="#10382d",
    warn="#fbbf24",
    warn_dim="#3d3110",
    bad="#f87171",
    bad_hover="#dc5a5a",
    bad_dim="#3d1b20",
    dark="#08121a",
)

FUENTE = "Segoe UI"


def fuente(tam, peso="normal"):
    return ctk.CTkFont(family=FUENTE, size=tam, weight=peso)


MENSAJES_ERR = {
    "ERR,DOOR": "No se puede iniciar: la puerta está abierta.",
    "ERR,BUSY": "Ya hay un ciclo en curso.",
    "ERR,STATE": "Ahora no se puede continuar el ciclo (cierra la puerta primero).",
    "ERR,ARG": "La duración debe estar entre 1 y 120 minutos.",
    "ERR,ALARM": "No se puede: hay una alarma de temperatura activa. Espera a que se normalice.",
}


class Sonido:
    """Alarmas sonoras por el parlante de la PC (en un hilo, para no congelar la ventana).

    - puerta(): aviso de 2 s cuando se abre la puerta con un ciclo activo.
    - alarma(True/False): pitido intermitente mientras haya sobrecalentamiento o falla del sensor.
    """

    def __init__(self, campana):
        self._campana = campana            # respaldo si no hay winsound (Linux/Mac): self.bell()
        self._puerta_hasta = 0.0
        self._alarma = False
        self._ev = threading.Event()
        self._vivo = True
        try:
            import winsound

            self._beep = winsound.Beep
        except ImportError:
            self._beep = None
        threading.Thread(target=self._run, daemon=True).start()

    def puerta(self):
        self._puerta_hasta = time.time() + 2.0
        self._ev.set()

    def alarma(self, activa):
        if activa != self._alarma:
            self._alarma = activa
            self._ev.set()

    def parar(self):
        self._vivo = False
        self._alarma = False
        self._puerta_hasta = 0.0
        self._ev.set()

    def _tono(self, frecuencia, ms):
        if self._beep:
            try:
                self._beep(frecuencia, ms)
                return
            except RuntimeError:
                pass
        try:
            self._campana()
        except Exception:
            pass
        time.sleep(ms / 1000.0)

    def _run(self):
        while self._vivo:
            if time.time() < self._puerta_hasta:
                # 2 s: cuatro pitidos de 300 ms
                for _ in range(4):
                    self._tono(1000, 300)
                    time.sleep(0.2)
                self._puerta_hasta = 0.0
            elif self._alarma:
                self._tono(1400, 250)
                time.sleep(0.1)
                self._tono(1000, 250)
                self._ev.wait(0.4)
                self._ev.clear()
            else:
                self._ev.wait(1.0)
                self._ev.clear()

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


def crear_card(parent, titulo):
    f = ctk.CTkFrame(parent, fg_color=C["card"], corner_radius=14, border_width=1, border_color=C["line"])
    ctk.CTkLabel(f, text=titulo.upper(), font=fuente(11, "bold"), text_color=C["muted"]).pack(
        anchor="w", padx=20, pady=(16, 0)
    )
    return f


def color_pct(p):
    return C["ok"] if p < 0.9 else (C["warn"] if p < 1.0 else C["bad"])


def mmss(segundos):
    segundos = max(0, int(segundos))
    return f"{segundos // 60:02d}:{segundos % 60:02d}"


class GraficoTemp(ctk.CTkFrame):
    """Gráfico de temperatura en tiempo real."""

    def __init__(self, master, max_puntos=150):
        super().__init__(master, fg_color=C["card"], corner_radius=14, border_width=1, border_color=C["line"])
        self.xs = deque(maxlen=max_puntos)
        self.ys = deque(maxlen=max_puntos)
        self._relleno = None

        ctk.CTkLabel(self, text="TEMPERATURA EN TIEMPO REAL", font=fuente(11, "bold"), text_color=C["muted"]).pack(
            anchor="w", padx=20, pady=(16, 0)
        )

        self.fig = Figure(figsize=(6, 2.6), dpi=100, facecolor=C["card"])
        self.ax = self.fig.add_subplot(111)
        self.ax.set_facecolor(C["card"])
        self.ax.grid(True, axis="y", color=C["line"], linewidth=0.8)
        self.ax.grid(False, axis="x")
        self.ax.set_axisbelow(True)
        for lado in ("top", "right", "left"):
            self.ax.spines[lado].set_visible(False)
        self.ax.spines["bottom"].set_color(C["line"])
        self.ax.tick_params(colors=C["muted"], labelsize=8, length=0, pad=6)
        self.ax.set_ylabel("°C", color=C["muted"], fontsize=9)
        self.ax.xaxis_date()
        self.ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=6))
        self.ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M:%S"))
        (self.linea,) = self.ax.plot([], [], color=C["accent"], linewidth=2.2, solid_capstyle="round")
        (self.punto,) = self.ax.plot(
            [], [], marker="o", markersize=7, color=C["accent"], markeredgecolor=C["card"], markeredgewidth=2, linestyle=""
        )
        self.fig.subplots_adjust(left=0.07, right=0.975, top=0.95, bottom=0.17)

        self.canvas = FigureCanvasTkAgg(self.fig, master=self)
        self.canvas.get_tk_widget().configure(bg=C["card"], highlightthickness=0)
        self.canvas.get_tk_widget().pack(fill="both", expand=True, padx=12, pady=(2, 12))

    def limpiar(self):
        self.xs.clear()
        self.ys.clear()
        self._dibujar()

    def cargar(self, puntos):
        for ts, v in puntos:
            self.xs.append(mdates.date2num(ts))
            self.ys.append(v)
        self._dibujar()

    def agregar(self, ts, valor):
        self.xs.append(mdates.date2num(ts))
        self.ys.append(valor)
        self._dibujar()

    def _dibujar(self):
        if self._relleno is not None:
            self._relleno.remove()
            self._relleno = None
        if not self.ys:
            self.linea.set_data([], [])
            self.punto.set_data([], [])
            self.canvas.draw_idle()
            return
        xs, ys = list(self.xs), list(self.ys)
        self.linea.set_data(xs, ys)
        self.punto.set_data([xs[-1]], [ys[-1]])
        lo, hi = min(ys), max(ys)
        pad = max(0.5, (hi - lo) * 0.25)
        self.ax.set_ylim(lo - pad, hi + pad)
        if len(xs) > 1 and xs[0] != xs[-1]:
            self.ax.set_xlim(xs[0], xs[-1])
        self._relleno = self.ax.fill_between(xs, ys, lo - pad, color=C["accent"], alpha=0.10, linewidth=0)
        self.canvas.draw_idle()


class LoginDialog(ctk.CTkToplevel):
    """Ventana de usuario y contraseña para entrar a las opciones avanzadas."""

    def __init__(self, master, verificar, al_entrar):
        super().__init__(master)
        self.verificar = verificar
        self.al_entrar = al_entrar
        self.title("Opciones avanzadas")
        self.geometry("400x470")
        self.resizable(False, False)
        self.configure(fg_color=C["card"])
        self.transient(master)
        self._centrar(master)

        ctk.CTkLabel(
            self, text="🔒", width=60, height=60, corner_radius=30, fg_color=C["accent_dim"], font=fuente(24)
        ).pack(pady=(30, 0))
        ctk.CTkLabel(self, text="Opciones avanzadas", font=fuente(22, "bold"), text_color=C["text"]).pack(pady=(14, 2))
        ctk.CTkLabel(self, text="Ingresa tus credenciales para continuar", font=fuente(13), text_color=C["muted"]).pack()

        self.ent_user = ctk.CTkEntry(
            self,
            placeholder_text="Usuario",
            width=300,
            height=44,
            corner_radius=10,
            fg_color=C["card2"],
            border_width=1,
            border_color=C["line"],
            font=fuente(14),
        )
        self.ent_user.pack(pady=(26, 10))
        self.ent_pass = ctk.CTkEntry(
            self,
            placeholder_text="Contraseña",
            show="•",
            width=300,
            height=44,
            corner_radius=10,
            fg_color=C["card2"],
            border_width=1,
            border_color=C["line"],
            font=fuente(14),
        )
        self.ent_pass.pack()
        self.lbl_err = ctk.CTkLabel(self, text="", text_color=C["bad"], wraplength=300, height=40, font=fuente(12))
        self.lbl_err.pack(pady=(4, 0))
        ctk.CTkButton(
            self,
            text="Ingresar",
            width=300,
            height=44,
            corner_radius=10,
            fg_color=C["accent"],
            hover_color=C["accent_hover"],
            text_color=C["dark"],
            font=fuente(14, "bold"),
            command=self._enviar,
        ).pack(pady=(2, 8))
        ctk.CTkButton(
            self,
            text="Cancelar",
            width=300,
            height=36,
            corner_radius=10,
            fg_color="transparent",
            hover_color=C["card2"],
            text_color=C["muted"],
            font=fuente(13),
            command=self.destroy,
        ).pack()

        self.bind("<Return>", lambda e: self._enviar())
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(200, self._tomar_foco)

    def _centrar(self, master):
        """Abre la ventana centrada sobre la principal."""
        try:
            x = master.winfo_rootx() + (master.winfo_width() - 400) // 2
            y = master.winfo_rooty() + (master.winfo_height() - 470) // 2
            self.geometry(f"400x470+{max(0, x)}+{max(0, y)}")
        except tk.TclError:
            pass

    def _tomar_foco(self):
        try:
            self.lift()
            self.grab_set()
            self.ent_user.focus()
        except tk.TclError:
            pass

    def _enviar(self):
        ok, msg = self.verificar(self.ent_user.get(), self.ent_pass.get())
        if ok:
            self.destroy()
            self.al_entrar()
        else:
            self.lbl_err.configure(text=msg)
            self.ent_pass.delete(0, "end")


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Equipo de desinfección · Control")
        self.geometry("1220x760")
        self.minsize(1000, 660)
        self.configure(fg_color=C["bg"])

        self.link = None
        self.enlace_ok = False             # hay conexión TCP viva con el ESP32
        self._hubo_corte = False           # se perdió el enlace durante un ciclo
        self.db = Database(DB_REAL)
        self.db_real = self.db             # (mismo objeto: datos reales y credenciales)
        self.seg_actual = None             # segundos con los focos encendidos
        self.avanzado = False
        self._intentos = 0
        self._bloqueo_hasta = 0.0

        # Estado del equipo (lo reporta el ESP32)
        self.estado = None
        self.puerta_abierta = False
        self.restante = 0
        self.duracion = 0
        self.ciclo_min = 0
        self.ciclo_id = None
        self.ciclo_aperturas = 0
        self.alarma = AL_NINGUNA
        self.silenciada = False
        self.sonido = Sonido(self.bell)
        # Registro de ciclos del ESP32: None = aún no se sabe, True = el firmware lo tiene,
        # False = firmware antiguo (entonces la PC registra los ciclos que ve, como antes)
        self.esp_registro = None
        self._registro_buffer = []
        self._registro_pedido_t = 0.0

        self._handshake_hecho = False
        self._alerta_enviada = None
        self._ultimo_guardado = datetime.min
        self._t_ultimo_dato = None
        self._aviso_sin_datos = False
        self._temps = deque(maxlen=8)
        self._vivo = True

        self._estilo_tabla()
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._crear_topbar()
        self._crear_cuerpo()

        self._abrir_db()
        self._mostrar("control")

        self.protocol("WM_DELETE_WINDOW", self._cerrar)
        self.after(50, self._maximizar)
        self.after(100, self._poll)
        self.after(10000, self._tick_stats)
        self.after(600, self._conectar)    # se enlaza solo con el ESP32 al abrir la app

    def _maximizar(self):
        """Abre la ventana ocupando la pantalla (si el sistema lo permite)."""
        try:
            self.state("zoomed")
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ estilo
    def _estilo_tabla(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure(
            "Treeview",
            background=C["card"],
            fieldbackground=C["card"],
            foreground=C["text"],
            rowheight=38,
            borderwidth=0,
            relief="flat",
            font=(FUENTE, 10),
        )
        st.configure(
            "Treeview.Heading",
            background=C["card2"],
            foreground=C["muted"],
            relief="flat",
            borderwidth=0,
            padding=(10, 9),
            font=(FUENTE, 10, "bold"),
        )
        st.map("Treeview", background=[("selected", C["accent_dim"])], foreground=[("selected", C["text"])])
        st.map("Treeview.Heading", background=[("active", C["card2"])])

    def _preparar_tabla(self, tabla):
        """Filas alternas y colores por resultado."""
        tabla.tag_configure("par", background=C["card"])
        tabla.tag_configure("impar", background="#151d28")
        tabla.tag_configure("ok", foreground=C["ok"])
        tabla.tag_configure("aviso", foreground=C["warn"])
        tabla.tag_configure("apagado", foreground=C["muted"])

    def _btn(self, b, activo, color, hover, txt=None):
        """Muestra un botón habilitado (con color) o deshabilitado (apagado)."""
        if activo:
            b.configure(state="normal", fg_color=color, hover_color=hover, text_color=txt or C["dark"])
        else:
            b.configure(
                state="disabled",
                fg_color=C["card2"],
                hover_color=C["card2"],
                text_color=C["muted"],
                text_color_disabled="#586578",
            )

    # ------------------------------------------------------------------ barra superior
    def _crear_topbar(self):
        tb = ctk.CTkFrame(self, height=68, corner_radius=0, fg_color=C["side"])
        tb.grid(row=0, column=0, sticky="ew")
        tb.pack_propagate(False)
        ctk.CTkFrame(tb, height=1, corner_radius=0, fg_color=C["line"]).pack(side="bottom", fill="x")

        izq = ctk.CTkFrame(tb, fg_color="transparent")
        izq.pack(side="left", padx=(24, 0))
        ctk.CTkLabel(
            izq,
            text="UV",
            width=42,
            height=42,
            corner_radius=12,
            fg_color=C["accent_dim"],
            text_color=C["accent"],
            font=fuente(15, "bold"),
        ).pack(side="left", pady=12)
        tit = ctk.CTkFrame(izq, fg_color="transparent")
        tit.pack(side="left", padx=(14, 0))
        ctk.CTkLabel(tit, text="Equipo de desinfección", font=fuente(17, "bold"), text_color=C["text"]).pack(
            anchor="w", pady=(12, 0)
        )
        ctk.CTkLabel(tit, text=f"PC por cable USB · celular por WiFi «{WIFI_SSID}»", font=fuente(11), text_color=C["muted"]).pack(
            anchor="w"
        )

        der = ctk.CTkFrame(tb, fg_color="transparent")
        der.pack(side="right", padx=(0, 22))
        self.btn_conectar = ctk.CTkButton(
            der,
            text="Conectar",
            width=130,
            height=38,
            corner_radius=10,
            fg_color=C["accent"],
            hover_color=C["accent_hover"],
            text_color=C["dark"],
            font=fuente(13, "bold"),
            command=self.alternar_conexion,
        )
        self.btn_conectar.pack(side="right", pady=14)
        self.btn_avanzado = ctk.CTkButton(
            der,
            text="Opciones avanzadas",
            width=160,
            height=38,
            corner_radius=10,
            fg_color="transparent",
            border_width=1,
            border_color=C["line"],
            hover_color=C["card2"],
            text_color=C["text"],
            font=fuente(13),
            command=self._abrir_avanzado,
        )
        self.btn_avanzado.pack(side="right", padx=(0, 10), pady=14)

        pill = ctk.CTkFrame(der, fg_color=C["card"], corner_radius=19, border_width=1, border_color=C["line"], height=38)
        pill.pack(side="right", padx=(0, 14), pady=14)
        self.dot = ctk.CTkLabel(pill, text="●", text_color=C["muted"], font=fuente(12))
        self.dot.pack(side="left", padx=(14, 0))
        self.lbl_conexion = ctk.CTkLabel(
            pill, text="Desconectado", text_color=C["muted"], width=210, anchor="w", wraplength=210, justify="left", font=fuente(12)
        )
        self.lbl_conexion.pack(side="left", padx=(6, 14), pady=5)

    # --------------------------------------------------------------- cuerpo
    def _crear_cuerpo(self):
        cuerpo = ctk.CTkFrame(self, fg_color="transparent")
        cuerpo.grid(row=1, column=0, sticky="nsew")
        cuerpo.columnconfigure(1, weight=1)
        cuerpo.rowconfigure(0, weight=1)

        self._crear_sidebar(cuerpo)  # se muestra solo dentro de opciones avanzadas

        cont = ctk.CTkFrame(cuerpo, fg_color="transparent")
        cont.grid(row=0, column=1, sticky="nsew", padx=24, pady=(16, 8))
        cont.columnconfigure(0, weight=1)
        cont.rowconfigure(0, weight=1)
        self.paginas = {}
        for clave in ("control", "panel", "ciclos", "mant", "ajustes"):
            p = ctk.CTkFrame(cont, fg_color="transparent")
            p.grid(row=0, column=0, sticky="nsew")
            self.paginas[clave] = p
        self._crear_control(self.paginas["control"])
        self._crear_panel(self.paginas["panel"])
        self._crear_ciclos(self.paginas["ciclos"])
        self._crear_mant(self.paginas["mant"])
        self._crear_ajustes(self.paginas["ajustes"])

        # Barra de estado inferior (avisos y mensajes)
        barra = ctk.CTkFrame(self, height=40, corner_radius=0, fg_color=C["side"])
        barra.grid(row=2, column=0, sticky="ew")
        barra.pack_propagate(False)
        ctk.CTkFrame(barra, height=1, corner_radius=0, fg_color=C["line"]).pack(side="top", fill="x")
        self.lbl_msg = ctk.CTkLabel(barra, text="", text_color=C["muted"], anchor="w", font=fuente(12))
        self.lbl_msg.pack(fill="both", expand=True, padx=24)

    def _crear_sidebar(self, parent):
        sb = ctk.CTkFrame(parent, width=232, corner_radius=0, fg_color=C["side"])
        sb.grid_propagate(False)
        self.sidebar = sb  # se coloca con grid() al entrar a opciones avanzadas

        ctk.CTkFrame(sb, width=1, corner_radius=0, fg_color=C["line"]).pack(side="right", fill="y")
        ctk.CTkLabel(sb, text="OPCIONES AVANZADAS", font=fuente(11, "bold"), text_color=C["muted"]).pack(
            anchor="w", padx=24, pady=(26, 12)
        )
        self.nav = {}
        for clave, texto in (
            ("panel", "Panel"),
            ("ciclos", "Ciclos"),
            ("mant", "Mantenimiento"),
            ("ajustes", "Ajustes"),
        ):
            b = ctk.CTkButton(
                sb,
                text=texto,
                anchor="w",
                height=42,
                corner_radius=10,
                fg_color="transparent",
                hover_color=C["card2"],
                text_color=C["muted"],
                font=fuente(14),
                command=lambda k=clave: self._mostrar(k),
            )
            b.pack(fill="x", padx=14, pady=2)
            self.nav[clave] = b

        ctk.CTkButton(
            sb,
            text="←  Volver al control",
            height=44,
            corner_radius=10,
            fg_color=C["card2"],
            hover_color=C["line"],
            text_color=C["text"],
            font=fuente(13, "bold"),
            command=self._salir_avanzado,
        ).pack(side="bottom", fill="x", padx=14, pady=20)

    def _mostrar(self, clave):
        self.paginas[clave].tkraise()
        for k, b in self.nav.items():
            if k == clave:
                b.configure(fg_color=C["accent_dim"], text_color=C["accent"], font=fuente(14, "bold"))
            else:
                b.configure(fg_color="transparent", text_color=C["muted"], font=fuente(14))

    def _msg(self, texto, nivel="muted"):
        self.lbl_msg.configure(text=f"●  {texto}" if texto else "", text_color=C[nivel])

    # ------------------------------------------------------------------ control (pantalla principal)
    def _crear_control(self, p):
        p.columnconfigure(0, weight=3, uniform="k")
        p.columnconfigure(1, weight=2, uniform="k")
        p.rowconfigure(1, weight=1)

        # Aviso grande de estado / puerta
        self.banner = ctk.CTkFrame(p, fg_color=C["card2"], corner_radius=14, border_width=2, border_color=C["line"], height=88)
        self.banner.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 14))
        self.banner.pack_propagate(False)
        self.lbl_banner_icono = ctk.CTkLabel(
            self.banner, text="○", width=50, height=50, corner_radius=25, fg_color=C["card"], text_color=C["muted"], font=fuente(24, "bold")
        )
        self.lbl_banner_icono.pack(side="left", padx=(24, 0))
        txt = ctk.CTkFrame(self.banner, fg_color="transparent")
        txt.pack(side="left", fill="y", padx=(20, 24))
        self.lbl_banner = ctk.CTkLabel(txt, text="SIN CONEXIÓN", font=fuente(26, "bold"), text_color=C["text"], anchor="w")
        self.lbl_banner.pack(anchor="w", pady=(18, 0))
        self.lbl_banner_sub = ctk.CTkLabel(txt, text="", font=fuente(14), text_color=C["muted"], anchor="w")
        self.lbl_banner_sub.pack(anchor="w", pady=(2, 0))
        self.btn_silenciar = ctk.CTkButton(
            self.banner,
            text="🔇  Silenciar alarma",
            height=48,
            corner_radius=12,
            fg_color=C["dark"],
            hover_color=C["card"],
            text_color=C["text"],
            font=fuente(15, "bold"),
            command=self.silenciar_alarma,
        )
        self._silenciar_visible = False

        # Cuenta regresiva
        c1 = crear_card(p, "Ciclo de desinfección")
        c1.grid(row=1, column=0, sticky="nsew", padx=(0, 8), pady=(0, 14))
        self.lbl_cuenta = ctk.CTkLabel(c1, text="--:--", font=fuente(84, "bold"), text_color=C["muted"])
        self.lbl_cuenta.pack(pady=(4, 0))
        self.lbl_cuenta_sub = ctk.CTkLabel(c1, text="Sin ciclo activo", text_color=C["muted"], font=fuente(14))
        self.lbl_cuenta_sub.pack()
        self.pb_ciclo = ctk.CTkProgressBar(c1, height=10, corner_radius=5, fg_color=C["card2"], progress_color=C["accent"])
        self.pb_ciclo.pack(fill="x", padx=28, pady=(12, 18))
        self.pb_ciclo.set(0)

        # Estado del equipo
        c2 = crear_card(p, "Estado del equipo")
        c2.grid(row=1, column=1, sticky="nsew", padx=(8, 0), pady=(0, 14))

        def fila_chip(texto, ultima=False):
            f = ctk.CTkFrame(c2, fg_color="transparent")
            f.pack(fill="x", padx=20, pady=(10, 0))
            ctk.CTkLabel(f, text=texto, text_color=C["text"], font=fuente(14)).pack(side="left")
            chip = ctk.CTkLabel(
                f,
                text="--",
                width=140,
                height=30,
                corner_radius=15,
                fg_color=C["card2"],
                text_color=C["muted"],
                font=fuente(12, "bold"),
            )
            chip.pack(side="right")
            return chip

        self.chip_puerta = fila_chip("Puerta")
        self.chip_focos = fila_chip("Focos")
        self.chip_mant_ctl = fila_chip("Mantenimiento")
        ctk.CTkFrame(c2, height=1, fg_color=C["line"]).pack(fill="x", padx=20, pady=(14, 0))
        ft = ctk.CTkFrame(c2, fg_color="transparent")
        ft.pack(fill="x", padx=20, pady=(14, 0))
        ctk.CTkLabel(ft, text="Temperatura", text_color=C["text"], font=fuente(14)).pack(side="left")
        self.lbl_temp_ctl = ctk.CTkLabel(ft, text="-- °C", text_color=C["accent"], font=fuente(22, "bold"))
        self.lbl_temp_ctl.pack(side="right")
        ctk.CTkFrame(c2, height=10, fg_color="transparent").pack()

        # Elegir ciclo
        c3 = crear_card(p, "Iniciar ciclo")
        c3.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 14))
        fila = ctk.CTkFrame(c3, fg_color="transparent")
        fila.pack(fill="x", padx=14, pady=(8, 12))
        self.btn_ciclo = {}
        for i, m in enumerate((10, 15, 20)):
            fila.columnconfigure(i, weight=1, uniform="b")
            b = ctk.CTkButton(
                fila,
                text=f"{m} min",
                height=58,
                corner_radius=12,
                font=fuente(24, "bold"),
                command=lambda m=m: self.iniciar_ciclo(m),
            )
            b.grid(row=0, column=i, sticky="ew", padx=6)
            self.btn_ciclo[m] = b

        ctk.CTkFrame(c3, height=1, fg_color=C["line"]).pack(fill="x", padx=20)
        otra = ctk.CTkFrame(c3, fg_color="transparent")
        otra.pack(fill="x", padx=20, pady=(12, 14))
        ctk.CTkLabel(otra, text="Otra duración (minutos, de 1 a 120)", text_color=C["muted"], font=fuente(14)).pack(
            side="left"
        )
        self.btn_ciclo_otro = ctk.CTkButton(
            otra,
            text="Iniciar",
            width=120,
            height=42,
            corner_radius=10,
            font=fuente(15, "bold"),
            command=self.iniciar_ciclo_personalizado,
        )
        self.btn_ciclo_otro.pack(side="right")
        self.ent_min = ctk.CTkEntry(
            otra,
            width=96,
            height=42,
            justify="center",
            corner_radius=10,
            fg_color=C["card2"],
            border_width=1,
            border_color=C["line"],
            font=fuente(16, "bold"),
        )
        self.ent_min.pack(side="right", padx=(0, 12))
        self.ent_min.insert(0, "30")
        self.ent_min.bind("<Return>", lambda e: self.iniciar_ciclo_personalizado())

        # Continuar / apagar
        c4 = crear_card(p, "Control del ciclo")
        c4.grid(row=3, column=0, columnspan=2, sticky="ew")
        fila = ctk.CTkFrame(c4, fg_color="transparent")
        fila.pack(fill="x", padx=14, pady=(8, 14))
        fila.columnconfigure(0, weight=1, uniform="a")
        fila.columnconfigure(1, weight=1, uniform="a")
        self.btn_continuar = ctk.CTkButton(
            fila,
            text="▶   Continuar ciclo",
            height=52,
            corner_radius=12,
            font=fuente(16, "bold"),
            command=self.continuar_ciclo,
        )
        self.btn_continuar.grid(row=0, column=0, sticky="ew", padx=6)
        self.btn_apagar = ctk.CTkButton(
            fila,
            text="■   Apagar ciclo",
            height=52,
            corner_radius=12,
            font=fuente(16, "bold"),
            command=self.apagar_ciclo,
        )
        self.btn_apagar.grid(row=0, column=1, sticky="ew", padx=6)

    # estilo de cada nivel del aviso: (fondo, borde, color del título, color del subtítulo, fondo del icono, color del icono, icono)
    _BANNER = {
        "off": ("card2", "line", "text", "muted", "card", "muted", "○"),
        "ok": ("ok_dim", "ok", "ok", "text", "ok", "dark", "✓"),
        "run": ("accent_dim", "accent", "accent", "text", "accent", "dark", "▶"),
        "warn": ("warn_dim", "warn", "warn", "text", "warn", "dark", "❚❚"),
        "bad": ("bad", "bad", "dark", "dark", "dark", "bad", "⚠"),
    }

    def _set_banner(self, nivel, titulo, sub):
        fondo, borde, c_tit, c_sub, f_ico, c_ico, ico = self._BANNER[nivel]
        self.banner.configure(fg_color=C[fondo], border_color=C[borde])
        self.lbl_banner.configure(text=titulo, text_color=C[c_tit], fg_color=C[fondo])
        self.lbl_banner_sub.configure(text=sub, text_color=C[c_sub], fg_color=C[fondo])
        self.lbl_banner_icono.configure(text=ico, fg_color=C[f_ico], text_color=C[c_ico])

    def _refrescar_control(self):
        e = self.estado
        puerta = self.puerta_abierta
        conectado = bool(self.link) and self.enlace_ok and e is not None and not self._aviso_sin_datos

        # Banner
        if not conectado:
            if self.link:
                if es_ip(self.db.get("esp_host")):
                    sub = f"Conecta la PC a la red WiFi «{WIFI_SSID}». Se enlazará sola en unos segundos."
                else:
                    sub = "Conecta el ESP32 a la PC con el cable USB. Se enlazará solo en unos segundos."
            else:
                sub = "Pulsa Conectar (arriba a la derecha) para controlar los ciclos."
            self._set_banner("off", "SIN CONEXIÓN CON EL EQUIPO", sub)
        elif e == E_ALARMA:
            titulo = "SOBRECALENTAMIENTO" if self.alarma == AL_CALOR else "FALLA DEL SENSOR DE TEMPERATURA"
            self._set_banner(
                "bad",
                f"{titulo} · FOCOS APAGADOS",
                "El ciclo está en pausa. Cuando se normalice podrás continuarlo o apagarlo.",
            )
        elif e == E_PUERTA or (e == E_LISTO and puerta):
            sub = (
                "El ciclo está en pausa. Cierra la puerta para poder continuar."
                if e == E_PUERTA
                else "Cierra la puerta para poder iniciar un ciclo."
            )
            self._set_banner("bad", "PUERTA ABIERTA · FOCOS APAGADOS", sub)
        elif e == E_ESPERA:
            self._set_banner(
                "warn",
                "PUERTA CERRADA · CICLO EN PAUSA",
                "Los focos siguen apagados. Elige Continuar ciclo o Apagar ciclo.",
            )
        elif e == E_CICLO:
            self._set_banner(
                "run",
                "CICLO EN CURSO · FOCOS ENCENDIDOS",
                "No abras la puerta: los focos se apagarán y el ciclo quedará en pausa.",
            )
        elif self.alarma != AL_NINGUNA:
            if self.alarma == AL_CALOR:
                self._set_banner("bad", "SOBRECALENTAMIENTO", "No se puede iniciar un ciclo hasta que baje la temperatura.")
            else:
                self._set_banner("bad", "FALLA DEL SENSOR DE TEMPERATURA", "Revisa el LM35 (cable suelto o en corto). No se puede iniciar un ciclo.")
        else:
            self._set_banner("ok", "LISTO PARA DESINFECTAR", "Puerta cerrada. Elige la duración del ciclo.")

        # Alarma sonora y botón Silenciar
        sonar = conectado and self.alarma != AL_NINGUNA and not self.silenciada
        self.sonido.alarma(sonar)
        if sonar != self._silenciar_visible:
            self._silenciar_visible = sonar
            if sonar:
                self.btn_silenciar.pack(side="right", padx=24)
            else:
                self.btn_silenciar.pack_forget()

        # Cuenta regresiva
        if conectado and e in ACTIVOS:
            activo = e == E_CICLO
            self.lbl_cuenta.configure(text=mmss(self.restante), text_color=C["accent"] if activo else C["warn"])
            estado_txt = {
                E_CICLO: "en curso",
                E_PUERTA: "en pausa (puerta abierta)",
                E_ESPERA: "en pausa (esperando decisión)",
                E_ALARMA: "en pausa (alarma)",
            }[e]
            self.lbl_cuenta_sub.configure(text=f"Ciclo de {self.ciclo_min} min · {estado_txt}")
            avance = 1 - (self.restante / self.duracion) if self.duracion else 0
            self.pb_ciclo.set(max(0.0, min(1.0, avance)))
            self.pb_ciclo.configure(progress_color=C["accent"] if activo else C["warn"])
        else:
            self.lbl_cuenta.configure(text="--:--" if not conectado else "00:00", text_color=C["muted"])
            self.lbl_cuenta_sub.configure(text="Sin ciclo activo")
            self.pb_ciclo.set(0)

        # Chips
        if conectado:
            self.chip_puerta.configure(
                text="ABIERTA" if puerta else "CERRADA", fg_color=C["bad"] if puerta else C["ok"], text_color=C["dark"]
            )
            encendidos = e == E_CICLO
            self.chip_focos.configure(
                text="ENCENDIDOS" if encendidos else "APAGADOS",
                fg_color=C["warn"] if encendidos else C["card2"],
                text_color=C["dark"] if encendidos else C["muted"],
            )
        else:
            for chip in (self.chip_puerta, self.chip_focos):
                chip.configure(text="--", fg_color=C["card2"], text_color=C["muted"])

        # Botones
        self._btn(self.btn_continuar, conectado and e == E_ESPERA and not puerta, C["ok"], C["ok_hover"])
        self._btn(self.btn_apagar, conectado and e in ACTIVOS, C["bad"], C["bad_hover"], C["dark"])
        listo = conectado and e == E_LISTO and not puerta and self.alarma == AL_NINGUNA
        for b in self.btn_ciclo.values():
            self._btn(b, listo, C["accent"], C["accent_hover"])
        self._btn(self.btn_ciclo_otro, listo, C["accent"], C["accent_hover"])

    # ------------------------------------------------------------------ acciones de control
    def iniciar_ciclo(self, minutos):
        if self.link and self.estado == E_LISTO and not self.puerta_abierta and self.alarma == AL_NINGUNA:
            self._enviar(f"START:{minutos}")
            self._msg("")

    def continuar_ciclo(self):
        if self.link and self.estado == E_ESPERA and not self.puerta_abierta:
            self._enviar("CONTINUE")

    def apagar_ciclo(self):
        if not self.link or self.estado not in ACTIVOS:
            return
        if messagebox.askyesno("Apagar ciclo", "Se apagarán los focos y se cancelará el ciclo actual.\n\n¿Continuar?"):
            self._enviar("STOP")

    def silenciar_alarma(self):
        self.sonido.alarma(False)
        self._enviar("MUTE")              # el ESP32 avisa a todos (celular incluido) que está silenciada

    def iniciar_ciclo_personalizado(self):
        try:
            minutos = int(self.ent_min.get().strip())
            if not 1 <= minutos <= 120:
                raise ValueError
        except ValueError:
            messagebox.showerror("Duración no válida", "Escribe un número entero de minutos entre 1 y 120.")
            return
        self.iniciar_ciclo(minutos)

    # ------------------------------------------------------------------ acceso avanzado
    def _abrir_avanzado(self):
        if not self.avanzado:
            LoginDialog(self, self._verificar_login, self._entrar_avanzado)

    def _verificar_login(self, usuario, clave):
        ahora = time.time()
        if ahora < self._bloqueo_hasta:
            return False, f"Demasiados intentos. Espera {int(self._bloqueo_hasta - ahora) + 1} s."
        if self.db_real.verificar_credenciales(usuario, clave):
            self._intentos = 0
            return True, ""
        self._intentos += 1
        if self._intentos >= 5:
            self._intentos = 0
            self._bloqueo_hasta = ahora + 30
            return False, "Demasiados intentos. Espera 30 s."
        return False, "Usuario o contraseña incorrectos."

    def _entrar_avanzado(self):
        self.avanzado = True
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self._mostrar("panel")
        if self.db_real.credenciales_por_defecto():
            self._msg("Usas el usuario y la contraseña predeterminados. Cámbialos en Ajustes > Acceso.", "warn")

    def _salir_avanzado(self):
        self.avanzado = False
        self.sidebar.grid_remove()
        self._mostrar("control")
        self._msg("")

    # ------------------------------------------------------------------ panel (avanzado)
    def _crear_panel(self, p):
        for i in range(3):
            p.columnconfigure(i, weight=1, uniform="c")
        p.rowconfigure(1, weight=1)

        c1 = crear_card(p, "Temperatura")
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 14))
        fila = ctk.CTkFrame(c1, fg_color="transparent")
        fila.pack(anchor="w", padx=20, pady=(2, 0))
        self.lbl_temp = ctk.CTkLabel(
            fila, text="--.-", font=fuente(64, "bold"), text_color=C["accent"]
        )
        self.lbl_temp.pack(side="left")
        ctk.CTkLabel(fila, text="°C", font=fuente(24), text_color=C["muted"]).pack(
            side="left", padx=(6, 0), pady=(24, 0)
        )
        self.lbl_tend = ctk.CTkLabel(c1, text="● Sin datos", text_color=C["muted"], font=fuente(13))
        self.lbl_tend.pack(anchor="w", padx=20)
        self.lbl_real = ctk.CTkLabel(c1, text="Sensor: -- °C", text_color=C["muted"], font=fuente(12))
        self.lbl_real.pack(anchor="w", padx=20, pady=(4, 0))
        self.lbl_stats = ctk.CTkLabel(c1, text="24 h: sin lecturas", text_color=C["muted"], font=fuente(12))
        self.lbl_stats.pack(anchor="w", padx=20, pady=(2, 14))

        c2 = crear_card(p, "Horas de focos encendidos")
        c2.grid(row=0, column=1, sticky="nsew", padx=8, pady=(0, 14))
        fila = ctk.CTkFrame(c2, fg_color="transparent")
        fila.pack(anchor="w", padx=20, pady=(2, 0))
        self.lbl_horas = ctk.CTkLabel(fila, text="--", font=fuente(56, "bold"), text_color=C["text"])
        self.lbl_horas.pack(side="left")
        ctk.CTkLabel(fila, text="h", font=fuente(24), text_color=C["muted"]).pack(
            side="left", padx=(6, 0), pady=(20, 0)
        )
        self.lbl_dias = ctk.CTkLabel(c2, text="", text_color=C["muted"], font=fuente(13))
        self.lbl_dias.pack(anchor="w", padx=20)
        self.lbl_desde = ctk.CTkLabel(c2, text="", text_color=C["muted"], font=fuente(12))
        self.lbl_desde.pack(anchor="w", padx=20, pady=(4, 14))

        c3 = crear_card(p, "Mantenimiento")
        c3.grid(row=0, column=2, sticky="nsew", padx=(8, 0), pady=(0, 14))
        self.chip_panel = ctk.CTkLabel(
            c3,
            text="--",
            width=110,
            height=28,
            corner_radius=14,
            fg_color=C["muted"],
            text_color=C["dark"],
            font=fuente(12, "bold"),
        )
        self.chip_panel.pack(anchor="w", padx=20, pady=(8, 8))
        self.lbl_pb_horas = ctk.CTkLabel(c3, text="Horas de focos", text_color=C["text"], font=fuente(12))
        self.lbl_pb_horas.pack(anchor="w", padx=20)
        self.pb_horas = ctk.CTkProgressBar(c3, height=10, corner_radius=5, fg_color=C["line"], progress_color=C["ok"])
        self.pb_horas.pack(fill="x", padx=20, pady=(4, 10))
        self.pb_horas.set(0)
        self.lbl_pb_tiempo = ctk.CTkLabel(c3, text="Tiempo", text_color=C["text"], font=fuente(12))
        self.lbl_pb_tiempo.pack(anchor="w", padx=20)
        self.pb_tiempo = ctk.CTkProgressBar(c3, height=10, corner_radius=5, fg_color=C["line"], progress_color=C["ok"])
        self.pb_tiempo.pack(fill="x", padx=20, pady=(4, 16))
        self.pb_tiempo.set(0)

        self.grafico = GraficoTemp(p)
        self.grafico.grid(row=1, column=0, columnspan=3, sticky="nsew")

    # ------------------------------------------------------------------ ciclos (avanzado)
    def _crear_ciclos(self, p):
        p.columnconfigure(0, weight=1)
        p.rowconfigure(1, weight=1)
        cr = ctk.CTkFrame(p, fg_color="transparent")
        cr.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        self.lbl_res = {}
        for i, (clave, titulo) in enumerate(
            (("total", "Ciclos registrados"), ("ok", "Completados"), ("horas", "Tiempo con focos en ciclos"))
        ):
            cr.columnconfigure(i, weight=1, uniform="r")
            t = crear_card(cr, titulo)
            t.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0 if i == 2 else 8))
            lbl = ctk.CTkLabel(t, text="--", font=fuente(34, "bold"), text_color=C["text"], anchor="w")
            lbl.pack(anchor="w", padx=20, pady=(4, 16))
            self.lbl_res[clave] = lbl

        ch = crear_card(p, "Historial de ciclos")
        ch.grid(row=1, column=0, sticky="nsew")
        marco = ctk.CTkFrame(ch, fg_color="transparent")
        marco.pack(fill="both", expand=True, padx=14, pady=(10, 14))
        cols = ("fecha", "prog", "efectivo", "aperturas", "tmax", "origen", "resultado")
        self.tabla_ciclos = ttk.Treeview(marco, columns=cols, show="headings", selectmode="browse")
        self._preparar_tabla(self.tabla_ciclos)
        for col, texto, ancho in (
            ("fecha", "Inicio", 160),
            ("prog", "Programado", 100),
            ("efectivo", "Focos encendidos", 130),
            ("aperturas", "Aperturas de puerta", 140),
            ("tmax", "Temp. máx.", 90),
            ("origen", "Origen", 100),
            ("resultado", "Resultado", 120),
        ):
            self.tabla_ciclos.heading(col, text=texto, anchor="w")
            self.tabla_ciclos.column(col, width=ancho, anchor="w")
        sc = ctk.CTkScrollbar(marco, command=self.tabla_ciclos.yview)
        self.tabla_ciclos.configure(yscrollcommand=sc.set)
        self.tabla_ciclos.pack(side="left", fill="both", expand=True)
        sc.pack(side="right", fill="y")
        self.btn_borrar_ciclos = ctk.CTkButton(
            ch,
            text="🔒  Borrar historial de ciclos",
            height=36,
            corner_radius=10,
            fg_color=C["card2"],
            hover_color=C["bad"],
            text_color=C["text"],
            command=self.borrar_historial_ciclos,
        )
        self.btn_borrar_ciclos.pack(anchor="e", padx=14, pady=(0, 14))

    def _refrescar_ciclos(self):
        r = self.db.resumen_ciclos()
        self.lbl_res["total"].configure(text=str(r["total"]))
        self.lbl_res["ok"].configure(text=str(r["completados"]), text_color=C["ok"] if r["completados"] else C["text"])
        self.lbl_res["horas"].configure(text=f"{r['segundos'] / 3600:.2f} h")
        self.tabla_ciclos.delete(*self.tabla_ciclos.get_children())
        for i, f in enumerate(self.db.listar_ciclos()):
            res = str(f["resultado"])
            color = "ok" if res == "Completado" else ("apagado" if res == "Detenido" else "aviso")
            self.tabla_ciclos.insert(
                "",
                "end",
                values=(
                    f["inicio"],
                    f"{f['minutos']} min",
                    mmss(f["segundos"]),
                    f["aperturas"],
                    f"{f['temp_max']:.1f} °C" if f["temp_max"] is not None else "—",
                    f["origen"] or "PC",
                    res + (f" · {f['alarma']}" if f["alarma"] and f["alarma"] != "Ninguna" else ""),
                ),
                tags=("impar" if i % 2 else "par", color),
            )

    # ------------------------------------------------------------ mantenimiento (avanzado)
    def _crear_mant(self, p):
        p.columnconfigure(0, weight=0)
        p.columnconfigure(1, weight=1)
        p.rowconfigure(0, weight=1)

        izq = ctk.CTkFrame(p, fg_color="transparent", width=400)
        izq.grid(row=0, column=0, sticky="nsw", padx=(0, 14))

        ce = crear_card(izq, "Estado del mantenimiento")
        ce.pack(fill="x", pady=(0, 14))
        self.chip_mant = ctk.CTkLabel(
            ce,
            text="--",
            width=120,
            height=30,
            corner_radius=15,
            fg_color=C["muted"],
            text_color=C["dark"],
            font=fuente(13, "bold"),
        )
        self.chip_mant.pack(anchor="w", padx=20, pady=(10, 8))
        self.lbl_m_detalle = ctk.CTkLabel(
            ce, text="", text_color=C["text"], justify="left", anchor="w", wraplength=360, font=fuente(13)
        )
        self.lbl_m_detalle.pack(anchor="w", padx=20, pady=(0, 16))

        cr = crear_card(izq, "Registrar mantenimiento realizado")
        cr.pack(fill="x")
        ctk.CTkLabel(cr, text="Tipo", text_color=C["muted"], font=fuente(12)).pack(
            anchor="w", padx=20, pady=(10, 0)
        )
        self.menu_tipo = ctk.CTkOptionMenu(
            cr,
            values=["Preventivo", "Correctivo", "Cambio de focos", "Limpieza", "Otro"],
            fg_color=C["card2"],
            button_color=C["line"],
            button_hover_color=C["line"],
        )
        self.menu_tipo.pack(fill="x", padx=20, pady=(4, 8))
        ctk.CTkLabel(cr, text="Notas", text_color=C["muted"], font=fuente(12)).pack(anchor="w", padx=20)
        self.txt_notas = ctk.CTkTextbox(cr, height=90, fg_color=C["card2"], border_width=1, border_color=C["line"])
        self.txt_notas.pack(fill="x", padx=20, pady=(4, 12))
        ctk.CTkButton(
            cr,
            text="Registrar y reiniciar ciclo",
            height=40,
            corner_radius=10,
            fg_color=C["accent"],
            hover_color=C["accent_hover"],
            text_color=C["dark"],
            font=fuente(13, "bold"),
            command=self.registrar_mantenimiento,
        ).pack(fill="x", padx=20, pady=(0, 16))

        ch = crear_card(p, "Historial de mantenimientos")
        ch.grid(row=0, column=1, sticky="nsew")
        marco = ctk.CTkFrame(ch, fg_color="transparent")
        marco.pack(fill="both", expand=True, padx=14, pady=(10, 14))
        cols = ("fecha", "horas", "tipo", "notas")
        self.tabla = ttk.Treeview(marco, columns=cols, show="headings", selectmode="browse")
        self._preparar_tabla(self.tabla)
        for col, texto, ancho in (
            ("fecha", "Fecha", 150),
            ("horas", "Horas de focos", 120),
            ("tipo", "Tipo", 120),
            ("notas", "Notas", 290),
        ):
            self.tabla.heading(col, text=texto, anchor="w")
            self.tabla.column(col, width=ancho, anchor="w")
        sc = ctk.CTkScrollbar(marco, command=self.tabla.yview)
        self.tabla.configure(yscrollcommand=sc.set)
        self.tabla.pack(side="left", fill="both", expand=True)
        sc.pack(side="right", fill="y")

    # ------------------------------------------------------------------ ajustes (avanzado)
    def _crear_ajustes(self, p):
        p.columnconfigure(0, weight=1, uniform="a")
        p.columnconfigure(1, weight=1, uniform="a")

        c1 = crear_card(p, "Parámetros del equipo")
        c1.grid(row=0, column=0, rowspan=2, sticky="new", padx=(0, 8))
        self.ent = {}

        def fila(parent, clave, texto, ancho=130):
            f = ctk.CTkFrame(parent, fg_color="transparent")
            f.pack(fill="x", padx=20, pady=5)
            ctk.CTkLabel(f, text=texto, text_color=C["text"], anchor="w").pack(side="left")
            e = ctk.CTkEntry(f, width=ancho, justify="right", fg_color=C["card2"], border_width=1, border_color=C["line"])
            e.pack(side="right")
            self.ent[clave] = e

        ctk.CTkFrame(c1, height=4, fg_color="transparent").pack()
        fila(c1, "intervalo_horas", "Mantenimiento cada (horas de focos)")
        fila(c1, "intervalo_meses", "o cada (meses)")
        fila(c1, "fecha_ref", "Fecha puesta en servicio / último mant.", 130)
        fila(c1, "horas_ref", "Horas de focos en esa fecha")
        fila(c1, "esp_host", "Conexión: USB, puerto (COM5) o IP del ESP32")
        fila(c1, "temp_base", "Temperatura base (°C)")
        f = ctk.CTkFrame(c1, fg_color="transparent")
        f.pack(fill="x", padx=20, pady=5)
        ctk.CTkLabel(f, text="Usar temperatura base", text_color=C["text"]).pack(side="left")
        self.sw_base = ctk.CTkSwitch(f, text="", progress_color=C["accent"], width=46)
        self.sw_base.pack(side="right")
        fila(c1, "guardar_cada_s", "Guardar lectura cada (segundos)")
        ctk.CTkButton(
            c1,
            text="Guardar ajustes",
            height=40,
            corner_radius=10,
            fg_color=C["accent"],
            hover_color=C["accent_hover"],
            text_color=C["dark"],
            font=fuente(13, "bold"),
            command=self.guardar_ajustes,
        ).pack(fill="x", padx=20, pady=(12, 16))

        c2 = crear_card(p, "Datos")
        c2.grid(row=0, column=1, sticky="new", padx=(8, 0))
        self.lbl_datos = ctk.CTkLabel(c2, text="", text_color=C["muted"], anchor="w", justify="left")
        self.lbl_datos.pack(anchor="w", padx=20, pady=(8, 8))
        for texto, cmd in (
            ("Exportar lecturas a CSV", self.exportar_csv),
            ("Restaurar horas del ESP32 con las de la base", self.restaurar_horas),
        ):
            ctk.CTkButton(
                c2,
                text=texto,
                height=38,
                corner_radius=10,
                fg_color=C["card2"],
                hover_color=C["line"],
                text_color=C["text"],
                command=cmd,
            ).pack(fill="x", padx=20, pady=5)
        ctk.CTkFrame(c2, height=10, fg_color="transparent").pack()

        c3 = crear_card(p, "Acceso (usuario y contraseña)")
        c3.grid(row=1, column=1, sticky="new", padx=(8, 0), pady=(14, 0))
        self.ent_acceso = {}
        for clave, texto, oculto in (
            ("usuario", "Usuario nuevo", False),
            ("actual", "Contraseña actual", True),
            ("nueva", "Contraseña nueva", True),
            ("repetir", "Repetir contraseña nueva", True),
        ):
            f = ctk.CTkFrame(c3, fg_color="transparent")
            f.pack(fill="x", padx=20, pady=(8 if clave == "usuario" else 4, 0))
            ctk.CTkLabel(f, text=texto, text_color=C["text"]).pack(side="left")
            e = ctk.CTkEntry(f, width=170, show="•" if oculto else "", fg_color=C["card2"], border_width=1, border_color=C["line"])
            e.pack(side="right")
            self.ent_acceso[clave] = e
        ctk.CTkButton(
            c3,
            text="Cambiar acceso",
            height=38,
            corner_radius=10,
            fg_color=C["card2"],
            hover_color=C["line"],
            text_color=C["text"],
            command=self.cambiar_acceso,
        ).pack(fill="x", padx=20, pady=(12, 16))

    # ------------------------------------------------------------- base de datos
    def _abrir_db(self):
        self.seg_actual = self.db.get("horas_totales_s", float)
        self._handshake_hecho = False
        self._alerta_enviada = None
        self._temps.clear()
        self._ultimo_guardado = datetime.min
        self._reset_control()
        self.grafico.limpiar()
        self.grafico.cargar(self.db.lecturas_recientes(150))
        self._cargar_ajustes()
        self._refrescar_vista()

    def _reset_control(self):
        self.estado = None
        self.puerta_abierta = False
        self.restante = 0
        self.duracion = 0
        self.ciclo_min = 0
        self.ciclo_id = None
        self.ciclo_aperturas = 0
        self.alarma = AL_NINGUNA
        self.silenciada = False
        self._refrescar_control()

    def _cargar_ajustes(self):
        db = self.db
        valores = {
            "intervalo_horas": f"{db.get('intervalo_horas', float):g}",
            "intervalo_meses": str(db.get("intervalo_meses", int)),
            "fecha_ref": db.get("fecha_ref")[:10],
            "horas_ref": f"{db.get('horas_ref', float):g}",
            "temp_base": f"{db.get('temp_base', float):g}",
            "guardar_cada_s": str(db.get("guardar_cada_s", int)),
            "esp_host": db.get("esp_host"),
        }
        for k, v in valores.items():
            self.ent[k].delete(0, "end")
            self.ent[k].insert(0, v)
        if db.get("usar_base", int):
            self.sw_base.select()
        else:
            self.sw_base.deselect()
        self.ent_acceso["usuario"].delete(0, "end")
        self.ent_acceso["usuario"].insert(0, self.db_real.get("usuario"))

    def _refrescar_vista(self):
        horas = (self.seg_actual or 0) / 3600.0
        self._actualizar_horas(horas)
        self._actualizar_mant(self.db.estado_mantenimiento(horas))
        self._refrescar_historial()
        self._refrescar_ciclos()
        self._tick_stats(reprogramar=False)

    def _refrescar_historial(self):
        self.tabla.delete(*self.tabla.get_children())
        for i, f in enumerate(self.db.listar_mantenimientos()):
            self.tabla.insert(
                "",
                "end",
                values=(f["fecha"], f"{f['horas_equipo']:.1f} h", f["tipo"], f["notas"] or ""),
                tags=("impar" if i % 2 else "par",),
            )

    def _tick_stats(self, reprogramar=True):
        if not self._vivo:
            return
        s = self.db.estadisticas(24)
        if s:
            self.lbl_stats.configure(
                text=f"24 h · mín {s['min']:.1f} · máx {s['max']:.1f} · prom {s['prom']:.1f} °C"
            )
        else:
            self.lbl_stats.configure(text="24 h: sin lecturas")
        self.lbl_datos.configure(
            text=f"Base de datos: {DB_REAL}\nLecturas guardadas: {self.db.total_lecturas():,}"
        )
        if reprogramar:
            self.after(10000, self._tick_stats)

    # ----------------------------------------------------------------- conexión
    def _set_estado(self, texto, nivel):
        self.dot.configure(text_color=C[nivel])
        self.lbl_conexion.configure(text=texto, text_color=C[nivel])

    def _ciclo_activo(self):
        return self.estado in ACTIVOS

    def alternar_conexion(self):
        if self.link:
            if self._ciclo_activo() and not messagebox.askyesno(
                "Ciclo en curso",
                "Hay un ciclo activo. El equipo lo seguirá controlando por su cuenta "
                "(y apagará los focos si se abre la puerta), pero esta pantalla dejará de mostrarlo.\n\n"
                "¿Desconectar de todos modos?",
            ):
                return
            self._desconectar()
            return
        self._conectar()

    def _conectar(self):
        if self.link or not self._vivo:
            return
        host = self.db.get("esp_host").strip()
        puerto = self.db.get("esp_port", int)
        self._reset_control()
        self.enlace_ok = False
        self._handshake_hecho = False
        self._alerta_enviada = None
        self.esp_registro = None
        self._registro_buffer = []
        self.link = crear_enlace(host, puerto)
        self.link.start()
        self._t_ultimo_dato = time.time()
        self._aviso_sin_datos = False
        self.btn_conectar.configure(text="Desconectar", fg_color=C["bad"], hover_color=C["bad_hover"], text_color=C["dark"])
        self._set_estado(f"Conectando a {host}…", "warn")
        self._refrescar_control()

    def _desconectar(self, motivo=None):
        if self.ciclo_id:   # solo con firmware sin registro propio
            self._cerrar_registro_ciclo("Interrumpido", max(0, self.duracion - self.restante))
        if self.link:
            self.link.stop()
            self.link = None
        self.enlace_ok = False
        if self.seg_actual is not None:
            self.db.guardar_horas_s(self.seg_actual)
        self.btn_conectar.configure(
            text="Conectar", fg_color=C["accent"], hover_color=C["accent_hover"], text_color=C["dark"]
        )
        self._set_estado("Desconectado", "muted")
        self._reset_control()
        if motivo:
            self._msg(motivo, "bad")

    def _enviar(self, cmd):
        if self.link:
            self.link.send(cmd)

    def _enviar_config(self):
        """Manda al ESP32 la temperatura base y las horas de focos del próximo mantenimiento."""
        if not self.link:
            return
        if self.db.get("usar_base", int):
            self._enviar(f"BASE:{self.db.get('temp_base', float):g}")
        else:
            self._enviar("BASE:OFF")
        prox = self.db.get("horas_ref", float) + self.db.get("intervalo_horas", float)
        self._enviar(f"NEXT:{int(prox * 3600)}")

    # -------------------------------------------------------------------- datos
    def _poll(self):
        if not self._vivo:
            return
        if self.link:
            try:
                for _ in range(80):
                    tipo, contenido = self.link.events.get_nowait()
                    if tipo == "data":
                        self._on_data(contenido)
                    elif tipo == "estado":
                        self._on_estado(contenido)
                    elif tipo == "evento":
                        self._on_evento(contenido)
                    elif tipo == "registro":
                        self._marcar_vivo()
                        self._registro_buffer.append(contenido)
                    elif tipo == "registro_fin":
                        self._marcar_vivo()
                        self._on_registro_fin(contenido)
                    elif tipo == "err":
                        if contenido.strip() == "ERR,CMD" and self.esp_registro is None and self._registro_pedido_t:
                            self._sin_registro_esp()   # firmware antiguo: no conoce LOG ni TIME
                            continue
                        self._msg(MENSAJES_ERR.get(contenido.strip(), f"El equipo respondió: {contenido}"), "warn")
                    elif tipo == "status":
                        if not self.enlace_ok:
                            self._set_estado(contenido, "warn")
                    elif tipo == "enlace":
                        self._on_enlace(contenido)
                    elif tipo == "perdido":
                        self._on_perdido(contenido)
            except queue.Empty:
                pass
            if self.esp_registro is None and self._registro_pedido_t and time.time() - self._registro_pedido_t > 5:
                self._sin_registro_esp()
            if (
                self.link
                and self.enlace_ok
                and not self._aviso_sin_datos
                and self._t_ultimo_dato
                and time.time() - self._t_ultimo_dato > 8
            ):
                self._aviso_sin_datos = True
                self._set_estado("Sin datos del ESP32", "bad")
                self._msg("El ESP32 no envía datos. Revisa su alimentación.", "warn")
                self._refrescar_control()
        self.after(100, self._poll)

    def _on_enlace(self, host):
        self.enlace_ok = True
        self._t_ultimo_dato = time.time()
        self._aviso_sin_datos = False
        self._handshake_hecho = False      # al (re)conectar se vuelven a sincronizar horas y ajustes
        self._alerta_enviada = None
        self._set_estado(f"Conectado a {host}", "ok")
        self._msg("")
        self._refrescar_control()

    def _on_perdido(self, motivo):
        self.enlace_ok = False
        self.sonido.alarma(False)
        if self._ciclo_activo():
            self._hubo_corte = True
            motivo += " Si hay un ciclo en curso, el equipo lo sigue controlando por su cuenta."
        self._set_estado("Sin enlace · reintentando…", "bad")
        self._msg(motivo, "warn")
        self._refrescar_control()

    def _marcar_vivo(self):
        self._t_ultimo_dato = time.time()
        if self._aviso_sin_datos:
            self._aviso_sin_datos = False
            self._set_estado("Conectado", "ok")
            self._msg("")

    def _on_estado(self, d):
        self._marcar_vivo()
        prev, rest_prev, dur_prev = self.estado, self.restante, self.duracion
        self.estado = d["estado"]
        self.puerta_abierta = d["puerta"]
        self.restante = d["restante"]
        self.duracion = d["duracion"]
        self.ciclo_min = d["min"]
        alarma_prev = self.alarma
        self.alarma = d.get("alarma", AL_NINGUNA)
        self.silenciada = d.get("silenciada", False)
        if self.alarma != alarma_prev:
            if self.alarma == AL_CALOR:
                self._msg("ALARMA: sobrecalentamiento. Los focos se apagaron.", "bad")
            elif self.alarma == AL_SENSOR:
                self._msg("ALARMA: falla del sensor de temperatura. Los focos se apagaron.", "bad")
            elif alarma_prev is not None and alarma_prev != AL_NINGUNA:
                self._msg("La alarma de temperatura se normalizó.", "ok")

        # Registro del ciclo en la base de datos.
        # Con el firmware actual lo guarda el propio ESP32 (también los del celular) y la PC lo descarga
        # (LOG:). Solo con un firmware antiguo, sin registro propio, la PC anota lo que ve.
        if self.esp_registro is not False:
            if prev in ACTIVOS and self.estado == E_LISTO:
                self._pedir_registro()
        elif self.estado in ACTIVOS and prev in (None, E_LISTO) and not self.ciclo_id:
            self.ciclo_id = self.db.iniciar_ciclo(self.ciclo_min or round(self.duracion / 60))
            self.ciclo_aperturas = 0
        elif self.estado == E_LISTO and self.ciclo_id:
            # el aviso E,... no llegó (p. ej. el ciclo terminó mientras no había enlace)
            self._cerrar_registro_ciclo("Sin conexión" if self._hubo_corte else "Detenido", max(0, dur_prev - rest_prev))
        self._refrescar_control()

    def _on_evento(self, ev):
        self._marcar_vivo()
        if ev["tipo"] == "DOOR":
            # se abrió la puerta con un ciclo activo: aviso sonoro de 2 s
            self.sonido.puerta()
            if self.ciclo_id:
                self.ciclo_aperturas += 1
            return
        if ev["tipo"] in ("DONE", "STOP") and self.esp_registro is not False:
            if ev["tipo"] == "DONE":
                self._msg("Ciclo completado.", "ok")
            self._pedir_registro()
            return
        if ev["tipo"] not in ("DONE", "STOP") or not self.ciclo_id:
            return
        if ev["tipo"] == "DONE":
            self._cerrar_registro_ciclo("Completado", ev["seg"])
            self._msg("Ciclo completado.", "ok")
        else:
            self._cerrar_registro_ciclo("Detenido", ev["seg"])

    # ------------------------------------------------ registro de ciclos del ESP32
    def _pedir_registro(self):
        """Pide al ESP32 los ciclos que la base todavía no tiene."""
        if not self.link:
            return
        equipo = self.db.get("esp_equipo", int)
        desde = self.db.ultimo_registro_esp(equipo) if equipo else 0
        self._registro_buffer = []
        self._registro_pedido_t = time.time()
        self._enviar(f"LOG:{desde}")

    def _on_registro_fin(self, d):
        equipo = d["equipo"]
        if equipo and self.db.get("esp_equipo") != str(equipo):
            self.db.set("esp_equipo", equipo)     # ESP32 nuevo o reemplazado: sus ciclos no se mezclan
        if equipo:
            self.db.set("esp_ultimo", d["ultimo"])
        nuevos = 0
        for r in self._registro_buffer:
            self.db.importar_ciclo_esp(equipo, r)
            nuevos += 1
        self._registro_buffer = []
        self._registro_pedido_t = 0.0
        self.esp_registro = True
        if nuevos:
            self._refrescar_ciclos()

    def _sin_registro_esp(self):
        """Firmware antiguo: la PC vuelve a registrar los ciclos que ve."""
        self.esp_registro = False
        self._registro_pedido_t = 0.0
        self._registro_buffer = []
        if self.estado in ACTIVOS and not self.ciclo_id:
            self.ciclo_id = self.db.iniciar_ciclo(self.ciclo_min or round(self.duracion / 60))
            self.ciclo_aperturas = 0

    def _cerrar_registro_ciclo(self, resultado, segundos):
        self.db.cerrar_ciclo(self.ciclo_id, segundos, self.ciclo_aperturas, resultado)
        self.ciclo_id = None
        self.ciclo_aperturas = 0
        self._hubo_corte = False
        self._refrescar_ciclos()

    def _on_data(self, d):
        ahora = datetime.now()
        self._marcar_vivo()
        seg = d["seg"]

        if not self._handshake_hecho:
            self._handshake_hecho = True
            guardado = self.db.get("horas_totales_s", float)
            if seg + 60 < guardado:
                if messagebox.askyesno(
                    "Contador de horas distinto",
                    f"El ESP32 reporta {seg / 3600:.1f} h de focos, pero la base de datos tiene {guardado / 3600:.1f} h.\n\n"
                    "¿Restaurar el contador del ESP32 con el valor de la base de datos?\n"
                    "(Elige «No» para usar el valor del ESP32.)",
                ):
                    self._enviar(f"HORAS:{int(guardado)}")
                    seg = int(guardado)
            self._enviar_config()
            self._enviar(f"TIME:{epoch_local()}")   # el ESP32 no tiene reloj: le da fecha a sus ciclos
            self._pedir_registro()                   # ciclos hechos sin la PC (p. ej. desde el celular)
            self._set_estado("Conectado", "ok")
            self._msg("")

        self.seg_actual = seg
        horas = seg / 3600.0

        # Temperatura
        self.lbl_temp.configure(text=f"{d['temp']:.1f}")
        self.lbl_temp_ctl.configure(text=f"{d['temp']:.1f} °C")
        self.lbl_real.configure(text=f"Sensor sin base: {d['real']:.1f} °C")
        self._temps.append(d["temp"])
        delta = d["temp"] - self._temps[0]
        if delta > 0.3:
            self.lbl_tend.configure(text="▲ Subiendo", text_color=C["warn"])
        elif delta < -0.3:
            self.lbl_tend.configure(text="▼ Bajando", text_color=C["accent"])
        else:
            self.lbl_tend.configure(text="● Estable", text_color=C["ok"])
        self.grafico.agregar(ahora, d["temp"])

        # Base de datos
        cada = max(1, self.db.get("guardar_cada_s", int))
        if (ahora - self._ultimo_guardado).total_seconds() >= cada:
            self.db.insertar_lectura(
                d["temp"],
                d["real"],
                horas,
                estado=self.estado,
                puerta=self.puerta_abierta,
                alarma=self.alarma,
            )
            self.db.guardar_horas_s(seg)
            self._ultimo_guardado = ahora

        # Horas y mantenimiento
        self._actualizar_horas(horas)
        e = self.db.estado_mantenimiento(horas)
        self._actualizar_mant(e)

        # Avisa al ESP32 si el mantenimiento venció (por fecha u horas)
        alerta = 1 if e["estado"] == "VENCIDO" else 0
        if alerta != self._alerta_enviada:
            self._enviar(f"ALERT:{alerta}")
            self._alerta_enviada = alerta

    def _actualizar_horas(self, horas):
        self.lbl_horas.configure(text=f"{horas:,.1f}")
        self.lbl_dias.configure(text=f"{int(horas // 24)} días y {int(horas % 24)} h con focos encendidos")

    def _actualizar_mant(self, e):
        col = C[e["nivel"]]
        for chip in (self.chip_panel, self.chip_mant):
            chip.configure(text=e["estado"], fg_color=col)
        self.chip_mant_ctl.configure(text=e["estado"], fg_color=col, text_color=C["dark"])
        self.lbl_desde.configure(text=f"Desde el último mantenimiento: {e['horas_usadas']:.1f} h de focos")

        self.pb_horas.set(min(1.0, e["pct_horas"]))
        self.pb_horas.configure(progress_color=color_pct(e["pct_horas"]))
        self.lbl_pb_horas.configure(text=f"Horas de focos: {e['horas_usadas']:.0f} / {e['intervalo_horas']:.0f} h")
        self.pb_tiempo.set(max(0.0, min(1.0, e["pct_tiempo"])))
        self.pb_tiempo.configure(progress_color=color_pct(e["pct_tiempo"]))
        self.lbl_pb_tiempo.configure(
            text=f"Tiempo: {e['dias_transcurridos']} / {e['dias_ciclo']} días ({e['intervalo_meses']} meses)"
        )

        self.lbl_m_detalle.configure(
            text=(
                f"{e['motivo']}\n\n"
                f"Último mantenimiento: {e['fecha_ref']:%d/%m/%Y} (con {e['horas_ref']:.0f} h de focos)\n"
                f"Por horas: toca a las {e['proximas_horas']:.0f} h  ·  faltan {max(0, e['horas_restantes']):.0f} h\n"
                f"Por fecha: toca el {e['proxima_fecha']:%d/%m/%Y}  ·  faltan {max(0, int(e['dias_restantes']))} días"
            )
        )

    # ------------------------------------------------------------------ acciones (avanzado)
    def registrar_mantenimiento(self):
        horas = (self.seg_actual or 0) / 3600.0
        if not messagebox.askyesno(
            "Registrar mantenimiento",
            f"Se registrará un mantenimiento con {horas:.1f} h de focos.\n"
            "Esto reinicia el ciclo de horas y de fecha.\n\n¿Continuar?",
        ):
            return
        notas = self.txt_notas.get("1.0", "end").strip()
        self.db.registrar_mantenimiento(horas, self.menu_tipo.get(), notas)
        self.txt_notas.delete("1.0", "end")
        self._alerta_enviada = None
        self._enviar("ALERT:0")
        self._enviar_config()
        self._cargar_ajustes()
        self._refrescar_vista()
        self._msg("Mantenimiento registrado. El ciclo se reinició.", "ok")

    def guardar_ajustes(self):
        try:
            ih = float(self.ent["intervalo_horas"].get().replace(",", "."))
            im = int(self.ent["intervalo_meses"].get())
            base = float(self.ent["temp_base"].get().replace(",", "."))
            cada = int(self.ent["guardar_cada_s"].get())
            href = float(self.ent["horas_ref"].get().replace(",", "."))
            fecha = datetime.strptime(self.ent["fecha_ref"].get().strip(), "%Y-%m-%d")
            if ih <= 0 or im <= 0 or cada <= 0 or href < 0:
                raise ValueError("Los valores deben ser positivos.")
            host = self.ent["esp_host"].get().strip()
            if not re.fullmatch(r"[A-Za-z0-9.\-/_]+", host):
                raise ValueError("La conexión no es válida: escribe USB, el puerto (ej. COM5) o la IP (ej. 192.168.4.1).")
        except ValueError as e:
            messagebox.showerror(
                "Revisa los datos",
                f"Hay un valor no válido.\nLa fecha debe ser AAAA-MM-DD (ej. 2026-11-03).\n\n{e}",
            )
            return
        self.db.set("intervalo_horas", ih)
        self.db.set("intervalo_meses", im)
        self.db.set("temp_base", base)
        self.db.set("guardar_cada_s", cada)
        host_anterior = self.db.get("esp_host")
        self.db.set("esp_host", host)
        self.db.set("horas_ref", href)
        self.db.set("fecha_ref", fecha.strftime(FMT))
        self.db.set("usar_base", 1 if self.sw_base.get() else 0)
        self._alerta_enviada = None
        self._enviar_config()
        self._refrescar_vista()
        if host != host_anterior and self.link:
            self._msg("Ajustes guardados. Desconecta y vuelve a conectar para usar la nueva conexión.", "warn")
        else:
            self._msg("Ajustes guardados.", "ok")

    def cambiar_acceso(self):
        e = self.ent_acceso
        usuario, actual, nueva, repetir = (e[k].get() for k in ("usuario", "actual", "nueva", "repetir"))
        if not self.db_real.verificar_credenciales(self.db_real.get("usuario"), actual):
            messagebox.showerror("Acceso", "La contraseña actual no es correcta.")
            return
        if len(usuario.strip()) < 3:
            messagebox.showerror("Acceso", "El usuario debe tener al menos 3 caracteres.")
            return
        if len(nueva) < 4:
            messagebox.showerror("Acceso", "La contraseña nueva debe tener al menos 4 caracteres.")
            return
        if nueva != repetir:
            messagebox.showerror("Acceso", "Las contraseñas nuevas no coinciden.")
            return
        self.db_real.establecer_credenciales(usuario, nueva)
        for k in ("actual", "nueva", "repetir"):
            e[k].delete(0, "end")
        self._msg("Usuario y contraseña actualizados.", "ok")

    def exportar_csv(self):
        ruta = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            initialfile=f"lecturas_{datetime.now():%Y%m%d_%H%M}.csv",
        )
        if ruta:
            try:
                n = self.db.exportar_csv(ruta)
            except PermissionError:
                messagebox.showerror(
                    "Exportar CSV",
                    "No se pudo guardar el archivo.\nSi está abierto en Excel, ciérralo e inténtalo de nuevo.",
                )
                return
            self._msg(f"Exportadas {n:,} lecturas: {ruta}".replace(",", "."), "ok")

    def restaurar_horas(self):
        if not self.link:
            messagebox.showinfo("Sin conexión", "Conecta el ESP32 primero.")
            return
        seg = int(self.db.get("horas_totales_s", float))
        if messagebox.askyesno("Restaurar horas", f"Se fijará el contador del ESP32 en {seg / 3600:.1f} h. ¿Continuar?"):
            self._enviar(f"HORAS:{seg}")
            self.seg_actual = seg
            self._msg("Contador del ESP32 restaurado.", "ok")

    def borrar_historial_ciclos(self):
        """Borra el historial de ciclos. Siempre pide la contraseña, aunque ya se haya entrado."""
        usuario = self.db_real.get("usuario")
        clave = simpledialog.askstring(
            "Borrar historial de ciclos",
            f"Para borrar el historial de ciclos escribe la contraseña de «{usuario}»:",
            show="*",
            parent=self,
        )
        if clave is None:          # canceló
            return
        ok, motivo = self._verificar_login(usuario, clave)
        if not ok:
            messagebox.showerror("Borrar historial de ciclos", motivo or "Contraseña incorrecta.")
            return
        n = self.db.resumen_ciclos()["total"]
        if not messagebox.askyesno(
            "Borrar historial de ciclos",
            f"Se borrarán los {n} ciclos del historial. No se puede deshacer.\n"
            "Las lecturas de temperatura, los mantenimientos y las horas de focos no se tocan.\n\n¿Continuar?",
        ):
            return
        self.db.borrar_ciclos()
        self._refrescar_ciclos()
        self._msg(f"Historial de ciclos borrado ({n} ciclos).", "ok")

    def _cerrar(self):
        if self._ciclo_activo() and not messagebox.askyesno(
            "Ciclo en curso",
            "Hay un ciclo activo. El equipo lo seguirá controlando por su cuenta "
            "y lo guardará en su memoria: se agregará al historial la próxima vez que abras la interfaz."
            "\n\n¿Cerrar de todos modos?",
        ):
            return
        self._vivo = False
        self.sonido.parar()
        if self.ciclo_id:
            self._cerrar_registro_ciclo("Interrumpido", max(0, self.duracion - self.restante))
        if self.link:
            self.link.stop()
            self.link = None
        if self.seg_actual is not None:
            self.db.guardar_horas_s(self.seg_actual)
        self.db.cerrar()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
