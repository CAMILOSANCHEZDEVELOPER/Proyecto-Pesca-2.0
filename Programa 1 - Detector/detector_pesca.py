# -*- coding: utf-8 -*-
"""
==========================================================
   PROYECTO PESCA WOW  -  TODO EN UNO
   Desarrollado por CUERVO 49 ;)
==========================================================
Un solo programa, un solo panel. Hace TODO:

  OIDO (audio del sistema)    -> detecta CUANDO muerde el pez.
  OJO  (vision de la boya)    -> localiza DONDE esta el cebo (sigue la boya roja).
  AUTO-LANZAR (tecla 1)       -> lanza la cana sola.
  AUTO-CLIC                   -> al morder, hace el clic sobre la boya por ti.

No toca el juego por dentro: solo lee pixeles/sonido y envia tecla 1 y clic.

Requisitos en WoW (una sola vez, en el chat del juego):
  /console Sound_EnableSoundWhenGameIsInBG 1
  Sube el volumen de efectos del juego.

Ademas:
  - CERRAR Edge: cada 3 s cierra Microsoft Edge si esta abierto.
  - El panel y la ventana del OJO quedan SIEMPRE encima y a la izquierda,
    para dejar ver el juego al lado.

Controles (botones del panel o teclado):
  espacio = auto-lanzar on/off     k = auto-clic on/off     c = lanzar ya
  e = cerrar Edge on/off    w = re-aprender agua    r = re-elegir zona
  p = pausa    b = pitido    q/ESC = salir
"""

import os
import csv
import math
import time
import json
import random
import threading
import ctypes
from ctypes import wintypes
from collections import deque
from datetime import datetime

import numpy as np
import cv2
import mss

try:
    import winsound
    HAS_SOUND = True
except Exception:
    HAS_SOUND = False

try:
    import soundcard as sc
    import warnings
    warnings.filterwarnings("ignore")
    HAS_AUDIO = True
except Exception:
    HAS_AUDIO = False

AUTOR = "CUERVO 49 ;)"
AQUI = os.path.dirname(os.path.abspath(__file__))
ROI_FILE = os.path.join(AQUI, "roi.json")
CSV_LOG = os.path.join(AQUI, "registro_pesca.csv")
HIST_FILE = os.path.join(AQUI, "historial.csv")
HORARIO_FILE = os.path.join(AQUI, "horario.txt")
TECLA_PESCA_VK = 0x31             # tecla "1"
TECLA_PESCA_SCAN = 0x02
TITULO_JUEGO = "World of Warcraft"
ESPERA_TRAS_MORDIDA = 5.0        # ventana de la mordida (hay que clicar dentro)
DURACION_TIRADA = 31.0           # seg que dura una tirada sin mordida
SORDO_TRAS_LANZAR = 2.5          # seg sin oir tras lanzar (el cebo tambien chapotea)
MUESTRA_CADA = 0.2               # seg entre muestras del agua para el ojo
ROJO_PX = 25                     # un pixel es "rojo de boya" si R-max(G,B) supera esto
ROJO_MIN_PX = 4                  # minimo de pixeles rojos para aceptar el candidato
RETARDO_CLIC = (0.6, 1.6)        # retardo HUMANO aleatorio antes del clic (seg)


# ----------------------------------------------------- teclado / foco / clic
def _traer_al_frente(hwnd):
    u = ctypes.windll.user32
    k = ctypes.windll.kernel32
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, 9)
    fg = u.GetForegroundWindow()
    cur = k.GetCurrentThreadId()
    tgt = u.GetWindowThreadProcessId(hwnd, None)
    fgt = u.GetWindowThreadProcessId(fg, None)
    try:
        u.AttachThreadInput(cur, tgt, True)
        u.AttachThreadInput(cur, fgt, True)
        u.BringWindowToTop(hwnd)
        u.SetForegroundWindow(hwnd)
    finally:
        u.AttachThreadInput(cur, tgt, False)
        u.AttachThreadInput(cur, fgt, False)


def enfocar_juego():
    hwnd = ctypes.windll.user32.FindWindowW(None, TITULO_JUEGO)
    if hwnd:
        _traer_al_frente(hwnd)
    return hwnd


