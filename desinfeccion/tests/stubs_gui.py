"""Piezas FALSAS de tkinter / customtkinter, solo para probar la lógica de app.py sin pantalla.

Los widgets guardan lo que se les configura (texto, estado, color) para poder comprobarlo.
Los métodos que no existen aquí dan AttributeError a propósito: así se detectan errores de
escritura en los nombres de atributos y métodos de la app.
"""

import sys
import types

NOOP = {
    "pack", "grid", "place", "pack_forget", "grid_remove", "grid_forget", "pack_propagate", "grid_propagate",
    "columnconfigure", "rowconfigure", "tkraise", "lift", "grab_set", "grab_release", "focus", "focus_set",
    "bind", "protocol", "title", "geometry", "minsize", "resizable", "transient", "destroy", "mainloop",
    "update", "update_idletasks", "bell", "winfo_exists", "yview", "tag_configure", "selection", "see", "draw_idle", "set",
}


class Widget:
    def __init__(self, *args, **kw):
        self.kw = dict(kw)
        self._val = ""
        self.after_calls = []

    def configure(self, **kw):
        self.kw.update(kw)

    config = configure

    def cget(self, k):
        return self.kw.get(k)

    def after(self, ms, fn=None, *a):
        self.after_calls.append((ms, fn))
        return "after#1"

    def winfo_rootx(self):
        return 0

    winfo_rooty = winfo_rootx

    def winfo_width(self):
        return 1220

    winfo_height = winfo_width

    def insert(self, idx, text):
        self._val = text if idx in (0, "0", "1.0") else self._val + text

    def delete(self, *a):
        self._val = ""

    def get(self, *a):
        return self._val

    def __getattr__(self, name):
        if name in NOOP:
            return lambda *a, **k: None
        raise AttributeError(f"{type(self).__name__} no tiene '{name}'")


class Switch(Widget):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._on = 0

    def select(self):
        self._on = 1

    def deselect(self):
        self._on = 0

    def get(self, *a):
        return self._on


class OptionMenu(Widget):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        vals = kw.get("values") or [""]
        self._val = vals[0]

    def set(self, v):
        self._val = v


class ProgressBar(Widget):
    def set(self, v):
        self._prog = v


class Treeview(Widget):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.rows = []

    def insert(self, parent, idx, values=(), **kw):
        self.rows.append(tuple(values))
        return f"I{len(self.rows)}"

    def delete(self, *items):
        self.rows = []

    def get_children(self):
        return [f"I{i + 1}" for i in range(len(self.rows))]

    def heading(self, *a, **k):
        pass

    def column(self, *a, **k):
        pass


class Style:
    def __init__(self, *a):
        pass

    def theme_use(self, *a):
        pass

    def configure(self, *a, **k):
        pass

    def map(self, *a, **k):
        pass


class Msg:
    """Sustituye a tkinter.messagebox: guarda lo mostrado y responde lo configurado."""

    respuesta = True
    texto = None
    registro = []

    @classmethod
    def askyesno(cls, titulo, texto, **k):
        cls.registro.append(("askyesno", titulo, texto))
        return cls.respuesta

    @classmethod
    def _info(cls, tipo):
        def f(titulo, texto, **k):
            cls.registro.append((tipo, titulo, texto))
        return f


def instalar():
    """Registra los módulos falsos. Llamar ANTES de importar app.py."""
    tk = types.ModuleType("tkinter")
    tk.TclError = type("TclError", (Exception,), {})
    tk.BooleanVar = lambda value=False: Widget()
    ttk = types.ModuleType("tkinter.ttk")
    ttk.Style, ttk.Treeview = Style, Treeview
    mb = types.ModuleType("tkinter.messagebox")
    mb.askyesno = Msg.askyesno
    mb.showerror = Msg._info("showerror")
    mb.showinfo = Msg._info("showinfo")
    mb.showwarning = Msg._info("showwarning")
    fd = types.ModuleType("tkinter.filedialog")
    fd.asksaveasfilename = lambda **k: ""
    sd = types.ModuleType("tkinter.simpledialog")
    sd.askstring = lambda *a, **k: Msg.texto      # lo que "escribe" el usuario (None = cancelar)
    tk.ttk, tk.messagebox, tk.filedialog, tk.simpledialog = ttk, mb, fd, sd

    ctk = types.ModuleType("customtkinter")
    for nombre in ("CTk", "CTkFrame", "CTkLabel", "CTkButton", "CTkEntry", "CTkTextbox", "CTkScrollbar", "CTkToplevel"):
        setattr(ctk, nombre, type(nombre, (Widget,), {}))
    ctk.CTkSwitch = type("CTkSwitch", (Switch,), {})
    ctk.CTkOptionMenu = type("CTkOptionMenu", (OptionMenu,), {})
    ctk.CTkProgressBar = type("CTkProgressBar", (ProgressBar,), {})
    ctk.CTkFont = lambda **k: ("font", tuple(sorted(k.items())))
    ctk.set_appearance_mode = lambda *a: None
    ctk.set_default_color_theme = lambda *a: None

    tkagg = types.ModuleType("matplotlib.backends.backend_tkagg")

    class FigureCanvasTkAgg:
        def __init__(self, fig, master=None):
            self.fig = fig

        def get_tk_widget(self):
            return Widget()

        def draw_idle(self):
            pass

    tkagg.FigureCanvasTkAgg = FigureCanvasTkAgg

    sys.modules.update(
        {
            "tkinter": tk,
            "tkinter.ttk": ttk,
            "tkinter.messagebox": mb,
            "tkinter.filedialog": fd,
            "tkinter.simpledialog": sd,
            "customtkinter": ctk,
            "matplotlib.backends.backend_tkagg": tkagg,
        }
    )
    return Msg, fd
