# -*- coding: utf-8 -*-
"""
CLICKER AUTOMATICO  -  lee la "VENTANA DE COORDENADAS" y da el clic por ti.

Que hace, en cristiano:
  1. Vigila la MISMA informacion que muestra la "VENTANA DE COORDENADAS":
     el archivo 'coordenada.txt' que escribe el detector (fuente principal,
     fiable y sin OCR). Si ese archivo no existiera, lee el texto de la
     ventana CMD por la API de consola de Windows (respaldo).
  2. Cuando aparece el estado ROJO  ">>> ¡AHORA! HAZ CLIC YA <<<"  (estado
     "mordida") con coordenadas X / Y validas, espera un tiempo HUMANO
     aleatorio (0.6 a 1.6 s, distinto cada vez) y mueve el raton a (X, Y)
     para hacer UN clic. Solo uno por aviso (no repite mientras dure).
  3. Guard de frescura: si 'coordenada.txt' esta viejo (detector cerrado),
     NO hay senal y NO se clica (evita clics con datos caducados).

No depende de librerias externas: solo Python estandar + ctypes.
Trae un panelito propio (siempre encima) para ver que esta pasando y para
ARRANCAR / PARAR. Teclas globales:  F8 = arrancar/parar   F9 = parada total.

Si por lo que sea no pudiera leer la ventana, cae de respaldo al archivo
'coordenada.txt' (la misma fuente de datos que alimenta a la ventana).
"""

import os
import re
import time
import json
import random
import ctypes
from ctypes import wintypes
import tkinter as tk

# ----------------------------------------------------------------------------
# Configuracion
# ----------------------------------------------------------------------------
TITULO_VENTANA = "VENTANA DE COORDENADAS"   # titulo exacto de la ventana CMD
INTERVALO_MS   = 80                          # cada cuanto revisa la ventana
# Retardo humano: tras salir el letrero de clic, espera un tiempo ALEATORIO
# dentro de este rango (distinto en cada clic) antes de pulsar.
RETARDO_MIN    = 0.6                          # segundos
RETARDO_MAX    = 1.6                          # segundos
FRESCURA_S     = 5.0                          # si coordenada.txt es mas viejo
                                              # que esto, NO hay senal (no clica)
AQUI           = os.path.dirname(os.path.abspath(__file__))
RAIZ           = os.path.dirname(AQUI)                   # carpeta del proyecto
LOG            = os.path.join(AQUI, "clicker_auto.log")

# coordenada.txt lo escribe el DETECTOR en su propia carpeta. Buscamos ahi
# primero (estructura "Programa 1 - Detector/"), y como respaldo junto al
# propio clicker, por si se ejecutara todo en una sola carpeta.
CANDIDATOS_JSON = [
    os.path.join(RAIZ, "Programa 1 - Detector", "coordenada.txt"),
    os.path.join(AQUI, "coordenada.txt"),
]


def ruta_json():
    """Devuelve la ruta de coordenada.txt que exista; si ninguna, la del detector."""
    for p in CANDIDATOS_JSON:
        if os.path.exists(p):
            return p
    return CANDIDATOS_JSON[0]

# Palabras que marcan el momento del clic (estado "mordida" en la ventana)
CLAVES_AHORA   = ("AHORA", "HAZ CLIC YA")
# Regex para sacar las coordenadas de la linea  ">>>  X = 1011    Y = 413  <<<"
RE_XY = re.compile(r"X\s*=\s*(\d+)\D+?Y\s*=\s*(\d+)", re.IGNORECASE)

# ----------------------------------------------------------------------------
# WinAPI
# ----------------------------------------------------------------------------
user32   = ctypes.WinDLL("user32",   use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# DPI: que SetCursorPos use pixeles reales (igual que el detector)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

GENERIC_READ  = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_RW = 0x00000001 | 0x00000002
OPEN_EXISTING = 3
INVALID_HANDLE = ctypes.c_void_p(-1).value

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP   = 0x0004
VK_F8 = 0x77
VK_F9 = 0x78


class COORD(ctypes.Structure):
    _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]