def lanzar_cebo():
    """Enfoca el juego y pulsa la tecla de pescar. Devuelve True solo si el juego
    quedo al frente, para nunca escribir la tecla en otro programa."""
    hwnd = enfocar_juego()
    if not hwnd:
        return False
    time.sleep(0.4)
    u = ctypes.windll.user32
    if u.GetForegroundWindow() != hwnd:
        return False
    u.keybd_event(TECLA_PESCA_VK, TECLA_PESCA_SCAN, 0, 0)
    time.sleep(0.08)
    u.keybd_event(TECLA_PESCA_VK, TECLA_PESCA_SCAN, 0x0002, 0)
    return True


def mover_humano(x, y):
    """Lleva el raton hasta (x, y) con una curva y tiempos aleatorios: cada
    movimiento es distinto (no linea recta, no dos iguales)."""
    u = ctypes.windll.user32
    pt = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(pt))
    x0, y0 = pt.x, pt.y
    dist = max(1.0, math.hypot(x - x0, y - y0))
    pasos = int(min(60, max(12, dist / 12))) + random.randint(-3, 5)
    pasos = max(8, pasos)
    # punto de control de una curva Bezier, desviado a un lado al azar
    mx, my = (x0 + x) / 2.0, (y0 + y) / 2.0
    desv = dist * random.uniform(0.08, 0.22)
    ang = math.atan2(y - y0, x - x0) + math.pi / 2 * random.choice((-1, 1))
    cxp, cyp = mx + math.cos(ang) * desv, my + math.sin(ang) * desv
    for i in range(1, pasos + 1):
        t = i / pasos
        te = t * t * (3 - 2 * t)                 # suavizado (acelera y frena)
        bx = (1 - te) ** 2 * x0 + 2 * (1 - te) * te * cxp + te ** 2 * x
        by = (1 - te) ** 2 * y0 + 2 * (1 - te) * te * cyp + te ** 2 * y
        if i < pasos:                            # pequeno temblor, menos al final
            bx += random.uniform(-1.2, 1.2)
            by += random.uniform(-1.2, 1.2)
        u.SetCursorPos(int(round(bx)), int(round(by)))
        time.sleep(random.uniform(0.006, 0.018))


def dar_clic(x, y):
    """Se acerca a (x, y) de forma humana y da UN clic izquierdo (DPI-aware)."""
    mover_humano(x, y)
    u = ctypes.windll.user32
    time.sleep(random.uniform(0.03, 0.12))
    u.mouse_event(0x0002, 0, 0, 0, 0)   # LEFTDOWN
    time.sleep(random.uniform(0.04, 0.11))
    u.mouse_event(0x0004, 0, 0, 0, 0)   # LEFTUP


def zona_por_defecto():
    """Zona de agua frente al personaje, calculada desde la ventana del juego."""
    u = ctypes.windll.user32
    hwnd = u.FindWindowW(None, TITULO_JUEGO)
    if not hwnd or u.IsIconic(hwnd):
        return None
    rc, pt = wintypes.RECT(), wintypes.POINT(0, 0)
    u.GetClientRect(hwnd, ctypes.byref(rc))
    u.ClientToScreen(hwnd, ctypes.byref(pt))
    if rc.right < 640 or rc.bottom < 480:
        return None
    return {"left": pt.x + int(rc.right * 0.37), "top": pt.y + int(rc.bottom * 0.24),
            "width": int(rc.right * 0.28), "height": int(rc.bottom * 0.23)}


def elegir_zona(sct, mon):
    """Trae el juego al frente y deja arrastrar un recuadro sobre el agua."""
    if enfocar_juego():
        time.sleep(0.8)
    titulo = "Elige la ZONA DE AGUA (arrastra y Enter)"
    full = np.array(sct.grab(mon))[:, :, :3]
    x, y, w, h = cv2.selectROI(titulo, full, False, False)
    cv2.destroyWindow(titulo)
    if w == 0 or h == 0:
        return None
    return {"left": mon["left"] + int(x), "top": mon["top"] + int(y),
            "width": int(w), "height": int(h)}


def beep_async(on):
    if on and HAS_SOUND:
        threading.Thread(target=lambda: winsound.Beep(1150, 200), daemon=True).start()


