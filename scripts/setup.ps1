<#
.SYNOPSIS
    Installs everything needed to run the IPO Intelligence platform on Windows, then
    prepares the backend and frontend.

.DESCRIPTION
    Three things happen, in order, and each is skippable:

      1. Prerequisites. A compatible Python, Node.js, and - only if you ask for them -
         Docker Desktop or PostgreSQL, installed through winget. Nothing is installed
         without printing the exact command first and asking, unless -Yes is passed.
      2. Backend. A virtual environment, pinned dependencies, a .env file, the database
         schema through Alembic, and the starting factor weights.
      3. Frontend. npm dependencies.

    The script is idempotent: an existing venv, .env or node_modules is left alone unless
    -Recreate is passed. It never drops a database.

.PARAMETER Mode
    local  - run the services directly on this machine (default).
    docker - only check for Docker and tell you the compose command to use.

.PARAMETER Database
    sqlite   - a file database, no server to install (default; fine for development).
    postgres - expect a PostgreSQL server; the connection string is written to .env but
               the server itself is only installed if you also pass -InstallPostgres.

.PARAMETER PythonExe
    Path to the interpreter to build the venv from. Skips interpreter discovery.

.PARAMETER Check
    Report what is installed and what is missing, then exit. Changes nothing.

.PARAMETER Recreate
    Delete and rebuild the venv, and reinstall node_modules from the lockfile.

.PARAMETER SkipSystem
    Never install a system tool. Missing prerequisites become errors instead.

.PARAMETER SkipFrontend
    Prepare the backend only.

.PARAMETER InstallPostgres
    Also install PostgreSQL 16 through winget when -Db postgres is used.

.PARAMETER RunTests
    Run the backend suite and the frontend typecheck at the end. Adds roughly 8 minutes.

.PARAMETER Yes
    Assume yes for every install prompt. Use in CI.

.EXAMPLE
    .\scripts\setup.ps1 -Check

.EXAMPLE
    .\scripts\setup.ps1

.EXAMPLE
    .\scripts\setup.ps1 -Database postgres -Yes -RunTests
#>

[CmdletBinding()]
param(
    [ValidateSet('local', 'docker')]
    [string]$Mode = 'local',

    [ValidateSet('sqlite', 'postgres')]
    [string]$Database = 'sqlite',

    [string]$PythonExe,

    [switch]$Check,
    [switch]$Recreate,
    [switch]$SkipSystem,
    [switch]$SkipFrontend,
    [switch]$InstallPostgres,
    [switch]$RunTests,
    [switch]$Yes
)

$ErrorActionPreference = 'Stop'

# --------------------------------------------------------------------------------------
# Versions this project is known to work with.
#
# The Python ceiling is not caution: the pinned numpy, pandas, scikit-learn and PyMuPDF
# releases in backend/requirements.txt publish no wheels for 3.13 or 3.14, so pip falls
# back to building them from source and fails without a C toolchain. 3.10 is the floor
# because app/core/enums.py backports StrEnum only that far.
# --------------------------------------------------------------------------------------
$PythonMinMinor = 10
$PythonMaxMinor = 12
$PythonPreferred = @('3.12', '3.11', '3.10')
$NodeMinMajor = 20

$WingetPython = 'Python.Python.3.12'
$WingetNode = 'OpenJS.NodeJS.LTS'
$WingetDocker = 'Docker.DockerDesktop'
$WingetPostgres = 'PostgreSQL.PostgreSQL.16'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot 'backend'
$FrontendDir = Join-Path $RepoRoot 'frontend'
$VenvDir = Join-Path $BackendDir '.venv'
$VenvPython = Join-Path $VenvDir 'Scripts\python.exe'
$EnvFile = Join-Path $RepoRoot '.env'
$EnvExample = Join-Path $RepoRoot '.env.example'

$script:Problems = @()

function Write-Step {
    param([string]$Text)
    Write-Host ''
    Write-Host "==> $Text" -ForegroundColor Cyan
}

function Write-Ok {
    param([string]$Text)
    Write-Host "    [ok]   $Text" -ForegroundColor Green
}

function Write-Info {
    param([string]$Text)
    Write-Host "    ...    $Text" -ForegroundColor Gray
}