class SMALL_RECT(ctypes.Structure):
    _fields_ = [("Left", ctypes.c_short), ("Top", ctypes.c_short),
                ("Right", ctypes.c_short), ("Bottom", ctypes.c_short)]


class CONSOLE_SCREEN_BUFFER_INFO(ctypes.Structure):
    _fields_ = [("dwSize", COORD),
                ("dwCursorPosition", COORD),
                ("wAttributes", ctypes.c_ushort),
                ("srWindow", SMALL_RECT),
                ("dwMaximumWindowSize", COORD)]


kernel32.GetConsoleWindow.restype = wintypes.HWND
user32.FindWindowW.restype        = wintypes.HWND
user32.FindWindowW.argtypes       = [wintypes.LPCWSTR, wintypes.LPCWSTR]


def hwnd_ventana_coordenadas():
    """HWND de la ventana CMD de coordenadas, o None si no esta abierta."""
    h = user32.FindWindowW(None, TITULO_VENTANA)
    return h if h else None


def pid_de_hwnd(hwnd):
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def leer_texto_consola(hwnd):
    """
    Lee el texto que la ventana de consola esta mostrando ahora mismo.
    Devuelve una cadena con todas las lineas, o None si no se pudo leer.
    """
    pid = pid_de_hwnd(hwnd)
    if not pid:
        return None

    # Para leer el buffer hay que estar "attached" a esa consola.
    kernel32.FreeConsole()
    if not kernel32.AttachConsole(pid):
        return None

    texto = None
    h = INVALID_HANDLE
    try:
        # Abrir el buffer de pantalla ACTIVO de la consola.
        h = kernel32.CreateFileW("CONOUT$", GENERIC_READ | GENERIC_WRITE,
                                 FILE_SHARE_RW, None, OPEN_EXISTING, 0, None)
        if h == INVALID_HANDLE or h is None:
            return None

        info = CONSOLE_SCREEN_BUFFER_INFO()
        if not kernel32.GetConsoleScreenBufferInfo(h, ctypes.byref(info)):
            return None

        ancho = info.dwSize.X
        # Leer solo la zona visible (la ventana), de arriba a abajo.
        top    = info.srWindow.Top
        bottom = info.srWindow.Bottom
        lineas = []
        buf = ctypes.create_unicode_buffer(ancho + 1)
        leidos = wintypes.DWORD(0)
        for fila in range(top, bottom + 1):
            coord = COORD(0, fila)
            ok = kernel32.ReadConsoleOutputCharacterW(
                h, buf, ancho, coord, ctypes.byref(leidos))
            if ok:
                lineas.append(buf.value[:leidos.value])
        texto = "\n".join(lineas)
    finally:
        if h not in (None, INVALID_HANDLE):
            kernel32.CloseHandle(h)
        kernel32.FreeConsole()

    return texto


def estado_desde_texto(texto):
    """
    A partir del texto de la ventana decide:
      ('ahora', (x, y))  -> toca clic en (x, y)
      ('ahora', None)    -> toca clic pero no hay coordenadas
      ('espera', None)   -> hay ventana pero no es momento de clic
    """
    if not texto:
        return ("espera", None)
    mayus = texto.upper()
    es_ahora = all(clave in mayus for clave in CLAVES_AHORA)
    m = RE_XY.search(texto)
    xy = (int(m.group(1)), int(m.group(2))) if m else None
    if es_ahora:
        return ("ahora", xy)
    return ("espera", None)


