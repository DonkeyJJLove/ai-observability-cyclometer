param(
    [string]$State = (Join-Path $PSScriptRoot '..\.runtime'),
    [string]$Python = 'python',
    [int]$Port = 18880,
    [int]$ProxyPort = 18881,
    [string[]]$Backend = @(),
    [string[]]$Watch = @(),
    [double]$AnalyzeEvery = 0,
    [switch]$NoModel
)
$ErrorActionPreference = 'Stop'
$LaunchArguments = @((Join-Path $PSScriptRoot 'launch_service.py'), '--state', $State, '--port', "$Port", '--proxy-port', "$ProxyPort", '--analyze-every', "$AnalyzeEvery")
foreach ($Item in $Backend) { $LaunchArguments += @('--backend', $Item) }
foreach ($Item in $Watch) { $LaunchArguments += @('--watch', $Item) }
if ($NoModel) { $LaunchArguments += '--no-model' }
& $Python @LaunchArguments
exit $LASTEXITCODE
