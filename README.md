# 🎣 Proyecto Pesca 2.0

Automatización de pesca en dos programas que trabajan juntos: uno **detecta** el
momento y la coordenada del clic, y otro **hace el clic** por ti.

> Desarrollado por **cuervo 49** ;)

---

## 📁 Estructura del proyecto

```
Proyecto pesca 2.0/
├─ INICIAR.bat                 ← doble clic: abre los DOS programas
├─ setup_pesca.ps1             ← preparación del entorno (lo llama INICIAR.bat)
├─ requirements.txt            ← librerías de Python
│
├─ Programa 1 - Detector/
│   ├─ detector_pesca.py       ← el "ojo + oído": detecta la mordida y la coordenada
│   └─ coordenada_cmd.py       ← ventana CMD que muestra la coordenada y el aviso
│
└─ Programa 2 - Clicker/
    └─ clicker_auto.py         ← lee la señal del detector y da el clic automático
```

Los dos programas se comunican por el archivo `coordenada.txt`, que el **Detector**
escribe en su carpeta y el **Clicker** lee.

---

## 🧩 Programa 1 — Detector

El "ojo (visión) + oído (audio)" del sistema:

- Estima **dónde** está el anzuelo en la pantalla (la coordenada del clic).
- Detecta la **mordida** y lo anuncia.
- Abre una **ventana de coordenadas** (CMD) que muestra, sin mencionar ningún
  juego, la coordenada actual y un aviso en **rojo** cuando toca dar el clic.

## 🖱️ Programa 2 — Clicker automático

Un panel pequeño, siempre encima, que:

1. Vigila la misma información que muestra la ventana de coordenadas
   (el archivo `coordenada.txt`, de forma fiable y sin OCR).
2. Cuando aparece el aviso **rojo** (estado *mordida*) con coordenadas válidas,
   espera un tiempo **humano aleatorio (0.6 – 1.6 s, distinto cada vez)** y hace
   **un** clic en esas coordenadas. Solo uno por aviso.
3. Lleva un *guard de frescura*: si `coordenada.txt` está viejo (detector
   cerrado), no hay señal y **no** clica.

Controles del panel: botón **ARRANCAR / PARAR**, teclas globales **F8**
(arrancar/parar) y **F9** (parada total), **Esc** para parar.

---

## 🚀 Cómo usarlo

1. Haz **doble clic en `INICIAR.bat`**.
   - La primera vez prepara solo el entorno de Python e instala las librerías.
   - Abre el **Clicker** (panel) y el **Detector** (con su ventana de coordenadas).
2. En el panel del Clicker, pulsa **ARRANCAR** (o **F8**) cuando quieras que
   empiece a dar los clics.
3. Para parar en cualquier momento: **F8 / F9 / Esc** o el botón del panel.

> También puedes abrir cada programa por separado ejecutando su `.py`
> correspondiente con Python.

---

## 🔧 Requisitos

- Windows 10/11
- Python 3.12 (si no lo tienes, `INICIAR.bat` intenta instalarlo con *winget*)
- Librerías: ver [`requirements.txt`](requirements.txt) (`mss`, `opencv-python`,
  `numpy`, `soundcard`). El Clicker no necesita librerías externas (solo Python
  estándar).

---

*Proyecto Pesca 2.0 — cuervo 49 ;)*
