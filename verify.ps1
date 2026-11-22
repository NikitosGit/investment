<#
.SYNOPSIS
    Run backend and frontend checks for the investment tracker.

.DESCRIPTION
    Backend: ruff check, ruff format --check and pytest (via uv).
    Frontend: Karma tests in headless Chrome/Edge and a production build.
    CHROME_BIN is detected automatically unless it is already set.

    The script fails fast, never touches the real SQLite database (tests use a
    temporary one), never runs migrations or a server, and never commits.

.PARAMETER BackendOnly
    Run only the backend checks.

.PARAMETER FrontendOnly
    Run only the frontend checks.

.PARAMETER SkipTests
    Skip pytest and the frontend Karma run. Linters and the build still run.

.PARAMETER SkipBuild
    Skip the frontend production build.

.PARAMETER Help
    Show this help and exit.

.EXAMPLE
    .\verify.ps1

.EXAMPLE
    .\verify.ps1 -BackendOnly

.EXAMPLE
    .\verify.ps1 -FrontendOnly -SkipBuild

.EXAMPLE
    .\verify.ps1 -BackendOnly -SkipTests
#>
[CmdletBinding()]
param(
    [switch]$BackendOnly,
    [switch]$FrontendOnly,
    [switch]$SkipTests,
    [switch]$SkipBuild,
    [switch]$Help
)

$ErrorActionPreference = 'Stop'

if ($Help) {
    Get-Help $PSCommandPath -Detailed | Out-String | Write-Host
    exit 0
}

if ($BackendOnly -and $FrontendOnly) {
    Write-Host 'Нельзя одновременно указать -BackendOnly и -FrontendOnly.' -ForegroundColor Red
    exit 2
}
if ($FrontendOnly -and $SkipTests -and $SkipBuild) {
    Write-Host 'Для -FrontendOnly нечего проверять: указаны -SkipTests и -SkipBuild.' -ForegroundColor Red
    exit 2
}

$root = $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($root)) {
    $root = Split-Path -Parent $MyInvocation.MyCommand.Path
}

$backendDir = Join-Path $root 'backend'
$frontendDir = Join-Path $root 'frontend'
$runBackend = -not $FrontendOnly
$runFrontend = -not $BackendOnly

function Write-Step([string]$Message) {
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Skip([string]$Message) {
    Write-Host "--- пропущено: $Message" -ForegroundColor Yellow
}

function Assert-Command([string]$Name, [string]$Hint) {
    $command = Get-Command $Name -ErrorAction SilentlyContinue
    if (-not $command) {
        throw "Не найдена команда '$Name'. $Hint"
    }
    return $command.Source
}

function Get-UvCommand {
    $command = Get-Command uv -ErrorAction SilentlyContinue
    if ($command) {
        return @{ FilePath = $command.Source; Arguments = @() }
    }

    $python = Get-Command python -ErrorAction SilentlyContinue
    if (-not $python) {
        throw 'Не найдены uv и python. Установите uv (https://docs.astral.sh/uv/) или Python 3.12 с модулем uv.'
    }

    $null = & $python.Source -m uv --version 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw 'python найден, но модуль uv недоступен. Выполните: python -m pip install uv.'
    }
    Write-Host 'uv не найден в PATH, используется python -m uv.' -ForegroundColor Yellow
    return @{ FilePath = $python.Source; Arguments = @('-m', 'uv') }
}

function Invoke-Checked([string]$FilePath, [string[]]$Arguments, [string]$Description) {
    Write-Step $Description
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Description завершилась с ошибкой (код выхода: $LASTEXITCODE)."
    }
}

function Find-Browser {
    if ($env:CHROME_BIN -and (Test-Path -LiteralPath $env:CHROME_BIN -PathType Leaf)) {
        return $env:CHROME_BIN
    }

    $candidates = @(
        "$env:ProgramFiles\Google\Chrome\Application\chrome.exe"
        "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe"
        "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
        "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
        "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
        "$env:LOCALAPPDATA\Microsoft\Edge\Application\msedge.exe"
    )

    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return $candidate
        }
    }
    return $null
}

try {
    if ($runBackend) {
        $uv = Get-UvCommand

        Push-Location $backendDir
        try {
            Invoke-Checked $uv.FilePath ($uv.Arguments + @('run', 'ruff', 'check', '.')) `
                'backend: ruff check'
            Invoke-Checked $uv.FilePath ($uv.Arguments + @('run', 'ruff', 'format', '--check', '.')) `
                'backend: ruff format --check'

            if ($SkipTests) {
                Write-Skip 'backend pytest (-SkipTests)'
            }
            else {
                Invoke-Checked $uv.FilePath ($uv.Arguments + @('run', 'pytest')) 'backend: pytest'
            }
        }
        finally {
            Pop-Location
        }
    }

    if ($runFrontend) {
        $npm = Assert-Command 'npm' 'Установите Node.js 20/22/24 LTS и npm.'
        Assert-Command 'node' 'Установите Node.js 20/22/24 LTS.' | Out-Null

        Push-Location $frontendDir
        try {
            if ($SkipTests) {
                Write-Skip 'frontend test:ci (-SkipTests)'
            }
            else {
                if (-not (Test-Path -LiteralPath (Join-Path $frontendDir 'node_modules') -PathType Container)) {
                    throw 'Не найден frontend/node_modules. Выполните: cd frontend; npm ci.'
                }

                $browser = Find-Browser
                if (-not $browser) {
                    throw 'Не найден Chrome или Edge. Установите браузер или задайте переменную CHROME_BIN.'
                }
                Write-Step "frontend browser: $browser"
                $env:CHROME_BIN = $browser

                Invoke-Checked $npm @('run', 'test:ci') 'frontend: test:ci'
            }

            if ($SkipBuild) {
                Write-Skip 'frontend build (-SkipBuild)'
            }
            else {
                Invoke-Checked $npm @('run', 'build') 'frontend: build'
            }
        }
        finally {
            Pop-Location
        }
    }

    Write-Host 'Все проверки пройдены.' -ForegroundColor Green
    exit 0
}
catch {
    Write-Host "Проверка не пройдена: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
