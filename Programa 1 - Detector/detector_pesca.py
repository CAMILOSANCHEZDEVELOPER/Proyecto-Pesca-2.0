# -*- coding: utf-8 -*-
"""
==========================================================
   DETECTOR DE PESCA  -  "El ojo y el oido de la IA"
   PROYECTO PESCA WOW
   Desarrollado por CUERVO 49 ;)
==========================================================
Demostracion pedagogica (supervisada) de percepcion multimodal.

Con los graficos nuevos la mordida ya NO hace espuma visible: el anzuelo
solo se hunde un poco. Por eso la senal fiable es el SONIDO del chapoteo.
El programa combina dos sentidos y lanza el cebo solo:

  OIDO (audio del sistema)   -> detecta CUANDO muerde el pez (la alerta).
  OJO  (vision, zona de agua)-> estima DONDE esta el anzuelo (la coordenada).
  Tecla 1 (auto)             -> lanza el cebo.

EL CLIC para sacar el pez lo das TU. Ese es el paso con destreza y por eso
esto NO es un bot: el programa nunca mueve el mouse ni pesca solo.

Requisitos en WoW (una sola vez, en el chat del juego):
  /console Sound_EnableSoundWhenGameIsInBG 1
  /console maxFPSBk 60
  Sube el volumen de efectos del juego.

Controles: botones en el panel (Iniciar / Detener / Reiniciar / Apagar) o
teclas:  espacio=auto on/off  c=lanzar  w=aprender agua  r=zona  p=pausa
         b=pitido  q/ESC=salir
"""

import os
import sys
import csv
import time
import json
import threading
import subprocess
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
COORD_FILE = os.path.join(AQUI, "coordenada.txt")   # lo lee la ventana CMD aparte
HIST_FILE = os.path.join(AQUI, "historial.csv")     # historico de periodos
HORARIO_FILE = os.path.join(AQUI, "horario.txt")    # opcional: "08:00-10:00"
TECLA_PESCA_VK = 0x31             # tecla "1"
TECLA_PESCA_SCAN = 0x02
TITULO_JUEGO = "World of Warcraft"
ESPERA_TRAS_MORDIDA = 5.0        # seg que esperamos antes de relanzar (clic tuyo)
DURACION_TIRADA = 31.0           # seg que dura una tirada; NUNCA se relanza antes
                                 # de esto si no hubo mordida
SORDO_TRAS_LANZAR = 2.5          # seg sin oir tras lanzar (el cebo tambien chapotea)
MUESTRA_CADA = 0.2               # seg entre muestras del agua para el ojo


# ----------------------------------------------------- teclado / foco juego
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
    """Enfoca el juego y pulsa la tecla de pescar (keybd_event: tecla virtual +
    scancode, que SI lee WoW). Unica accion sobre el juego. Devuelve True solo
    si el juego quedo al frente: asi nunca escribe la tecla en otro programa."""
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


