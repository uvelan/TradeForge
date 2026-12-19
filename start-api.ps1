$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
# A shell opened before model setup can have an older environment.
if (-not (Test-Path Env:TRADEFORGE_OLLAMA_MODEL)) {
    $model = [Environment]::GetEnvironmentVariable('TRADEFORGE_OLLAMA_MODEL', 'User')
    if ($model) { $env:TRADEFORGE_OLLAMA_MODEL = $model }
}
& .\.venv\Scripts\python.exe -m uvicorn tradeforge.api:app --host 127.0.0.1 --port 8000
exit $LASTEXITCODE
