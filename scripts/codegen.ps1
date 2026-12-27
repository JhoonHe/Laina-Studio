[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$repoRoot = Split-Path -Parent $PSScriptRoot
$contractsDir = Join-Path $repoRoot 'contracts'
$engineDir = Join-Path $repoRoot 'engine'
$pythonModelsDir = Join-Path $engineDir 'src\engine\core\models'
$tsTypesDir = Join-Path $repoRoot 'render\src\types'
$desktopDir = Join-Path $repoRoot 'app-desktop'

New-Item -ItemType Directory -Force -Path $pythonModelsDir, $tsTypesDir | Out-Null

function Assert-LastExitCode {
    param([Parameter(Mandatory = $true)][string]$Label)
    if ($LASTEXITCODE -ne 0) {
        throw "$Label falló con código de salida $LASTEXITCODE."
    }
}

$schemas = @(
    @{ Schema = 'storyboard.schema.json'; Name = 'storyboard' },
    @{ Schema = 'job.schema.json'; Name = 'job' },
    @{ Schema = 'event.schema.json'; Name = 'event' }
)

# 1. Modelos Pydantic v2 desde los JSON Schema de contracts/.
foreach ($item in $schemas) {
    $inputPath = Join-Path $contractsDir $item.Schema
    $outputPath = Join-Path $pythonModelsDir "$($item.Name).py"

    & uv run --directory $engineDir datamodel-codegen `
        --input $inputPath `
        --input-file-type jsonschema `
        --output-model-type pydantic_v2.BaseModel `
        --target-python-version 3.11 `
        --use-annotated `
        --use-field-description `
        --formatters black isort `
        --disable-timestamp `
        --output $outputPath
    Assert-LastExitCode "datamodel-codegen ($($item.Schema))"
}

# Destinos TypeScript: render/ siempre; app-desktop/src/types/ si existe app-desktop/.
$tsTargets = @(
    @{ Dir = $tsTypesDir; Label = 'render' }
)
if (Test-Path -LiteralPath $desktopDir -PathType Container) {
    $desktopTypesDir = Join-Path $desktopDir 'src\types'
    New-Item -ItemType Directory -Force -Path $desktopTypesDir | Out-Null
    $tsTargets += @{ Dir = $desktopTypesDir; Label = 'app-desktop' }
}

# 2. Tipos TypeScript desde los JSON Schema de contracts/.
foreach ($target in $tsTargets) {
    foreach ($item in $schemas) {
        $inputPath = Join-Path $contractsDir $item.Schema
        $outputPath = Join-Path $target.Dir "$($item.Name).generated.ts"

        & npx --yes json-schema-to-typescript@17.0.2 --input $inputPath --output $outputPath
        Assert-LastExitCode "json-schema-to-typescript ($($item.Schema) -> $($target.Label))"
    }
}

# 3. Tipos TypeScript desde contracts/openapi.yaml.
$openapiInput = Join-Path $contractsDir 'openapi.yaml'
foreach ($target in $tsTargets) {
    $openapiOutput = Join-Path $target.Dir 'api.generated.ts'

    & npx --yes openapi-typescript@7.13.0 $openapiInput --output $openapiOutput
    Assert-LastExitCode "openapi-typescript (openapi.yaml -> $($target.Label))"
}

Write-Host "Codegen completado: modelos Pydantic v2 y tipos TypeScript regenerados desde contracts/ ($(($tsTargets | ForEach-Object { $_.Label }) -join ', '))."