def poner_encima(titulo):
    """Mantiene una ventana de OpenCV SIEMPRE por encima del juego (sin moverla).
    Los tipos se declaran para que HWND_TOPMOST (-1) no se trunque en 64 bits."""
    u = ctypes.windll.user32
    u.FindWindowW.restype = wintypes.HWND
    u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, ctypes.c_int,
                               wintypes.UINT]
    hwnd = u.FindWindowW(None, titulo)
    if hwnd:
        HWND_TOPMOST = wintypes.HWND(-1)
        # SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
        u.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)


# ----------------------------------------------- cierra Microsoft Edge
def _nombre_proceso(pid):
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(260)
        n = wintypes.DWORD(260)
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return buf.value
        return ""
    finally:
        k.CloseHandle(h)


def cerrar_ventanas_edge():
    """Cierra TODAS las ventanas visibles de Microsoft Edge igual que al pulsar
    la X (cierre limpio). Asi Edge NO marca 'fallo' ni restaura/acumula ventanas
    al reabrir, que era lo que dejaba decenas de ventanas. Devuelve cuantas cerro."""
    u = ctypes.windll.user32
    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    cerradas = [0]

    def visita(hwnd, _):
        if not u.IsWindowVisible(hwnd) or u.GetWindowTextLengthW(hwnd) == 0:
            return True                         # oculta o sin titulo: de fondo
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if _nombre_proceso(pid.value).lower().endswith("msedge.exe"):
            u.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE (como la X)
            cerradas[0] += 1
        return True

    u.EnumWindows(CB(visita), 0)
    return cerradas[0]


class CierraEdge(threading.Thread):
    """Cada 3 s cierra Microsoft Edge (sus ventanas) si esta abierto. Uso
    pensado: lo dejas abierto, cierras AnyDesk y un par de segundos despues este
    hilo lo cierra por ti. No necesita permisos de administrador. Arranca en
    OFF: no toca Edge hasta que lo enciendas con el boton 'CERRAR Edge' o 'e'."""
    def __init__(self):
        super().__init__(daemon=True)
        self.vivo = True
        self.on = False

    def run(self):
        while self.vivo:
            if self.on:
                try:
                    cerrar_ventanas_edge()
                except Exception:
                    pass
            time.sleep(3.0)

    def parar(self):
        self.vivo = False


