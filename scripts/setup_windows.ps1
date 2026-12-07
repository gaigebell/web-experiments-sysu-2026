param(
    [string]$BasePython = ""
)

$ErrorActionPreference = 'Stop'
$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$venvRoot = Join-Path $projectRoot '.venv'
$venvPython = Join-Path $venvRoot 'Scripts\python.exe'

# Prefer an explicit interpreter; otherwise use the 3.13 launcher runtime.
# The script does not install a global Python runtime or modify PATH/policies.
if (-not (Test-Path -LiteralPath $venvPython)) {
    if (Test-Path -LiteralPath $venvRoot) {
        throw 'An incomplete .venv already exists. Inspect or rename it before retrying.'
    }
    $runtimeArgs = @()
    if ($BasePython) {
        $pythonLauncher = (Get-Command $BasePython -ErrorAction Stop).Source
    } elseif (Get-Command py -ErrorAction SilentlyContinue) {
        $pythonLauncher = (Get-Command py -ErrorAction Stop).Source
        $runtimeArgs = @('-3.13')
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        $pythonLauncher = (Get-Command python -ErrorAction Stop).Source
    } else {
        throw 'Install Python 3.13 (64-bit), reopen PowerShell, then rerun this script.'
    }
    & $pythonLauncher @runtimeArgs -m venv $venvRoot
    if ($LASTEXITCODE -ne 0) { throw 'Virtual environment creation failed.' }
}

& $venvPython --version
if ($LASTEXITCODE -ne 0) { throw 'The virtual environment interpreter cannot run.' }

# requirements.txt intentionally has no external packages. --no-index keeps
# this milestone offline and avoids downloading large compute libraries.
& $venvPython -m pip install --disable-pip-version-check --no-index -r (Join-Path $projectRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Dependency check failed.' }

Push-Location -LiteralPath $projectRoot
try {
    & $venvPython -B -m main.check_environment --require-venv
    if ($LASTEXITCODE -ne 0) { throw 'Environment verification failed.' }
} finally {
    Pop-Location
}
Write-Output 'CoMesh environment is ready. Use .\.venv\Scripts\python.exe; activation is optional.'
