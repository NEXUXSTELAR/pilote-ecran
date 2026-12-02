# Installation de pilote-ecran comme skill Claude Code (Windows 10/11)
# Usage : clic droit > « Exécuter avec PowerShell », ou :  powershell -ExecutionPolicy Bypass -File installer.ps1
$ErrorActionPreference = "Stop"
$source = $PSScriptRoot
$cible  = Join-Path $env:USERPROFILE ".claude\skills\pilote-ecran"

Write-Host "1/4  Vérification de Python (lanceur py)…"
$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) { throw "Python 3.10+ introuvable. Installez-le depuis https://www.python.org/downloads/ (cochez « py launcher »)." }
$ver = & py -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ([version]$ver -lt [version]"3.10") { throw "Python $ver trouvé : il faut Python 3.10 ou plus récent." }
Write-Host "     Python $ver OK"

Write-Host "2/4  Installation des dépendances…"
& py -m pip install --upgrade -r (Join-Path $source "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "échec de pip install" }

Write-Host "3/4  Copie du skill dans $cible…"
New-Item -ItemType Directory -Force -Path (Join-Path $cible "scripts"), (Join-Path $cible "routines") | Out-Null
Copy-Item (Join-Path $source "SKILL.md") $cible -Force
Copy-Item (Join-Path $source "scripts\*.py") (Join-Path $cible "scripts") -Force
Copy-Item (Join-Path $source "routines\*.json") (Join-Path $cible "routines") -Force -ErrorAction SilentlyContinue

Write-Host "4/4  Vérification…"
& py (Join-Path $cible "scripts\ecran.py") info
if ($LASTEXITCODE -ne 0) { throw "le script ne démarre pas" }

Write-Host ""
Write-Host "Installé. Redémarrez Claude Code : le skill « pilote-ecran » apparaîtra dans la liste."
Write-Host "Conseillé : lancer l'autotest (≈ 2 min, ne touchez pas la souris) :"
Write-Host "  py `"$cible\scripts\ecran.py`" autotest"
