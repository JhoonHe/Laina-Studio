[CmdletBinding()]
param(
    [string]$NodeExe
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$repoRoot = Split-Path -Parent $PSScriptRoot
$engineDir = Join-Path $repoRoot 'engine'
$renderDir = Join-Path $repoRoot 'render'
$presetsDir = Join-Path $repoRoot 'presets'
$tauriDir = Join-Path $repoRoot 'app-desktop\src-tauri'
$resourcesDir = Join-Path $tauriDir 'resources'

$engineDest = Join-Path $resourcesDir 'engine'
$renderDest = Join-Path $resourcesDir 'render'
$presetsDest = Join-Path $resourcesDir 'presets'
$nodeDest = Join-Path $resourcesDir 'node'

function Assert-LastExitCode {
    param([Parameter(Mandatory = $true)][string]$Label)
    if ($LASTEXITCODE -ne 0) {
        throw "$Label falló con código de salida $LASTEXITCODE."
    }
}

function Assert-Exists {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Label
    )
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "Validación fallida: falta $Label ($Path)."
    }
}

function Copy-DirectoryContents {
    param(
        [Parameter(Mandatory = $true)][string]$Source,
        [Parameter(Mandatory = $true)][string]$Destination
    )
    if (-not (Test-Path -LiteralPath $Source -PathType Container)) {
        throw "No existe el directorio origen '$Source'."
    }
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    Copy-Item -Path (Join-Path $Source '*') -Destination $Destination -Recurse -Force
}

# 1. Limpieza y creación de staging (sin tocar el código fuente del repo).
if (Test-Path -LiteralPath $resourcesDir) {
    Remove-Item -LiteralPath $resourcesDir -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $resourcesDir, $engineDest, $renderDest, $presetsDest, $nodeDest | Out-Null

# 2. resources/engine/: build PyInstaller onedir del motor.
$specFile = Join-Path $engineDir 'laina-engine.spec'
Assert-Exists -Path $specFile -Label 'spec de PyInstaller'

Push-Location $engineDir
try {
    & uv run pyinstaller --noconfirm --clean laina-engine.spec
    Assert-LastExitCode 'PyInstaller (laina-engine.spec)'
} finally {
    Pop-Location
}

$engineDist = Join-Path $engineDir 'dist\laina-engine'
Assert-Exists -Path (Join-Path $engineDist 'laina-engine.exe') -Label 'engine/dist/laina-engine/laina-engine.exe'
Assert-Exists -Path (Join-Path $engineDist '_internal') -Label 'engine/dist/laina-engine/_internal'
Copy-DirectoryContents -Source $engineDist -Destination $engineDest

# 3. resources/presets/: voces y ajustes por defecto.
Copy-DirectoryContents -Source $presetsDir -Destination $presetsDest

# 4. resources/node/: Node.js v24 x64 (o -NodeExe explícito).
if ([string]::IsNullOrWhiteSpace($NodeExe)) {
    $nodeCommand = Get-Command node.exe -ErrorAction SilentlyContinue
    if (-not $nodeCommand) {
        throw 'No se encontró node.exe en PATH. Instala Node.js v24 x64 o pasa -NodeExe <ruta>.'
    }
    $NodeExe = $nodeCommand.Source
}
Assert-Exists -Path $NodeExe -Label 'node.exe'
$resolvedNode = (Resolve-Path -LiteralPath $NodeExe).Path

$nodeInfo = & $resolvedNode -p "process.version + ' ' + process.arch"
Assert-LastExitCode 'node --version'
if ($nodeInfo -notmatch '^v24\.\d+\.\d+ x64$') {
    throw "node.exe debe ser v24 x64 para el bundle; se obtuvo '$nodeInfo'. Usa -NodeExe <ruta> para indicar uno compatible."
}

$nodeBinDir = Split-Path -Parent $resolvedNode
$npmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $npmCmd) {
    $candidateNpm = Join-Path $nodeBinDir 'npm.cmd'
    if (-not (Test-Path -LiteralPath $candidateNpm)) {
        throw 'No se encontró npm.cmd junto a node.exe ni en PATH.'
    }
    $npmPath = $candidateNpm
} else {
    $npmPath = $npmCmd.Source
}
$npxCmd = Get-Command npx.cmd -ErrorAction SilentlyContinue
if ($npxCmd) {
    $npxPath = $npxCmd.Source
} else {
    $candidateNpx = Join-Path $nodeBinDir 'npx.cmd'
    if (-not (Test-Path -LiteralPath $candidateNpx)) {
        throw 'No se encontró npx.cmd junto a node.exe ni en PATH.'
    }
    $npxPath = $candidateNpx
}