def estado_desde_json():
    """Respaldo: lee coordenada.txt (misma fuente que alimenta la ventana)."""
    try:
        with open(ruta_json(), "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    if d.get("estado") == "mordida":
        if d.get("hay_xy"):
            return ("ahora", (int(d.get("x", 0)), int(d.get("y", 0))))
        return ("ahora", None)
    return ("espera", None)


def leer_senal():
    """
    Decide la senal actual usando la MISMA informacion que muestra la ventana.
      ('ahora', (x,y)) -> toca clic en (x,y)
      ('ahora', None)  -> toca clic pero sin coordenadas
      ('espera', None) -> hay datos pero no es momento de clic
      ('sin', None)    -> no hay ni archivo ni ventana (abre el detector)

    FUENTE PRINCIPAL: coordenada.txt (lo escribe el detector; es lo que lee la
    propia ventana, pero sin OCR ni enganches fragiles). Con guard de frescura:
    si el archivo esta viejo, no hay senal y NO se clica.
    RESPALDO: si no existe el archivo, se lee el texto de la ventana CMD.
    """
    ruta = ruta_json()
    if os.path.exists(ruta):
        try:
            fresco = (time.time() - os.path.getmtime(ruta)) <= FRESCURA_S
        except OSError:
            fresco = False
        if not fresco:
            return ("espera", None)        # datos viejos: el detector no corre
        s = estado_desde_json()
        return s if s is not None else ("espera", None)

    # Sin archivo: intentar leer la ventana por su texto.
    hwnd = hwnd_ventana_coordenadas()
    if hwnd:
        texto = leer_texto_consola(hwnd)
        if texto is not None:
            return estado_desde_texto(texto)
    return ("sin", None)


def dar_clic(x, y):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.02)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.03)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def log(msg):
    linea = time.strftime("%H:%M:%S") + "  " + msg
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(linea + "\n")
    except Exception:
        pass
    return linea