function Write-Warn {
    param([string]$Text)
    Write-Host "    [warn] $Text" -ForegroundColor Yellow
}

function Write-Bad {
    param([string]$Text)
    Write-Host "    [miss] $Text" -ForegroundColor Red
    $script:Problems += $Text
}

function Test-Tool {
    param([string]$Name)
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

function Invoke-Checked {
    <#
        Runs a native command and throws on a non-zero exit code, because PowerShell
        does not do that on its own and a failed pip install must stop the script.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$Exe,
        [string[]]$Arguments = @(),
        [string]$WorkingDirectory,
        [string]$What
    )
    if (-not $What) { $What = "$Exe $($Arguments -join ' ')" }
    $previous = Get-Location
    if ($WorkingDirectory) { Set-Location $WorkingDirectory }
    try {
        Write-Info $What
        & $Exe @Arguments
        if ($LASTEXITCODE -ne 0) {
            throw "$What failed with exit code $LASTEXITCODE"
        }
    }
    finally {
        Set-Location $previous
    }
}

function Confirm-Action {
    param([string]$Question)
    if ($Yes) { return $true }
    $answer = Read-Host "$Question [y/N]"
    return ($answer -eq 'y' -or $answer -eq 'Y')
}

function Install-WithWinget {
    param(
        [string]$PackageId,
        [string]$Label
    )
    if ($SkipSystem) {
        Write-Bad "$Label is missing and -SkipSystem was passed. Install $PackageId yourself."
        return $false
    }
    if (-not (Test-Tool 'winget')) {
        Write-Bad "$Label is missing and winget is not available. Install $Label manually."
        return $false
    }
    $command = "winget install --id $PackageId --exact --accept-package-agreements --accept-source-agreements"
    Write-Host "    would run: $command" -ForegroundColor Yellow
    if (-not (Confirm-Action "    Install $Label now?")) {
        Write-Bad "$Label was not installed."
        return $false
    }
    Invoke-Checked -Exe 'winget' -Arguments @(
        'install', '--id', $PackageId, '--exact',
        '--accept-package-agreements', '--accept-source-agreements'
    ) -What $command
    # winget edits the machine PATH, which this process already captured at launch.
    $env:Path = [System.Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
                [System.Environment]::GetEnvironmentVariable('Path', 'User')
    return $true
}

function Get-PythonVersion {
    param([string]$Exe)
    try {
        $raw = & $Exe -c "import sys; print('%d.%d.%d' % sys.version_info[:3])" 2>$null
        if ($LASTEXITCODE -ne 0) { return $null }
        return $raw.Trim()
    }
    catch { return $null }
}

function Test-PythonSupported {
    param([string]$Version)
    if (-not $Version) { return $false }
    $parts = $Version.Split('.')
    if ($parts.Count -lt 2) { return $false }
    if ([int]$parts[0] -ne 3) { return $false }
    $minor = [int]$parts[1]
    return ($minor -ge $PythonMinMinor -and $minor -le $PythonMaxMinor)
}

function Find-SupportedPython {
    <#
        Looks for an interpreter in 3.10-3.12, in this order: an existing project venv,
        the py launcher's registered versions, then whatever `python` resolves to.
        Returns a path, or $null.
    #>
    if ($PythonExe) {
        $version = Get-PythonVersion $PythonExe
        if (Test-PythonSupported $version) { return $PythonExe }
        throw "-PythonExe $PythonExe reports version '$version', which is outside the supported 3.$PythonMinMinor-3.$PythonMaxMinor range."
    }

    if (Test-Path $VenvPython) {
        $version = Get-PythonVersion $VenvPython
        if (Test-PythonSupported $version) {
            Write-Info "existing venv interpreter is Python $version"
            return $VenvPython
        }
        Write-Warn "existing venv is Python $version, outside 3.$PythonMinMinor-3.$PythonMaxMinor; pass -Recreate to rebuild it"
    }

    if (Test-Tool 'py') {
        foreach ($tag in $PythonPreferred) {
            $path = & py "-$tag" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $path) {
                $path = $path.Trim()
                $version = Get-PythonVersion $path
                if (Test-PythonSupported $version) { return $path }
            }
        }
    }

    $onPath = Test-Tool 'python'
    if ($onPath) {
        $version = Get-PythonVersion $onPath
        if (Test-PythonSupported $version) { return $onPath }
        Write-Warn "python on PATH is $version, which cannot install this project's pinned wheels"
    }

    return $null
}