# ------------------------------------------------- OIDO: hilo de audio
class EscuchaMordida(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.SR, self.BLK = 44100, 1024
        self.base = deque(maxlen=60)
        self.band = self.peak = 0.0
        self.umbral = 0.9
        self.mordida_t = self.ultimo = 0.0
        self.racha = 0
        self.vivo = True
        self.ok = HAS_AUDIO

    def run(self):
        if not HAS_AUDIO:
            return
        try:
            spk = sc.default_speaker()
            mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
            with mic.recorder(samplerate=self.SR, blocksize=self.BLK) as rec:
                while self.vivo:
                    d = rec.record(numframes=self.BLK)
                    mono = d.mean(axis=1) if d.ndim > 1 else d
                    if mono.size == 0:
                        continue
                    peak = float(np.max(np.abs(mono)))
                    sp = np.abs(np.fft.rfft(mono * np.hanning(len(mono))))
                    fr = np.fft.rfftfreq(len(mono), 1.0 / self.SR)
                    band = float(np.mean(sp[(fr >= 1000) & (fr <= 5000)]))
                    self.band, self.peak = band, peak
                    mu = np.median(self.base) if len(self.base) >= 10 else 0.3
                    ahora = time.time()
                    alto = band > max(self.umbral, mu * 2.3) and peak > 0.10
                    self.racha = self.racha + 1 if alto else 0
                    if self.racha >= 3 and ahora - self.ultimo > 3.0:
                        self.ultimo = self.mordida_t = ahora
                    self.base.append(band)
        except Exception as e:
            self.ok = False
            print("[audio] error:", e)

    def parar(self):
        self.vivo = False


# ------------------------------------------------- OJO: deteccion de la boya
def detectar_anzuelo(antes, despues, cfg):
    """Busca la BOYA ROJA que aparecio en el agua tras lanzar. 'antes' da el rango
    normal de cada pixel (olas incluidas); lo nuevo y ROJO es el cebo. Devuelve
    (centro_del_cuerpo_rojo, caja) o (None, None)."""
    lo = np.min(antes, axis=0).astype(np.int16)
    hi = np.max(antes, axis=0).astype(np.int16)
    act = np.median(np.stack(despues), axis=0).astype(np.int16)
    # MODO NOCTURNO: de noche el agua y la boya son mas oscuras y menos rojas;
    # bajamos los umbrales segun el brillo medio de la escena para no quedarnos
    # ciegos (de dia brillo ~120+, de noche ~20-60).
    brillo = float(np.mean(act))
    f = float(np.clip(brillo / 120.0, 0.4, 1.0))
    umbral_c = max(6, int(cfg["contraste"] * f))
    rojo_px = max(8, int(ROJO_PX * f))
    dif = np.maximum(np.maximum(act - hi, lo - act), 0).max(axis=2).astype(np.uint8)
    mask = (dif > umbral_c).astype(np.uint8) * 255
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k, iterations=2)
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    alto, ancho = mask.shape
    mejor, mscore = (None, None), 0.0
    for c in cnts:
        x, y, w, h = cv2.boundingRect(c)
        if not cfg["area_min"] <= w * h <= cfg["area_max"]:
            continue
        if x <= 1 or y <= 1 or x + w >= ancho - 1 or y + h >= alto - 1:
            continue                      # pegado al borde: no es el anzuelo
        if max(w, h) / max(1, min(w, h)) > 5.0:
            continue
        # mss entrega BGR (R=canal 2). El agua da rojez ~0; la boya, decenas.
        caja = act[y:y + h, x:x + w]
        roj = np.clip(caja[..., 2] - np.maximum(caja[..., 1], caja[..., 0]), 0, None)
        mask_roj = roj > rojo_px
        rojos = int(mask_roj.sum())
        if rojos < ROJO_MIN_PX:
            continue                      # sin rojo = ondas/reflejos, NO el cebo
        score = float(dif[y:y + h, x:x + w].sum()) * (1.0 + rojos * 0.1)
        if score > mscore:
            # centro = centroide de los PIXELES ROJOS (cuerpo de la boya), no el
            # centro del blob (incluye la antena oscura y desviaba el clic ~30 px).
            ys, xs = np.nonzero(mask_roj)
            cx, cy = x + int(round(xs.mean())), y + int(round(ys.mean()))
            mscore, mejor = score, ((cx, cy), (x, y, w, h))
    return mejor


def confirmar_estable(buf, radio=18, minimo=3):
    """Coordenada SOLO si las ultimas detecciones estan juntas (la boya se queda
    quieta; el ruido del agua salta de sitio)."""
    pts = [p for p in buf if p is not None]
    if len(pts) < minimo:
        return None
    pts = pts[-minimo:]
    mx = int(np.median([p[0] for p in pts]))
    my = int(np.median([p[1] for p in pts]))
    if all(np.hypot(p[0] - mx, p[1] - my) <= radio for p in pts):
        return (mx, my)
    return None


# ------------------------------------------------- PANEL de control (Tkinter)
# Botones NATIVOS: el clic SIEMPRE llega. El panel viejo era de OpenCV, que
# recreaba su ventana en cada frame (por eso "revivia" al cerrarla) y perdia
# los clics de los botones. Cerrar este panel = salir del programa de verdad.
EYE_WIN = "Ojo+Oido de la IA - Pesca"


