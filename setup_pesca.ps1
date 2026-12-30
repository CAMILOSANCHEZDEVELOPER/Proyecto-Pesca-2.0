# ============================================================
#  PROYECTO PESCA 2.0  -  Desarrollado por CUERVO 49 ;)
#  Lanzador. Prepara el entorno (Python + librerias) y arranca el
#  PROGRAMA UNIFICADO: deteccion + auto-lanzar + auto-clic + candado
#  de movimiento, todo en un solo panel. Un solo doble clic.
#
#  Estructura:
#    Programa 1 - Detector\   (detector_pesca.py = TODO EN UNO)
# ============================================================
$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $dir
Write-Host "== PROYECTO PESCA 2.0 - TODO EN UNO (CUERVO 49) ==" -ForegroundColor Cyan

$DETECTOR = Join-Path $dir "Programa 1 - Detector\detector_pesca.py"

function Find-Python {
    foreach ($c in @("py -3.12", "py -3", "python", "python3")) {
        $exe, $arg = $c.Split(" ", 2)
        try {
            $v = & $exe $arg --version 2>$null
            if ($LASTEXITCODE -eq 0 -and $v -match "Python 3") { return $c }
        } catch {}
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    Write-Host "No encontre Python. Intentando instalarlo con winget..." -ForegroundColor Yellow
    try {
        winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
    } catch {
        Write-Host "No pude instalar Python automaticamente." -ForegroundColor Red
    }
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
    $py = Find-Python
}
if (-not $py) {
    Write-Host "Instala Python 3.12 desde https://www.python.org/downloads/ (marca 'Add to PATH') y vuelve a abrir." -ForegroundColor Red
    Read-Host "Enter para salir"
    exit 1
}
Write-Host "Python: $py" -ForegroundColor Green

# Entorno propio (.venv en la raiz del proyecto)
if (-not (Test-Path "$dir\.venv\Scripts\python.exe")) {
    Write-Host "Creando entorno (.venv)..." -ForegroundColor Yellow
    $exe, $arg = $py.Split(" ", 2)
    if ($arg) { & $exe $arg -m venv "$dir\.venv" } else { & $exe -m venv "$dir\.venv" }
}
$vpy  = "$dir\.venv\Scripts\python.exe"
$vpyw = "$dir\.venv\Scripts\pythonw.exe"
if (-not (Test-Path $vpyw)) { $vpyw = "pythonw" }

# Librerias (solo la primera vez: marca .deps_ok)
if (-not (Test-Path "$dir\.venv\.deps_ok")) {
    Write-Host "Instalando librerias (una sola vez)..." -ForegroundColor Yellow
    & $vpy -m pip install --upgrade pip
    & $vpy -m pip install -r "$dir\requirements.txt"
    if ($LASTEXITCODE -eq 0) { New-Item -ItemType File -Force "$dir\.venv\.deps_ok" | Out-Null }
}

# Arrancar el PROGRAMA UNIFICADO (deteccion + auto-clic + candado). Esto bloquea.
Write-Host "Arrancando PROYECTO PESCA (todo en uno)..." -ForegroundColor Green
& $vpy "$DETECTOR"