# ------------------------------------------------- OJO: deteccion
def detectar_anzuelo(antes, despues, cfg):
    """Busca lo NUEVO que aparecio en el agua despues de lanzar. 'antes' da el
    rango normal de cada pixel (olas incluidas); lo que se sale de ese rango de
    forma sostenida es el anzuelo. Devuelve (centro, caja) o (None, None)."""
    lo = np.min(antes, axis=0).astype(np.int16)
    hi = np.max(antes, axis=0).astype(np.int16)
    act = np.median(np.stack(despues), axis=0).astype(np.int16)
    dif = np.maximum(np.maximum(act - hi, lo - act), 0).max(axis=2).astype(np.uint8)
    mask = (dif > cfg["contraste"]).astype(np.uint8) * 255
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
        score = float(dif[y:y + h, x:x + w].sum())
        if score > mscore:
            mscore, mejor = score, ((x + w // 2, y + h // 2), (x, y, w, h))
    return mejor


# ------------------------------------------------- PANEL con botones
BOTONES = [
    ("INICIAR",  (20, 20, 180, 72),  (60, 170, 60)),
    ("DETENER",  (195, 20, 355, 72), (60, 60, 200)),
    ("REINICIAR", (370, 20, 530, 72), (190, 140, 40)),
    ("APAGAR",   (545, 20, 700, 72), (40, 40, 40)),
]
PANEL = "Panel - PROYECTO PESCA WOW"
estado_panel = {"accion": None}


def mouse_panel(ev, x, y, flags, param):
    if ev == cv2.EVENT_LBUTTONDOWN:
        for nombre, (x0, y0, x1, y1), _ in BOTONES:
            if x0 <= x <= x1 and y0 <= y <= y1:
                estado_panel["accion"] = nombre


def dibujar_panel(activo, auto, beep_on, oido_ok, banda, umbral):
    img = np.full((165, 720, 3), 30, np.uint8)
    for nombre, (x0, y0, x1, y1), col in BOTONES:
        cv2.rectangle(img, (x0, y0), (x1, y1), col, -1)
        cv2.rectangle(img, (x0, y0), (x1, y1), (230, 230, 230), 1)
        cv2.putText(img, nombre, (x0 + 12, y0 + 32),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
    est = "ACTIVO" if activo else "DETENIDO"
    colest = (60, 220, 60) if activo else (60, 60, 220)
    cv2.putText(img, f"Estado: {est}   auto-lanzar: {'ON' if auto else 'OFF'}"
                f"   pitido: {'ON' if beep_on else 'OFF'}   "
                f"oido: {'ON' if oido_ok else 'OFF'}",
                (20, 100), cv2.FONT_HERSHEY_SIMPLEX, 0.5, colest, 1)
    # medidor de sonido
    cv2.putText(img, "sonido", (20, 128), cv2.FONT_HERSHEY_SIMPLEX, 0.4,
                (255, 180, 0), 1)
    niv = min(1.0, banda / 3.0)
    cv2.rectangle(img, (90, 118), (90 + int(400 * niv), 130), (255, 180, 0), -1)
    ux = 90 + int(400 * min(1.0, umbral / 3.0))
    cv2.line(img, (ux, 114), (ux, 134), (0, 0, 255), 2)
    cv2.putText(img, f"Desarrollado por {AUTOR}", (20, 155),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 215, 255), 1)
    return img


def gtp(win, name, default):
    """getTrackbarPos seguro (si cerraron la ventana, devuelve default)."""
    try:
        return cv2.getTrackbarPos(name, win)
    except Exception:
        return default


def confirmar_estable(buf, radio=20, minimo=4):
    """Devuelve la coordenada SOLO si las ultimas detecciones estan juntas
    (el anzuelo real se queda quieto; el ruido del agua salta de sitio)."""
    pts = [p for p in buf if p is not None]
    if len(pts) < minimo:
        return None
    pts = pts[-minimo:]
    mx = int(np.median([p[0] for p in pts]))
    my = int(np.median([p[1] for p in pts]))
    if all(np.hypot(p[0] - mx, p[1] - my) <= radio for p in pts):
        return (mx, my)
    return None


def en_horario():
    """True si NO hay horario, o si la hora actual cae dentro del horario
    'HH:MM-HH:MM' escrito en horario.txt."""
    try:
        txt = open(HORARIO_FILE, encoding="utf-8").read().strip()
        a, b = (s.strip() for s in txt.split("-"))
        return a <= datetime.now().strftime("%H:%M") <= b
    except Exception:
        return True


def cargar_historico():
    """Devuelve (total_lanzamientos, numero_de_sesiones) del historial.csv."""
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

    cv2.namedWindow(PANEL, cv2.WINDOW_AUTOSIZE)
    cv2.setMouseCallback(PANEL, mouse_panel)
    cv2.createTrackbar("Sensib sonido", PANEL, 90, 300, lambda v: None)
    cv2.createTrackbar("Contraste ojo", PANEL, 25, 150, lambda v: None)
    cv2.createTrackbar("Area min", PANEL, 40, 400, lambda v: None)
    cv2.createTrackbar("Area max", PANEL, 4000, 4000, lambda v: None)
    cv2.namedWindow("Ojo+Oido de la IA - Pesca", cv2.WINDOW_NORMAL)

    if not os.path.exists(CSV_LOG):
        csv.writer(open(CSV_LOG, "w", newline="", encoding="utf-8")).writerow(
            ["hora", "evento", "x", "y"])

    def registrar(ev, x, y):
        csv.writer(open(CSV_LOG, "a", newline="", encoding="utf-8")).writerow(
            [time.strftime("%H:%M:%S"), ev, x, y])

    oido = EscuchaMordida()
    oido.start()

    # Ventana de coordenadas aparte. conhost = consola clasica propia, para poder
    # dejarla siempre visible encima del juego (Windows Terminal no lo permite).
    cmd_proc, cmd_t = None, 0.0

    def abrir_ventana_coordenadas():
        nonlocal cmd_proc, cmd_t
        cmd_t = time.time()
        try:
            cmd_proc = subprocess.Popen(
                ["conhost.exe", sys.executable, os.path.join(AQUI, "coordenada_cmd.py")],
                creationflags=subprocess.CREATE_NEW_CONSOLE)
        except Exception as e:
            print("[coord] no pude abrir la ventana de coordenadas:", e)

    abrir_ventana_coordenadas()

    activo = True
    AUTOCAST = True
    estado, t_estado = "lanzar", time.time()
    coord = None
    alerta_hasta = 0.0
    muestra_t = 0.0
    antes = deque(maxlen=20)            # agua sin anzuelo (4 s)
    despues = deque(maxlen=6)           # agua tras lanzar (1.2 s)
    aviso = ""
    beep_on = True
    pausado = False

    # --- contadores e historico de periodos ---
    estables = deque(maxlen=6)          # ultimas detecciones (para exigir estabilidad)
    lanz_sesion = 0                     # lanzamientos del periodo actual
    total_hist, sesiones_hist = cargar_historico()
    periodo = {"inicio": None}

    def abrir_periodo():
        if periodo["inicio"] is None:
            periodo["inicio"] = datetime.now()
            print("[periodo] iniciado")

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
        print(f"[periodo] cerrado: {lanz_sesion} lanzamientos")
        periodo["inicio"] = None
        lanz_sesion = 0

    abrir_periodo()

    while True:
        # si se cierra la ventana de coordenadas, se vuelve a abrir
        if (cmd_proc is None or cmd_proc.poll() is not None) and time.time() - cmd_t > 3:
            abrir_ventana_coordenadas()

        # --- botones ---
        acc = estado_panel["accion"]
        estado_panel["accion"] = None
        if acc == "INICIAR":
            activo, AUTOCAST, estado, t_estado = True, True, "lanzar", time.time()
            abrir_periodo()
        elif acc == "DETENER":
            activo = False
            cerrar_periodo()
        elif acc == "REINICIAR":
            coord = None
            estado, t_estado = "lanzar", time.time()
            activo = True
            abrir_periodo()
        elif acc == "APAGAR":
            break

        oido.umbral = max(0.2, gtp(PANEL, "Sensib sonido", 90) / 100.0)
        cfg = {"contraste": max(5, gtp(PANEL, "Contraste ojo", 25)),
               "area_min": max(4, gtp(PANEL, "Area min", 40)),
               "area_max": max(50, gtp(PANEL, "Area max", 4000))}

        if not pausado:
            frame = np.array(sct.grab(bbox))[:, :, :3]
            vista = frame.copy()
            ahora = time.time()

            permitido = activo and en_horario()

            muestra = ahora - muestra_t >= MUESTRA_CADA
            if muestra:
                muestra_t = ahora

            if estado == "lanzar":
                # aprende como se ve el agua SIN anzuelo antes de lanzar
                if muestra:
                    antes.append(frame.copy())
                if permitido and len(antes) >= 12 and ahora >= t_estado:
                    if not AUTOCAST or lanzar_cebo():
                        aviso = ""
                        if AUTOCAST:
                            lanz_sesion += 1
                            print(f"[1] cebo lanzado (auto)  #{lanz_sesion}")
                        estado, t_estado, coord = "esperar", time.time(), None
                        estables.clear()
                        despues.clear()
                    else:
                        aviso = "sin_juego"
                        t_estado = ahora + 5      # reintenta en 5 s

            elif estado == "esperar":
                pasado = ahora - t_estado
                # OJO: una vez confirmado, el anzuelo ya no se mueve en la tirada
                if coord is None and muestra and pasado > 2.0 and len(antes) >= 12:
                    despues.append(frame.copy())
                    if len(despues) == despues.maxlen:
                        center, caja = detectar_anzuelo(antes, despues, cfg)
                        estables.append(center)
                        firme = confirmar_estable(estables)
                        if firme is not None:
                            coord = (bbox["left"] + firme[0], bbox["top"] + firme[1])
                            registrar("cebo_cayo", *coord)
                            print(f"[ojo] anzuelo estable en {coord}")

                # OIDO: mordida
                if activo and oido.mordida_t > t_estado + SORDO_TRAS_LANZAR:
                    estado, t_estado = "mordida", ahora
                    alerta_hasta = ahora + ESPERA_TRAS_MORDIDA
                    beep_async(beep_on)
                    registrar("mordida", *(coord or ("", "")))
                    print("[OIDO] MORDIDA -> tu clic")
                elif pasado > DURACION_TIRADA:
                    # se acabo la tirada sin mordida: recien ahora se relanza
                    estado, t_estado, coord = "lanzar", ahora, None
                    antes.clear()

            elif estado == "mordida" and ahora > alerta_hasta:
                estado, t_estado, coord = "lanzar", ahora, None
                antes.clear()

            # dibujo
            if coord is not None:
                cv2.circle(vista, (coord[0] - bbox["left"], coord[1] - bbox["top"]),
                           14, (0, 230, 0), 2)
                cv2.putText(vista, f"cebo: {coord}  (clic tuyo)", (8, 22),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 230, 0), 1)
            else:
                cv2.putText(vista, "buscando anzuelo...", (8, 22),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 255), 1)
            if ahora < alerta_hasta:
                if int(ahora * 6) % 2 == 0:
                    cv2.rectangle(vista, (2, 2), (vista.shape[1] - 2,
                                  vista.shape[0] - 2), (0, 0, 255), 8)
                msg = "MORDIDA! HAZ CLIC"
                if coord:
                    msg += f" en {coord}"
                cv2.putText(vista, msg, (8, vista.shape[0] - 14),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
            cv2.putText(vista, f"PROYECTO PESCA WOW - {AUTOR}", (8, vista.shape[0] - 40),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 215, 255), 1)
            try:
                cv2.imshow("Ojo+Oido de la IA - Pesca", vista)
            except Exception:
                pass

            # --- escribir estado para la ventana CMD aparte (JSON) ---
            if ahora < alerta_hasta:
                est_cmd = "mordida"
            elif not activo:
                est_cmd = "detenido"
            elif not en_horario():
                est_cmd = "fuera_horario"
            elif aviso:
                est_cmd = aviso
            elif estado == "lanzar":
                est_cmd = "preparando"
            elif coord is not None:
                est_cmd = "anzuelo"
            else:
                est_cmd = "buscando"
            datos_cmd = {
                "estado": est_cmd,
                "hay_xy": coord is not None,
                "restan": (max(0, int(DURACION_TIRADA - (ahora - t_estado)))
                           if estado == "esperar" else 0),
                "x": coord[0] if coord else 0,
                "y": coord[1] if coord else 0,
                "lanz_sesion": lanz_sesion,
                "total": total_hist + lanz_sesion,
                "sesiones": sesiones_hist + (1 if periodo["inicio"] else 0),
            }
            try:
                # escribe aparte y reemplaza: la otra ventana nunca lee a medias
                with open(COORD_FILE + ".tmp", "w", encoding="utf-8") as fc:
                    json.dump(datos_cmd, fc)
                os.replace(COORD_FILE + ".tmp", COORD_FILE)
            except Exception:
                pass

        # panel
        try:
            cv2.imshow(PANEL, dibujar_panel(activo, AUTOCAST, beep_on,
                                            oido.ok, oido.band, oido.umbral))
        except Exception:
            pass

        t = cv2.waitKey(1) & 0xFF
        if t in (ord('q'), 27):
            break
        elif t == ord(' '):
            AUTOCAST = not AUTOCAST
        elif t == ord('c'):
            if lanzar_cebo():
                lanz_sesion += 1
                estado, t_estado, coord = "esperar", time.time(), None
                estables.clear()
                despues.clear()
        elif t == ord('w'):
            antes.clear()
            print("[w] vuelvo a aprender el agua")
        elif t == ord('r'):
            nueva = elegir_zona(sct, mon)
            if nueva:
                bbox = nueva
                with open(ROI_FILE, "w") as f:
                    json.dump(bbox, f)
                antes.clear()
                despues.clear()
                estables.clear()
                estado, t_estado, coord = "lanzar", time.time(), None
        elif t == ord('p'):
            pausado = not pausado
        elif t == ord('b'):
            beep_on = not beep_on

    cerrar_periodo()
    oido.parar()
    try:
        if cmd_proc:
            cmd_proc.terminate()
    except Exception:
        pass
    cv2.destroyAllWindows()
    print("Fin.  -  PROYECTO PESCA WOW por", AUTOR)


if __name__ == "__main__":
    # una sola copia a la vez: dos detectores lanzarian el cebo el doble
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "ProyectoPescaWow")
    if ctypes.windll.kernel32.GetLastError() == 183:
        print("El detector ya esta abierto.")
    else:
        main()