class Panel:
    def __init__(self, est, on_accion, on_toggle_clic, on_toggle_edge, on_cerrar):
        import tkinter as tk
        self.est = est
        self.root = tk.Tk()
        self.root.title("PROYECTO PESCA WOW - Panel")
        self.root.configure(bg="#1e1e1e")
        self.root.geometry("+0+0")
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", on_cerrar)

        def boton(parent, texto, color, cmd, w=11):
            return tk.Button(parent, text=texto, command=cmd, width=w,
                             bg=color, fg="white", activebackground=color,
                             activeforeground="white", font=("Segoe UI", 11, "bold"),
                             relief="flat", bd=0, height=2)

        f1 = tk.Frame(self.root, bg="#1e1e1e"); f1.pack(padx=8, pady=(8, 2), fill="x")
        boton(f1, "INICIAR", "#2aa52a", lambda: on_accion("INICIAR")).pack(side="left", padx=3)
        boton(f1, "DETENER", "#c43b3b", lambda: on_accion("DETENER")).pack(side="left", padx=3)
        boton(f1, "REINICIAR", "#2b7fd4", lambda: on_accion("REINICIAR")).pack(side="left", padx=3)
        boton(f1, "APAGAR", "#555555", on_cerrar).pack(side="left", padx=3)

        f2 = tk.Frame(self.root, bg="#1e1e1e"); f2.pack(padx=8, pady=2, fill="x")
        self.b_clic = boton(f2, "AUTO-CLIC: ON", "#2aa52a", on_toggle_clic, w=16)
        self.b_clic.pack(side="left", padx=3)
        self.b_edge = boton(f2, "CERRAR Edge: OFF", "#555555", on_toggle_edge, w=18)
        self.b_edge.pack(side="left", padx=3)
        boton(f2, "LANZAR YA", "#b5792a", lambda: on_accion("LANZAR"), w=11).pack(side="left", padx=3)

        self.lbl_estado = tk.Label(self.root, bg="#1e1e1e", fg="#5fd65f",
                                   font=("Segoe UI", 10, "bold"), anchor="w")
        self.lbl_estado.pack(padx=10, pady=(6, 0), fill="x")
        self.lbl_linea = tk.Label(self.root, bg="#1e1e1e", fg="#ffbf00",
                                  font=("Segoe UI", 10), anchor="w")
        self.lbl_linea.pack(padx=10, fill="x")

        f3 = tk.Frame(self.root, bg="#1e1e1e"); f3.pack(padx=10, pady=4, fill="x")
        tk.Label(f3, text="Sensib sonido", bg="#1e1e1e", fg="#8ab4ff",
                 font=("Segoe UI", 9)).pack(side="left")
        self.sld_sensib = tk.Scale(f3, from_=20, to=300, orient="horizontal",
                                   bg="#1e1e1e", fg="white", length=230,
                                   highlightthickness=0, troughcolor="#333")
        self.sld_sensib.set(est["sensib"]); self.sld_sensib.pack(side="left", padx=6)

        self.canvas = tk.Canvas(self.root, width=440, height=16, bg="#111",
                                highlightthickness=0)
        self.canvas.pack(padx=10, pady=(0, 2))
        self.barra = self.canvas.create_rectangle(0, 0, 0, 16, fill="#ffb400", width=0)
        self.marca = self.canvas.create_line(0, 0, 0, 16, fill="#ff2b2b", width=2)

        tk.Label(self.root, text=AUTOR, bg="#1e1e1e", fg="#ffbf00",
                 font=("Segoe UI", 9)).pack(pady=(0, 6))

    def refrescar(self):
        e = self.est
        self.b_clic.config(text="AUTO-CLIC: ON" if e["auto_clic"] else "AUTO-CLIC: OFF",
                           bg="#2aa52a" if e["auto_clic"] else "#555555")
        self.b_edge.config(text="CERRAR Edge: ON" if e["cerrar_edge"] else "CERRAR Edge: OFF",
                           bg="#2aa52a" if e["cerrar_edge"] else "#555555")
        estado = "ACTIVO" if e["activo"] else "DETENIDO"
        self.lbl_estado.config(
            text=f"Estado: {estado}    auto-lanzar: {'ON' if e['auto'] else 'OFF'}"
                 f"    oido: {'ON' if e['oido'] else 'OFF'}    clics: {e['clics']}",
            fg="#5fd65f" if e["activo"] else "#ff6b6b")
        self.lbl_linea.config(text=e["linea"])
        e["sensib"] = self.sld_sensib.get()
        niv = min(1.0, e["banda"] / 3.0)
        self.canvas.coords(self.barra, 0, 0, int(440 * niv), 16)
        ux = int(440 * min(1.0, e["umbral"] / 3.0))
        self.canvas.coords(self.marca, ux, 0, ux, 16)


