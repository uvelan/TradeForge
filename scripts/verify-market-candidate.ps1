param([Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string]$ExpectedSha)
$ErrorActionPreference='Stop'
function Invoke-TradeForgeChecked {
    param([string]$Executable,[string[]]$Arguments)
    & $Executable @Arguments
    if ($LASTEXITCODE) { throw "Verification step failed ($LASTEXITCODE)" }
}
$env:TF_EXPECTED_SHA=$ExpectedSha
$branch='codex/connected-markets-india'
Invoke-TradeForgeChecked git @('fetch','--no-tags','origin',"refs/heads/$branch")
if ((git rev-parse FETCH_HEAD) -cne $ExpectedSha) { throw 'Remote candidate changed' }
$root=Join-Path $env:LOCALAPPDATA ('TF-'+[guid]::NewGuid().ToString('N').Substring(0,10))
$src=Join-Path $HOME ('.codex/worktrees/'+(Split-Path $root -Leaf)+'/TradeForge')
New-Item -ItemType Directory -Path $root | Out-Null
Invoke-TradeForgeChecked git @('-c','core.autocrlf=false','worktree','add','--detach',$src,$ExpectedSha)
Push-Location $src
try {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        Invoke-TradeForgeChecked py @('-3.13','-m','venv',"$root/venv")
    } else {
        Invoke-TradeForgeChecked python @('-m','venv',"$root/venv")
    }
    $python="$root/venv/Scripts/python.exe"
    Invoke-TradeForgeChecked $python @('-c','import sys,struct; assert sys.version_info[:2]==(3,13) and struct.calcsize("P")==8')
    if ((node --version) -notmatch '^v24[.]') { throw 'Node 24 required' }
    $env:TRADEFORGE_STORAGE="$root/profile"
    $env:TRADEFORGE_DATA_DIR="$root/profile/research"
    $env:PYTHONUTF8='1'
    $env:PYTHONNOUSERSITE='1'
    Invoke-TradeForgeChecked $python @('-m','pip','install','-r','requirements.lock')
    Invoke-TradeForgeChecked $python @('-m','pip','check')
    Invoke-TradeForgeChecked npm.cmd @('--prefix','frontend','ci')
    Invoke-TradeForgeChecked node @('frontend/node_modules/@playwright/test/cli.js','install','chromium')
    Invoke-TradeForgeChecked $python @('scripts/verify_changes.py','--windows-public','--plan')
    Invoke-TradeForgeChecked $python @('scripts/verify_changes.py','--full','--plan')
    if ($env:TRADEFORGE_T10_SOURCE_STORAGE -and $env:TRADEFORGE_COMPARISON_SOURCE_DIR -and $env:TRADEFORGE_MIDNIGHT_QUOTES) {
        Invoke-TradeForgeChecked $python @('-m','scripts.verification_sources')
    }
    & $python -m scripts.private_markets --out "$root/private-evidence" *> "$root/verification.log"
    $code=$LASTEXITCODE
    if (Test-Path "$root/private-evidence/report.json") {
        $report=Get-Content -Raw "$root/private-evidence/report.json" | ConvertFrom-Json
        $report.results | Select-Object job,status,tests | Format-Table | Out-String | Write-Output
    } else { throw 'Missing report. Inspect private verification log.' }
    Write-Output "Private evidence retained in local application data under $(Split-Path $root -Leaf)"
} finally {
    Pop-Location
}
exit $code
