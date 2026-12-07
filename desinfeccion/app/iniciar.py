"""Abre la interfaz. Si falta el entorno .venv o sus librerías, lo prepara primero.

Ejecutar:  python iniciar.py   (o el botón ▶ de VS Code con este archivo abierto)
"""

import os
import subprocess
import sys
import venv

AQUI = os.path.dirname(os.path.abspath(__file__))
VENV = os.path.join(AQUI, ".venv")
if os.name == "nt":
    PY_VENV = os.path.join(VENV, "Scripts", "python.exe")
else:
    PY_VENV = os.path.join(VENV, "bin", "python")
PRUEBA = ["-c", "import customtkinter, matplotlib, serial"]


def tiene_librerias(py):
    return os.path.exists(py) and subprocess.call([py] + PRUEBA) == 0


def main():
    if tiene_librerias(PY_VENV):
        py = PY_VENV
    elif tiene_librerias(sys.executable):
        py = sys.executable
    else:
        if not os.path.exists(PY_VENV):
            print("Creando el entorno .venv ...")
            venv.create(VENV, with_pip=True)
        print("Instalando librerías (necesita Internet) ...")
        subprocess.check_call([PY_VENV, "-m", "pip", "install", "-r",
                               os.path.join(AQUI, "requirements.txt")])
        py = PY_VENV
    print("Abriendo la interfaz con", py)
    sys.exit(subprocess.call([py, os.path.join(AQUI, "app.py")], cwd=AQUI))


if __name__ == "__main__":
    main()
