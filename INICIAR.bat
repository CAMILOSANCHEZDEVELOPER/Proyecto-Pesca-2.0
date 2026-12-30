@echo off
rem ============================================================
rem  PROYECTO PESCA 2.0  -  Desarrollado por CUERVO 49 ;)
rem  Doble clic aqui: abre el CLICKER automatico y el DETECTOR
rem  (con su ventana de coordenadas) con un solo clic.
rem ============================================================
title PROYECTO PESCA 2.0 - CUERVO 49
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_pesca.ps1"
echo.
echo El programa se cerro. Pulsa una tecla para salir.
pause >nul
