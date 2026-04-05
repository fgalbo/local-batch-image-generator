$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectRoot

$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    throw "Project virtual environment not found at .venv. Create it first or run FIRST_RUN_SETUP.bat."
}

Write-Host ""
Write-Host "Building shareable Windows release..." -ForegroundColor Cyan
Write-Host ""

& $venvPython -m pip install -r requirements.txt | Out-Host

$pyInstallerInstalled = $false
try {
    & $venvPython -m pip show pyinstaller *> $null
    if ($LASTEXITCODE -eq 0) {
        $pyInstallerInstalled = $true
    }
}
catch {
    $pyInstallerInstalled = $false
}

if (-not $pyInstallerInstalled) {
    Write-Host "Installing PyInstaller..." -ForegroundColor Cyan
    & $venvPython -m pip install pyinstaller | Out-Host
}

$buildPath = Join-Path $projectRoot "build"
$distPath = Join-Path $projectRoot "dist"
$releaseBase = Join-Path $projectRoot "release"
$releaseRoot = Join-Path $releaseBase "LocalBatchImageGenerator-Windows"
$zipPath = Join-Path $releaseBase "LocalBatchImageGenerator-Windows.zip"

foreach ($path in @($buildPath, $distPath, $releaseRoot)) {
    if (Test-Path $path) {
        Remove-Item -LiteralPath $path -Recurse -Force
    }
}

if (-not (Test-Path $releaseBase)) {
    New-Item -ItemType Directory -Path $releaseBase | Out-Null
}

& $venvPython -m PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --name "Local Batch Image Generator" `
    app.py | Out-Host

$builtAppPath = Join-Path $distPath "Local Batch Image Generator"
if (-not (Test-Path $builtAppPath)) {
    throw "PyInstaller build did not create the expected dist folder."
}

New-Item -ItemType Directory -Path $releaseRoot | Out-Null

Copy-Item -Path (Join-Path $builtAppPath "*") -Destination $releaseRoot -Recurse -Force
Copy-Item -Path ".\release_assets\FIRST_TIME_SETUP.bat" -Destination (Join-Path $releaseRoot "FIRST_TIME_SETUP.bat") -Force
Copy-Item -Path ".\release_assets\START_APP.bat" -Destination (Join-Path $releaseRoot "START_APP.bat") -Force
Copy-Item -Path ".\release_assets\README_SHAREABLE.txt" -Destination (Join-Path $releaseRoot "README.txt") -Force
Copy-Item -Path ".\SET_API_KEY.bat" -Destination (Join-Path $releaseRoot "SET_API_KEY.bat") -Force
Copy-Item -Path ".\set_api_key.ps1" -Destination (Join-Path $releaseRoot "set_api_key.ps1") -Force
Copy-Item -Path ".\EDIT_PROMPTS.bat" -Destination (Join-Path $releaseRoot "EDIT_PROMPTS.bat") -Force
Copy-Item -Path ".\prompts_to_generate.txt" -Destination (Join-Path $releaseRoot "prompts_to_generate.txt") -Force
Copy-Item -Path ".\immune_roguelike_asset_prompts.json" -Destination (Join-Path $releaseRoot "immune_roguelike_asset_prompts.json") -Force
Copy-Item -Path ".\.env.example" -Destination (Join-Path $releaseRoot ".env.example") -Force
Copy-Item -Path ".\sample.txt" -Destination (Join-Path $releaseRoot "sample.txt") -Force
Copy-Item -Path ".\sample.csv" -Destination (Join-Path $releaseRoot "sample.csv") -Force
Copy-Item -Path ".\sample.json" -Destination (Join-Path $releaseRoot "sample.json") -Force

if (Test-Path $zipPath) {
    Remove-Item -LiteralPath $zipPath -Force
}

Compress-Archive -Path (Join-Path $releaseRoot "*") -DestinationPath $zipPath

Write-Host ""
Write-Host "Release folder created:" -ForegroundColor Green
Write-Host "  $releaseRoot"
Write-Host ""
Write-Host "Zip created:" -ForegroundColor Green
Write-Host "  $zipPath"
Write-Host ""
Write-Host "This release does not include your API key." -ForegroundColor Green
