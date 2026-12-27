[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$repoRoot = Split-Path -Parent $PSScriptRoot
$contractsDir = Join-Path $repoRoot 'contracts'
$engineDir = Join-Path $repoRoot 'engine'
$pythonModelsDir = Join-Path $engineDir 'src\engine\core\models'
$tsTypesDir = Join-Path $repoRoot 'render\src\types'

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

# 2. Tipos TypeScript desde los JSON Schema de contracts/.
foreach ($item in $schemas) {
    $inputPath = Join-Path $contractsDir $item.Schema
    $outputPath = Join-Path $tsTypesDir "$($item.Name).generated.ts"

    & npx --yes json-schema-to-typescript@17.0.2 --input $inputPath --output $outputPath
    Assert-LastExitCode "json-schema-to-typescript ($($item.Schema))"
}

# 3. Tipos TypeScript desde contracts/openapi.yaml.
$openapiInput = Join-Path $contractsDir 'openapi.yaml'
$openapiOutput = Join-Path $tsTypesDir 'api.generated.ts'

& npx --yes openapi-typescript@7.13.0 $openapiInput --output $openapiOutput
Assert-LastExitCode 'openapi-typescript (openapi.yaml)'

Write-Host 'Codegen completado: modelos Pydantic v2 y tipos TypeScript regenerados desde contracts/.'