function Resolve-Python {
    $found = Find-SupportedPython
    if ($found) {
        $version = Get-PythonVersion $found
        Write-Ok "Python $version at $found"
        return $found
    }
    Write-Warn "no Python between 3.$PythonMinMinor and 3.$PythonMaxMinor found"
    if (Install-WithWinget -PackageId $WingetPython -Label "Python 3.12") {
        $found = Find-SupportedPython
        if ($found) {
            Write-Ok "Python $(Get-PythonVersion $found) at $found"
            return $found
        }
        Write-Bad "Python installed but no supported interpreter is visible yet. Open a new shell and re-run."
    }
    return $null
}

function Resolve-Node {
    $node = Test-Tool 'node'
    if ($node) {
        $version = (& node --version).Trim().TrimStart('v')
        $major = [int]($version.Split('.')[0])
        if ($major -ge $NodeMinMajor) {
            Write-Ok "Node $version at $node"
            $npm = Test-Tool 'npm'
            if ($npm) {
                Write-Ok "npm $((& npm --version).Trim())"
            }
            else {
                Write-Bad 'npm is not on PATH although node is.'
            }
            return $true
        }
        Write-Warn "Node $version is older than the required $NodeMinMajor"
    }
    else {
        Write-Warn 'Node.js not found'
    }
    if (Install-WithWinget -PackageId $WingetNode -Label "Node.js LTS") {
        if (Test-Tool 'node') {
            Write-Ok "Node $((& node --version).Trim())"
            return $true
        }
        Write-Bad 'Node installed but not visible yet. Open a new shell and re-run.'
    }
    return $false
}

function Write-EnvFile {
    param([string]$DatabaseUrl)

    if ((Test-Path $EnvFile) -and -not $Recreate) {
        Write-Ok ".env already exists, left untouched"
        $existing = Select-String -Path $EnvFile -Pattern '^DATABASE_URL=' -ErrorAction SilentlyContinue
        if ($existing) { Write-Info "it sets $($existing.Line)" }
        return
    }

    if (-not (Test-Path $EnvExample)) {
        throw ".env.example is missing from $RepoRoot; cannot write a .env"
    }

    $lines = Get-Content $EnvExample
    $out = foreach ($line in $lines) {
        if ($line -match '^DATABASE_URL=') { "DATABASE_URL=$DatabaseUrl" }
        elseif ($line -match '^POSTGRES_PASSWORD=') { $line }
        else { $line }
    }
    # No BOM: pydantic-settings reads .env as plain text, and a BOM would become part
    # of the first key's name if the file ever starts with a setting instead of a comment.
    [System.IO.File]::WriteAllLines($EnvFile, [string[]]$out, (New-Object System.Text.UTF8Encoding $false))
    Write-Ok "wrote .env with DATABASE_URL=$DatabaseUrl"
    if ($Database -eq 'postgres') {
        Write-Warn 'set POSTGRES_PASSWORD in .env before using the Docker compose stack'
    }
}

# ======================================================================================
# Report
# ======================================================================================

Write-Host ''
Write-Host 'IPO Intelligence - setup' -ForegroundColor White
Write-Host "repository: $RepoRoot"
Write-Host "mode: $Mode    database: $Database"

if ($Check) {
    Write-Step 'Checking prerequisites only (nothing will be installed or changed)'

    $py = Find-SupportedPython
    if ($py) { Write-Ok "Python $(Get-PythonVersion $py) at $py" }
    else { Write-Bad "no Python 3.$PythonMinMinor-3.$PythonMaxMinor" }

    $node = Test-Tool 'node'
    if ($node) {
        $nv = (& node --version).Trim().TrimStart('v')
        if ([int]($nv.Split('.')[0]) -ge $NodeMinMajor) { Write-Ok "Node $nv" }
        else { Write-Bad "Node $nv is older than $NodeMinMajor" }
    }
    else { Write-Bad 'Node.js' }

    foreach ($pair in @(@('npm', 'npm'), @('git', 'git'), @('docker', 'docker'), @('psql', 'psql'))) {
        $path = Test-Tool $pair[0]
        if ($path) { Write-Ok "$($pair[1]) at $path" }
        else { Write-Info "$($pair[1]) not found (only needed for some paths)" }
    }

    if (Test-Path $VenvPython) { Write-Ok "backend venv present" } else { Write-Info 'backend venv not created yet' }
    if (Test-Path (Join-Path $FrontendDir 'node_modules')) { Write-Ok 'frontend node_modules present' } else { Write-Info 'frontend dependencies not installed yet' }
    if (Test-Path $EnvFile) { Write-Ok '.env present' } else { Write-Info '.env not created yet' }

    Write-Host ''
    if ($script:Problems.Count -eq 0) {
        Write-Host 'Ready to run setup.' -ForegroundColor Green
    }
    else {
        Write-Host "$($script:Problems.Count) prerequisite(s) missing; run this script without -Check to install them." -ForegroundColor Yellow
    }
    exit 0
}