Copy-Item -LiteralPath $resolvedNode -Destination (Join-Path $nodeDest 'node.exe') -Force

# 5. resources/render/: código visual local, dependencias de producción y Chromium headless.
foreach ($file in @('package.json', 'package-lock.json')) {
    $source = Join-Path $renderDir $file
    if (Test-Path -LiteralPath $source -PathType Leaf) {
        Copy-Item -LiteralPath $source -Destination (Join-Path $renderDest $file) -Force
    }
}
Copy-DirectoryContents -Source (Join-Path $renderDir 'src') -Destination (Join-Path $renderDest 'src')
$publicDir = Join-Path $renderDir 'public'
if (Test-Path -LiteralPath $publicDir -PathType Container) {
    Copy-DirectoryContents -Source $publicDir -Destination (Join-Path $renderDest 'public')
}

Push-Location $renderDest
try {
    $installed = $false
    if (Test-Path -LiteralPath (Join-Path $renderDest 'package-lock.json') -PathType Leaf) {
        & $npmPath ci --omit=dev
        if ($LASTEXITCODE -eq 0) {
            $installed = $true
        } else {
            Write-Warning "npm ci falló (código $LASTEXITCODE); reintentando con npm install --omit=dev."
        }
    }
    if (-not $installed) {
        & $npmPath install --omit=dev
        Assert-LastExitCode 'npm install --omit=dev'
    }

    & $npxPath remotion browser ensure
    Assert-LastExitCode 'remotion browser ensure'
} finally {
    Pop-Location
}

# 6. Validación explícita de artefactos críticos del bundle.
Assert-Exists -Path (Join-Path $resourcesDir 'engine\laina-engine.exe') -Label 'resources/engine/laina-engine.exe'
Assert-Exists -Path (Join-Path $resourcesDir 'presets\voices.json') -Label 'resources/presets/voices.json'
Assert-Exists -Path (Join-Path $resourcesDir 'node\node.exe') -Label 'resources/node/node.exe'
Assert-Exists -Path (Join-Path $resourcesDir 'render\src\remotion\catalog.json') -Label 'resources/render/src/remotion/catalog.json'

$ffmpegMatches = @(Get-ChildItem -Path (Join-Path $resourcesDir 'render\node_modules\@remotion') -Directory -Filter 'compositor-*' -ErrorAction SilentlyContinue | ForEach-Object {
    $candidate = Join-Path $_.FullName 'ffmpeg.exe'
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { $candidate }
})
if ($ffmpegMatches.Count -eq 0) {
    throw 'Validación fallida: falta render/node_modules/@remotion/compositor-*/ffmpeg.exe.'
}

$browserMatches = @(Get-ChildItem -Path (Join-Path $resourcesDir 'render\node_modules\.remotion\chrome-headless-shell') -Recurse -Filter 'chrome-headless-shell.exe' -File -ErrorAction SilentlyContinue)
if ($browserMatches.Count -eq 0) {
    throw 'Validación fallida: falta render/node_modules/.remotion/chrome-headless-shell/**/chrome-headless-shell.exe.'
}

Write-Host "Recursos del bundle preparados en '$resourcesDir'."
Write-Host "  engine/laina-engine.exe: OK"
Write-Host "  presets/voices.json: OK"
Write-Host "  node/node.exe: OK ($nodeInfo)"
Write-Host "  render/src/remotion/catalog.json: OK"
Write-Host "  render/node_modules/@remotion/compositor-*/ffmpeg.exe: OK ($($ffmpegMatches.Count) archivo(s))"
Write-Host "  render/node_modules/.remotion/chrome-headless-shell/**/chrome-headless-shell.exe: OK"