# ----------------------------------------------------------------------------
# Panel (interfaz)
# ----------------------------------------------------------------------------
class Panel:
    def __init__(self):
        self.activo = False          # arrancado / parado
        self.ya_clicado = False      # ya di el clic de este aviso?
        self.clic_programado = False # hay un clic con retardo en marcha?
        self.clic_en = 0.0           # instante (time.time) en que toca pulsar
        self.clic_xy = None          # coordenadas congeladas para ese clic
        self.delay_eleg = 0.0        # retardo elegido para el aviso actual
        self.clics = 0
        self.f8_prev = False
        self.f9_prev = False
        self._estado_prev = None     # para registrar cambios de estado

        self.root = tk.Tk()
        self.root.title("CLICKER AUTOMATICO")
        self.root.configure(bg="#111111")
        self.root.attributes("-topmost", True)
        self.root.geometry("340x290+40+40")
        self.root.resizable(False, False)

        # letrero de autoria, anclado SIEMPRE en la parte inferior
        tk.Label(self.root, text="Desarrollado por cuervo 49 ;)",
                 bg="#111111", fg="#f1c40f",
                 font=("Consolas", 10, "italic")).pack(side="bottom", pady=(4, 8))

        tk.Label(self.root, text="CLICKER  AUTOMATICO", bg="#111111",
                 fg="#dddddd", font=("Consolas", 12, "bold")).pack(pady=(10, 2))

        self.lbl_estado = tk.Label(self.root, text="PARADO", bg="#333333",
                                   fg="#ffffff", font=("Consolas", 16, "bold"),
                                   width=22, height=2)
        self.lbl_estado.pack(pady=6)

        self.lbl_info = tk.Label(self.root, text="Pulsa ARRANCAR (o F8)",
                                 bg="#111111", fg="#bbbbbb",
                                 font=("Consolas", 10))
        self.lbl_info.pack(pady=2)

        self.lbl_clics = tk.Label(self.root, text="Clics dados: 0",
                                  bg="#111111", fg="#8fd98f",
                                  font=("Consolas", 10))
        self.lbl_clics.pack(pady=2)

        barra = tk.Frame(self.root, bg="#111111")
        barra.pack(pady=10)
        self.btn = tk.Button(barra, text="ARRANCAR", width=12, height=1,
                             font=("Consolas", 11, "bold"),
                             bg="#1f8b3a", fg="white", command=self.toggle)
        self.btn.pack(side="left", padx=5)
        tk.Button(barra, text="SALIR", width=8, height=1,
                  font=("Consolas", 11, "bold"), bg="#8b1f1f", fg="white",
                  command=self.salir).pack(side="left", padx=5)

        self.root.bind("<Escape>", lambda e: self.parar())
        self.root.protocol("WM_DELETE_WINDOW", self.salir)
        self.root.after(INTERVALO_MS, self.tick)

    # --- controles ---
    def toggle(self):
        self.parar() if self.activo else self.arrancar()

    def arrancar(self):
        self.activo = True
        self.ya_clicado = False
        self.clic_programado = False
        self.btn.configure(text="PARAR", bg="#8b6b1f")
        log("ARRANCADO")

    def parar(self):
        self.activo = False
        self.clic_programado = False      # cancela cualquier clic pendiente
        self.btn.configure(text="ARRANCAR", bg="#1f8b3a")
        self.pinta("PARADO", "#333333", "Pulsa ARRANCAR (o F8)")
        log("PARADO")

    def salir(self):
        log("SALIR")
        try:
            self.root.destroy()
        except Exception:
            pass

    def pinta(self, estado, color, info=None):
        self.lbl_estado.configure(text=estado, bg=color)
        if info is not None:
            self.lbl_info.configure(text=info)

    # --- teclas globales (F8 arranca/para, F9 parada total) ---
    def revisar_teclas(self):
        f8 = bool(user32.GetAsyncKeyState(VK_F8) & 0x8000)
        if f8 and not self.f8_prev:
            self.toggle()
        self.f8_prev = f8
        f9 = bool(user32.GetAsyncKeyState(VK_F9) & 0x8000)
        if f9 and not self.f9_prev:
            self.parar()
        self.f9_prev = f9

    # --- bucle principal ---
    def tick(self):
        try:
            self.revisar_teclas()

            if not self.activo:
                self.root.after(INTERVALO_MS, self.tick)
                return

            # (1) Si hay un clic con retardo en marcha, atenderlo primero.
            #     No bloquea: solo mira si ya toca pulsar.
            if self.clic_programado:
                rem = self.clic_en - time.time()
                if rem > 0:
                    self.pinta(f"CLIC EN {rem:0.1f}s", "#b9770e",
                               f"Senal detectada en {self.clic_xy}, retardo "
                               f"{self.delay_eleg:0.2f}s")
                    self.root.after(INTERVALO_MS, self.tick)
                    return
                # Ya toca: congelado el objetivo, pulsamos.
                dar_clic(*self.clic_xy)
                self.clics += 1
                self.ya_clicado = True
                self.clic_programado = False
                self.lbl_clics.configure(text=f"Clics dados: {self.clics}")
                msg = log(f"CLIC en {self.clic_xy}  (retardo {self.delay_eleg:0.2f}s)")
                self.pinta(f"CLIC {self.clic_xy}", "#c0392b", msg)
                self.root.after(INTERVALO_MS, self.tick)
                return

            estado, xy = leer_senal()

            # registra cada cambio de estado (util para depurar)
            if estado != self._estado_prev:
                log(f"estado -> {estado} xy={xy}")
                self._estado_prev = estado

            if estado == "sin":
                self.pinta("SIN SENAL", "#555555",
                           "Abre el detector / la ventana de coordenadas")
                self.ya_clicado = False
                self.root.after(INTERVALO_MS, self.tick)
                return

            if estado == "ahora" and xy is not None:
                if not self.ya_clicado:
                    # Programa el clic con un retardo HUMANO aleatorio.
                    self.delay_eleg = random.uniform(RETARDO_MIN, RETARDO_MAX)
                    self.clic_xy = xy
                    self.clic_en = time.time() + self.delay_eleg
                    self.clic_programado = True
                    log(f"SENAL en {xy} -> clic programado en {self.delay_eleg:0.2f}s")
                    self.pinta(f"SENAL! {self.delay_eleg:0.1f}s", "#b9770e",
                               f"Objetivo {xy}, dando clic humano...")
                else:
                    self.pinta("CLIC HECHO", "#7d2a20",
                               f"Esperando el siguiente aviso  (clics: {self.clics})")
            elif estado == "ahora" and xy is None:
                self.pinta("AVISO SIN X/Y", "#8a6d1f",
                           "Toca clic pero la ventana no da coordenadas")
                self.ya_clicado = False
            else:
                self.ya_clicado = False            # re-armar para el proximo
                self.pinta("VIGILANDO", "#1f6f8b",
                           "Esperando la senal de clic...")
        except Exception as e:
            self.pinta("ERROR", "#8b1f1f", str(e)[:40])
            log("ERROR: " + repr(e))

        self.root.after(INTERVALO_MS, self.tick)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    Panel().run()