# ======================================================================================
# Docker path - nothing to build locally
# ======================================================================================

if ($Mode -eq 'docker') {
    Write-Step 'Docker mode'
    if (-not (Test-Tool 'docker')) {
        Write-Warn 'Docker not found'
        if (-not (Install-WithWinget -PackageId $WingetDocker -Label 'Docker Desktop')) {
            throw 'Docker is required for -Mode docker.'
        }
        Write-Warn 'Docker Desktop needs a sign-in and a running engine before compose works.'
    }
    else {
        Write-Ok "docker at $(Test-Tool 'docker')"
    }

    Write-EnvFile -DatabaseUrl 'postgresql+psycopg://ipo:ipo@db:5432/ipo_intelligence'
    Write-Host ''
    Write-Host 'Next:' -ForegroundColor White
    Write-Host '    1. Edit .env and set POSTGRES_PASSWORD.'
    Write-Host '    2. docker compose up --build'
    Write-Host '    3. API http://localhost:8000/docs    Dashboard http://localhost:3000'
    exit 0
}

# ======================================================================================
# Prerequisites
# ======================================================================================

Write-Step 'Prerequisites'
$python = Resolve-Python
if (-not $python) { throw 'A supported Python interpreter is required. Nothing further was changed.' }

$nodeReady = $true
if (-not $SkipFrontend) {
    $nodeReady = Resolve-Node
    if (-not $nodeReady) {
        Write-Warn 'continuing with the backend only; re-run without -SkipFrontend once Node is installed'
    }
}

if ($Database -eq 'postgres' -and $InstallPostgres -and -not (Test-Tool 'psql')) {
    Install-WithWinget -PackageId $WingetPostgres -Label 'PostgreSQL 16' | Out-Null
}

# ======================================================================================
# Backend
# ======================================================================================

Write-Step 'Backend virtual environment'

if ($Recreate -and (Test-Path $VenvDir)) {
    Write-Info "removing $VenvDir"
    Remove-Item -Recurse -Force $VenvDir
}

if (Test-Path $VenvPython) {
    Write-Ok "venv already at $VenvDir"
}
else {
    Invoke-Checked -Exe $python -Arguments @('-m', 'venv', $VenvDir) -What "python -m venv backend\.venv"
    Write-Ok "created $VenvDir"
}

$venvVersion = Get-PythonVersion $VenvPython
if (-not (Test-PythonSupported $venvVersion)) {
    throw "The venv interpreter is Python $venvVersion, outside 3.$PythonMinMinor-3.$PythonMaxMinor. Re-run with -Recreate."
}
Write-Ok "venv runs Python $venvVersion"

Write-Step 'Backend dependencies'
Invoke-Checked -Exe $VenvPython -Arguments @('-m', 'pip', 'install', '--upgrade', 'pip', 'wheel') -What 'pip install --upgrade pip wheel'
Invoke-Checked -Exe $VenvPython -Arguments @('-m', 'pip', 'install', '-r', 'requirements-dev.txt') -WorkingDirectory $BackendDir -What 'pip install -r requirements-dev.txt'
Write-Ok 'backend dependencies installed'

Write-Step 'Configuration'
if ($Database -eq 'sqlite') {
    # An absolute path, so the database is the same file whether a command is run from
    # the repository root or from backend/.
    $dbPath = (Join-Path $RepoRoot 'data\ipo.db') -replace '\\', '/'
    $databaseUrl = "sqlite+pysqlite:///$dbPath"
}
else {
    $databaseUrl = 'postgresql+psycopg://ipo:ipo@localhost:5432/ipo_intelligence'
}
Write-EnvFile -DatabaseUrl $databaseUrl

