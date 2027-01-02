param([switch]$Dev)

$ErrorActionPreference = 'Stop'
$backendPath = Join-Path $PSScriptRoot 'backend'
$pythonPath = Join-Path $backendPath '.venv\Scripts\python.exe'
$envPath = Join-Path $backendPath '.env'

if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    Write-Error 'Missing backend\.venv. Create it and install backend\requirements.txt as described in README.md.'
}
if (-not (Test-Path -LiteralPath $envPath -PathType Leaf)) {
    Write-Error 'Missing backend\.env. Copy backend\.env.example to backend\.env and check your settings.'
}

$launchArgs = @('-m', 'quizforge.launch')
if ($Dev) { $launchArgs += '--dev' }

Push-Location -LiteralPath $backendPath
try {
    & $pythonPath @launchArgs
    $launchExit = $LASTEXITCODE
}
finally {
    Pop-Location
}
exit $launchExit
