param([ValidateRange(1,65535)][int]$Port = 18765)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
& $python -B -m scripts.delivery init
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -B -m scripts.delivery serve --port $Port
exit $LASTEXITCODE