$dataDir = Join-Path $RepoRoot 'data'
foreach ($sub in @('uploads', 'models')) {
    $path = Join-Path $dataDir $sub
    if (-not (Test-Path $path)) { New-Item -ItemType Directory -Force -Path $path | Out-Null }
}
Write-Ok 'data/uploads and data/models exist'

Write-Step 'Database schema'
$env:PYTHONPATH = '.'
try {
    Invoke-Checked -Exe $VenvPython -Arguments @('-m', 'alembic', 'upgrade', 'head') -WorkingDirectory $BackendDir -What 'alembic upgrade head'
    Write-Ok 'schema is at head'
    Invoke-Checked -Exe $VenvPython -Arguments @('manage.py', 'seed-weights') -WorkingDirectory $BackendDir -What 'manage.py seed-weights'
    Write-Ok 'starting factor weights recorded'
}
catch {
    if ($Database -eq 'postgres') {
        Write-Warn 'Could not reach PostgreSQL. Start the server, check DATABASE_URL in .env, then re-run.'
    }
    throw
}

# ======================================================================================
# Frontend
# ======================================================================================

if (-not $SkipFrontend -and $nodeReady) {
    Write-Step 'Frontend dependencies'
    $modules = Join-Path $FrontendDir 'node_modules'
    if ($Recreate -and (Test-Path $modules)) {
        Write-Info 'removing node_modules'
        Remove-Item -Recurse -Force $modules
    }
    if ((Test-Path $modules) -and -not $Recreate) {
        Write-Ok 'node_modules already present'
    }
    elseif (Test-Path (Join-Path $FrontendDir 'package-lock.json')) {
        Invoke-Checked -Exe 'npm' -Arguments @('ci') -WorkingDirectory $FrontendDir -What 'npm ci'
        Write-Ok 'frontend dependencies installed from the lockfile'
    }
    else {
        Invoke-Checked -Exe 'npm' -Arguments @('install') -WorkingDirectory $FrontendDir -What 'npm install'
        Write-Ok 'frontend dependencies installed'
    }
}

# ======================================================================================
# Optional verification
# ======================================================================================

if ($RunTests) {
    Write-Step 'Backend test suite (about 8 minutes)'
    Invoke-Checked -Exe $VenvPython -Arguments @('-m', 'pytest') -WorkingDirectory $BackendDir -What 'pytest'
    Write-Ok 'backend suite passed'

    if (-not $SkipFrontend -and $nodeReady) {
        Write-Step 'Frontend typecheck'
        Invoke-Checked -Exe 'npm' -Arguments @('run', 'typecheck') -WorkingDirectory $FrontendDir -What 'npm run typecheck'
        Write-Ok 'frontend typecheck passed'
    }
}

# ======================================================================================
# What to do next
# ======================================================================================

Write-Host ''
Write-Host 'Setup complete.' -ForegroundColor Green
Write-Host ''
Write-Host 'Start the backend:' -ForegroundColor White
Write-Host "    cd backend"
Write-Host '    $env:PYTHONPATH = "."'
Write-Host '    .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000'
Write-Host ''
Write-Host 'Start the frontend, in a second shell:' -ForegroundColor White
Write-Host '    cd frontend'
Write-Host '    $env:NEXT_PUBLIC_API_BASE = "http://localhost:8000/api/v1"'
Write-Host '    npm run dev'
Write-Host ''
Write-Host 'The platform refuses to predict until it holds verified listing history, so a' -ForegroundColor White
Write-Host 'fresh database shows analysis and a stated refusal. To exercise the full pipeline' -ForegroundColor White
Write-Host 'with marked synthetic fixtures, in a throwaway database:' -ForegroundColor White
Write-Host '    .\.venv\Scripts\python.exe manage.py seed-synthetic --count 180'
Write-Host '    .\.venv\Scripts\python.exe manage.py calibration'
Write-Host '    .\.venv\Scripts\python.exe manage.py backtest'
Write-Host ''
Write-Host 'Full instructions and troubleshooting: SETUP.md' -ForegroundColor White
