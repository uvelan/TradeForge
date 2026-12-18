# Run as the profile owner in a dedicated PowerShell window. No task is installed.
param(
    [Parameter(Position = 0)]
    [ValidateSet('start', 'watch', 'pause', 'resume', 'stop', 'status')]
    [string]$Action = 'status',
    [ValidateRange(1024, 65535)]
    [int]$Port
)
$ErrorActionPreference = 'Stop'
$arguments = @('-B', '-m', 'scripts.supervisor', $Action.ToLowerInvariant())
if ($PSBoundParameters.ContainsKey('Port')) { $arguments += @('--port', $Port) }
Push-Location -LiteralPath $PSScriptRoot
try {
    $python = '.\.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf) -and $env:VIRTUAL_ENV) {
        $python = Join-Path $env:VIRTUAL_ENV 'Scripts\python.exe'
    }
    & $python @arguments
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $code