def en_horario():
    try:
        txt = open(HORARIO_FILE, encoding="utf-8").read().strip()
        a, b = (s.strip() for s in txt.split("-"))
        return a <= datetime.now().strftime("%H:%M") <= b
    except Exception:
        return True


def cargar_historico():
    total = sesiones = 0
    try:
        with open(HIST_FILE, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                total += int(row.get("lanzamientos", 0))
                sesiones += 1
    except Exception:
        pass
    return total, sesiones


def main():
    # pixeles reales para el clic (igual escala que la vision)
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    print(__doc__)
    if not HAS_AUDIO:
        print("[!] Falta 'soundcard'. Solo ira la vision.")

    sct = mss.mss()
    mon = sct.monitors[0]

    bbox = None
    if os.path.exists(ROI_FILE):
        try:
            with open(ROI_FILE) as f:
                bbox = json.load(f)
            if bbox["width"] < 150 or bbox["height"] < 100:
                print("[zona] la zona guardada es muy pequena; uso la automatica")
                bbox = None
        except Exception:
            bbox = None
    if bbox is None:
        bbox = zona_por_defecto() or elegir_zona(sct, mon)
        if bbox is None:
            print("Sin zona. Fin."); return
        with open(ROI_FILE, "w") as f:
            json.dump(bbox, f)

    cv2.namedWindow(EYE_WIN, cv2.WINDOW_NORMAL)
    cv2.moveWindow(EYE_WIN, 0, 392)          # a la izquierda, debajo del panel
    cv2.imshow(EYE_WIN, np.zeros((bbox["height"], bbox["width"], 3), np.uint8))
    cv2.waitKey(1)
    top_t = 0.0

    if not os.path.exists(CSV_LOG):
        csv.writer(open(CSV_LOG, "w", newline="", encoding="utf-8")).writerow(
            ["hora", "evento", "x", "y"])

    def registrar(ev, x, y):
        csv.writer(open(CSV_LOG, "a", newline="", encoding="utf-8")).writerow(
            [time.strftime("%H:%M:%S"), ev, x, y])

    oido = EscuchaMordida()
    oido.start()
    cierra_edge = CierraEdge()      # cierra Microsoft Edge cada 3 s
    cierra_edge.start()

    est = {"activo": True, "auto": True, "auto_clic": True, "cerrar_edge": False,
           "accion": None, "parar": False, "oido": False, "clics": 0,
           "linea": "Arrancando...", "banda": 0.0, "umbral": 0.9, "sensib": 90}

    lanz_sesion = 0
    total_hist, sesiones_hist = cargar_historico()
    periodo = {"inicio": None}

    def abrir_periodo():
        if periodo["inicio"] is None:
            periodo["inicio"] = datetime.now()

    def cerrar_periodo():
        nonlocal lanz_sesion, total_hist, sesiones_hist
        if periodo["inicio"] is None:
            return
        fin = datetime.now()
        nuevo = not os.path.exists(HIST_FILE)
        with open(HIST_FILE, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if nuevo:
                w.writerow(["inicio", "fin", "duracion", "lanzamientos"])
            w.writerow([periodo["inicio"].strftime("%Y-%m-%d %H:%M:%S"),
                        fin.strftime("%Y-%m-%d %H:%M:%S"),
                        str(fin - periodo["inicio"]).split(".")[0], lanz_sesion])
        total_hist += lanz_sesion
        sesiones_hist += 1
        periodo["inicio"] = None
        lanz_sesion = 0

    # --------------- BUCLE de pesca (hilo aparte: el panel NUNCA se bloquea,
    # asi el casteo/clic de ~1 s no congela los botones ni se pierden clics)
    def bucle():
        nonlocal lanz_sesion, top_t
        activo = AUTOCAST = True
        estado, t_estado = "lanzar", time.time()
        coord = None
        alerta_hasta = muestra_t = 0.0
        antes = deque(maxlen=20)
        despues = deque(maxlen=6)
        estables = deque(maxlen=8)
        aviso = ""
        beep_on = True
        pausado = False
        clic_pending = False
        clic_at = 0.0
        clic_xy = None
        clics = 0
        bbox2 = dict(bbox)

        abrir_periodo()

        while not est["parar"]:
            acc = est["accion"]
            est["accion"] = None
            if acc == "INICIAR":
                activo, AUTOCAST, estado, t_estado = True, True, "lanzar", time.time()
                abrir_periodo()
            elif acc == "DETENER":
                activo = AUTOCAST = False
                clic_pending = False
                estado, coord = "lanzar", None
                antes.clear(); despues.clear(); estables.clear()
                cerrar_periodo()
            elif acc == "REINICIAR":
                coord, estado, t_estado = None, "lanzar", time.time()
                activo = AUTOCAST = True
                antes.clear(); despues.clear(); estables.clear()
                abrir_periodo()
            elif acc == "LANZAR":
                if lanzar_cebo():
                    lanz_sesion += 1
                    estado, t_estado, coord = "esperar", time.time(), None
                    estables.clear(); despues.clear()
            elif acc == "ZONA":
                nueva = elegir_zona(sct, mon)
                if nueva:
                    bbox2 = nueva
                    with open(ROI_FILE, "w") as f:
                        json.dump(bbox2, f)
                    antes.clear(); despues.clear(); estables.clear()
                    estado, t_estado, coord = "lanzar", time.time(), None

            auto_clic = est["auto_clic"]
            oido.umbral = max(0.2, est["sensib"] / 100.0)
            cfg = {"contraste": 25, "area_min": 40, "area_max": 4000}

            if not pausado:
                frame = np.array(sct.grab(bbox2))[:, :, :3]
                vista = frame.copy()
                ahora = time.time()
                permitido = activo and en_horario()

                muestra = ahora - muestra_t >= MUESTRA_CADA
                if muestra:
                    muestra_t = ahora

                if estado == "lanzar":
                    if muestra:
                        antes.append(frame.copy())
                    if permitido and len(antes) >= 12 and ahora >= t_estado:
                        if not AUTOCAST or lanzar_cebo():
                            aviso = ""
                            if AUTOCAST:
                                lanz_sesion += 1
                            estado, t_estado, coord = "esperar", time.time(), None
                            estables.clear(); despues.clear()
                        else:
                            aviso = "sin_juego"
                            t_estado = ahora + 5

                elif estado == "esperar":
                    pasado = ahora - t_estado
                    # SIGUE la boya en tiempo real (deriva con el agua)
                    if muestra and pasado > 2.0 and len(antes) >= 12:
                        despues.append(frame.copy())
                        if len(despues) == despues.maxlen:
                            center, caja = detectar_anzuelo(antes, despues, cfg)
                            estables.append(center)
                            firme = confirmar_estable(estables)
                            if firme is not None:
                                nueva = (bbox2["left"] + firme[0], bbox2["top"] + firme[1])
                                if coord is None:
                                    registrar("cebo_cayo", *nueva)
                                coord = nueva

                    if activo and oido.mordida_t > t_estado + SORDO_TRAS_LANZAR:
                        estado, t_estado = "mordida", ahora
                        alerta_hasta = ahora + ESPERA_TRAS_MORDIDA
                        beep_async(beep_on)
                        registrar("mordida", *(coord or ("", "")))
                        print("[OIDO] MORDIDA")
                        if auto_clic and coord is not None:
                            clic_pending = True
                            clic_xy = coord
                            clic_at = ahora + random.uniform(*RETARDO_CLIC)
                    elif pasado > DURACION_TIRADA:
                        estado, t_estado, coord = "lanzar", ahora, None
                        antes.clear()

                elif estado == "mordida" and ahora > alerta_hasta:
                    estado, t_estado, coord = "lanzar", ahora, None
                    clic_pending = False
                    antes.clear()

                # --- ejecutar el auto-clic pendiente (solo si sigue activo) ---
                if clic_pending and time.time() >= clic_at:
                    if activo:
                        dar_clic(*clic_xy)
                        clics += 1
                        print(f"[clic] {clic_xy}  (#{clics})")
                    clic_pending = False

                # --- dibujo del ojo ---
                if coord is not None:
                    cv2.circle(vista, (coord[0] - bbox2["left"], coord[1] - bbox2["top"]),
                               14, (0, 230, 0), 2)
                    cv2.putText(vista, f"cebo: {coord}", (8, 22),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 230, 0), 1)
                else:
                    cv2.putText(vista, "buscando boya...", (8, 22),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 255), 1)
                if ahora < alerta_hasta:
                    if int(ahora * 6) % 2 == 0:
                        cv2.rectangle(vista, (2, 2), (vista.shape[1] - 2,
                                      vista.shape[0] - 2), (0, 0, 255), 8)
                    cv2.putText(vista, "MORDIDA!", (8, vista.shape[0] - 14),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
                cv2.putText(vista, f"PROYECTO PESCA WOW - {AUTOR}", (8, vista.shape[0] - 40),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 215, 255), 1)
                try:
                    cv2.imshow(EYE_WIN, vista)
                except Exception:
                    pass

            # --- linea de estado para el panel ---
            if not activo:
                linea = "DETENIDO - pulsa INICIAR"
            elif aviso == "sin_juego":
                linea = "No encuentro WoW al frente (abrelo)"
            elif estado == "mordida":
                linea = f">>> MORDIDA  clic en {coord}" if coord else ">>> MORDIDA"
            elif estado == "lanzar":
                linea = "Preparando lanzamiento..."
            elif coord is not None:
                linea = f"Cebo en {coord}  (esperando mordida)"
            else:
                linea = "Buscando la boya..."

            est["activo"] = activo; est["auto"] = AUTOCAST
            est["clics"] = clics; est["linea"] = linea
            est["banda"] = oido.band; est["umbral"] = oido.umbral
            est["oido"] = oido.ok

            # mantener el OJO siempre encima del juego (cada 3 s basta)
            if time.time() - top_t > 3.0:
                poner_encima(EYE_WIN)
                top_t = time.time()

            t = cv2.waitKey(1) & 0xFF
            if t in (ord('q'), 27):
                est["parar"] = True
            elif t == ord(' '):
                AUTOCAST = not AUTOCAST
            elif t == ord('k'):
                est["auto_clic"] = not est["auto_clic"]
            elif t == ord('e'):
                est["cerrar_edge"] = not est["cerrar_edge"]
                cierra_edge.on = est["cerrar_edge"]
            elif t == ord('c'):
                if lanzar_cebo():
                    lanz_sesion += 1
                    estado, t_estado, coord = "esperar", time.time(), None
                    estables.clear(); despues.clear()
            elif t == ord('w'):
                antes.clear()
            elif t == ord('r'):
                est["accion"] = "ZONA"
            elif t == ord('p'):
                pausado = not pausado
            elif t == ord('b'):
                beep_on = not beep_on

            # el usuario cerro la ventana del OJO -> salir de todo
            try:
                if cv2.getWindowProperty(EYE_WIN, cv2.WND_PROP_VISIBLE) < 1:
                    est["parar"] = True
            except Exception:
                pass

        cerrar_periodo()
        oido.parar()
        cierra_edge.parar()
        try:
            cv2.destroyAllWindows()
            cv2.waitKey(1)
        except Exception:
            pass
        print("Fin.  -  PROYECTO PESCA WOW por", AUTOR)

    # --------------- PANEL de control (hilo principal, botones nativos)
    def on_accion(a):
        est["accion"] = a

    def on_toggle_clic():
        est["auto_clic"] = not est["auto_clic"]

    def on_toggle_edge():
        est["cerrar_edge"] = not est["cerrar_edge"]
        cierra_edge.on = est["cerrar_edge"]

    def on_cerrar():
        est["parar"] = True

    panel = Panel(est, on_accion, on_toggle_clic, on_toggle_edge, on_cerrar)
    hilo = threading.Thread(target=bucle, daemon=True)
    hilo.start()

    def tic():
        panel.refrescar()
        if est["parar"] and not hilo.is_alive():
            panel.root.destroy()
            return
        panel.root.after(100, tic)

    panel.root.after(100, tic)
    panel.root.mainloop()
    est["parar"] = True
    hilo.join(timeout=3.0)


if __name__ == "__main__":
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "ProyectoPescaWow")
    if ctypes.windll.kernel32.GetLastError() == 183:
        print("El programa ya esta abierto.")
    else:
        main()
