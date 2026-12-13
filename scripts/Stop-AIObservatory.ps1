param(
    [string]$State = (Join-Path $PSScriptRoot '..\.runtime'),
    [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
& $Python -B -m ai_observatory --state $State stop
exit $LASTEXITCODE
