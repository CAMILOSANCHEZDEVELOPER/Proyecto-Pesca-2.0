# -*- coding: utf-8 -*-
"""
Ventana aparte (CMD) del PROYECTO PESCA WOW - CUERVO 49 ;)

Muestra, sin mencionar ningun juego:
  - La COORDENADA en pantalla donde hay que dar clic (donde esta el anzuelo).
  - Debajo, una FRASE que avisa cuando es momento de dar clic.
  - La HORA de cada reporte y un HISTORICO desplazable de eventos.
  - El CONTADOR de lanzamientos (de este periodo) y el total historico.

Esta ventana NO hace clic: el clic lo das TU, manualmente.
La alimenta el detector por el archivo 'coordenada.txt' (JSON).
El historico de eventos se guarda en 'historial_reportes.csv'.
"""
import os
import json
import ctypes
import time
from collections import deque
from datetime import datetime

AQUI = os.path.dirname(os.path.abspath(__file__))
ARCHIVO = os.path.join(AQUI, "coordenada.txt")
HIST_REPORTES = os.path.join(AQUI, "historial_reportes.csv")

TITULO = "VENTANA DE COORDENADAS"
COLS, FILAS = 56, 30
ROJO, VERDE, NORMAL = "\x1b[97;41m", "\x1b[92m", "\x1b[0m"

FRASES = {
    "mordida": ">>> ¡AHORA! HAZ CLIC YA <<<",
    "anzuelo": "Anzuelo listo... espera la señal para dar clic",
    "buscando": "Cebo lanzado. Buscando el anzuelo...",
    "preparando": "Preparando el siguiente lanzamiento...",
    "detenido": "DETENIDO (pulsa INICIAR en el panel)",
    "sin_juego": "No encuentro el juego. Ábrelo y reintento solo",
    "fuera_horario": "Fuera del horario programado",
    "sin_datos": "El detector está cerrado o en pausa",
}


def preparar_ventana():
    """Titulo, tamano y SIEMPRE ENCIMA (para que el juego no la tape)."""
    os.system(f"title {TITULO}")
    os.system(f"mode con: cols={COLS} lines={FILAS}")
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    k.GetConsoleWindow.restype = ctypes.c_void_p
    hwnd = k.GetConsoleWindow()
    if hwnd:
        # -1 = HWND_TOPMOST; 0x0011 = no cambiar tamano, no robar el foco
        u.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1), 0, 130, 0, 0, 0x0011)


def leer():
    try:
        with open(ARCHIVO, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def guardar_evento(hora, texto):
    nuevo = not os.path.exists(HIST_REPORTES)
    try:
        with open(HIST_REPORTES, "a", encoding="utf-8") as f:
            if nuevo:
                f.write("hora,evento\n")
            f.write(f"{hora},{texto}\n")
    except Exception:
        pass


def main():
    try:
        preparar_ventana()
    except Exception:
        pass

    historico = deque(maxlen=8)           # ultimas lineas que se ven en pantalla
    prev_estado = None
    prev_xy = None
    prev_lanz = 0
    d = None

    while True:
        d = leer() or d        # si la lectura falla, conserva la anterior
        ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        estado = d.get("estado", "buscando") if d else "buscando"
        try:
            if time.time() - os.path.getmtime(ARCHIVO) > 6:
                estado = "sin_datos"
        except OSError:
            estado = "sin_datos"
        hay_xy = bool(d and d.get("hay_xy"))
        restan = d.get("restan", 0) if d else 0
        x = d.get("x", 0) if d else 0
        y = d.get("y", 0) if d else 0
        lanz = d.get("lanz_sesion", 0) if d else 0
        total = d.get("total", 0) if d else 0
        sesiones = d.get("sesiones", 0) if d else 0

        # --- detectar eventos nuevos y guardarlos con su hora ---
        if lanz > prev_lanz:
            ev = f"Lanzamiento #{lanz} de la cana"
            historico.append(f"{ahora[11:]}  {ev}")
            guardar_evento(ahora, ev)
        if estado == "anzuelo" and (prev_estado != "anzuelo"
                                    or prev_xy is None
                                    or abs(x - prev_xy[0]) + abs(y - prev_xy[1]) > 25):
            ev = f"Anzuelo en ({x}, {y})"
            historico.append(f"{ahora[11:]}  {ev}")
            guardar_evento(ahora, ev)
        if estado == "mordida" and prev_estado != "mordida":
            ev = f"MORDIDA -> clic en ({x}, {y})" if hay_xy else "MORDIDA -> clic"
            historico.append(f"{ahora[11:]}  {ev}")
            guardar_evento(ahora, ev)
        prev_estado, prev_xy, prev_lanz = estado, (x, y), lanz

        # --- pintar (sin parpadeo: se reescribe encima) ---
        raya = "-" * (COLS - 2)
        color = {"mordida": ROJO, "anzuelo": VERDE}.get(estado, "")
        if hay_xy and estado in ("anzuelo", "mordida"):
            xy = f">>>  X = {x}    Y = {y}  <<<"
        else:
            xy = ">>>  X = ---    Y = ---  <<<"
        frase = FRASES.get(estado, "")
        if estado == "mordida" and not hay_xy:
            frase = ">>> ¡AHORA! CLIC EN EL ANZUELO <<<"
        lineas = [
            ("=" * (COLS - 2), ""),
            (TITULO.center(COLS - 2), ""),
            ("=" * (COLS - 2), ""),
            (f"  {ahora}", ""),
            ("", color),
            (xy.center(COLS - 2), color),
            ("", color),
            (frase.center(COLS - 2), color),
            ("", color),
            (f"  Fin de esta tirada en: {restan} s" if restan else "", ""),
            (raya, ""),
            (f"  Lanzamientos: {lanz}    Total: {total}  ({sesiones} sesiones)", ""),
            (raya, ""),
        ]
        eventos = list(historico) or ["(aun sin eventos)"]
        lineas += [("  " + e, "") for e in eventos]
        lineas += [("", "")] * (historico.maxlen - len(eventos))
        lineas += [(raya, ""), ("  El clic lo das TU.", "")]
        print("\x1b[?25l\x1b[H" + "\n".join(
            c + t[:COLS - 2].ljust(COLS - 2) + NORMAL for t, c in lineas)
            + "\x1b[J", end="", flush=True)
        time.sleep(0.2)


if __name__ == "__main__":
    main()
