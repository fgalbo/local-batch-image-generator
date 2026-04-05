$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectRoot

$apiKeysUrl = "https://platform.openai.com/api-keys"
$billingOverviewUrl = "https://platform.openai.com/settings/organization/billing/overview"
$creditBalanceUrl = "https://platform.openai.com/settings/organization/billing/credit-balance"

function Prompt-ForOpenAIApiKey {
    Write-Host ""
    Write-Host "This app uses an OpenAI API Platform key." -ForegroundColor Yellow
    Write-Host "It does not use your ChatGPT website login by itself." -ForegroundColor Yellow
    Write-Host ""
    Write-Host "If you need a key, use these OpenAI pages:" -ForegroundColor Cyan
    Write-Host "  API keys:        $apiKeysUrl"
    Write-Host "  Billing:         $billingOverviewUrl"
    Write-Host "  Credit balance:  $creditBalanceUrl"
    Write-Host ""

    $openPages = Read-Host "Open those OpenAI pages in your browser now? (Y/n)"
    if ([string]::IsNullOrWhiteSpace($openPages) -or $openPages -match "^[Yy]") {
        Start-Process $apiKeysUrl
        Start-Process $billingOverviewUrl
        Start-Process $creditBalanceUrl
        Write-Host ""
        Write-Host "Use the API keys page to create a new secret key, then paste it here." -ForegroundColor Green
        Write-Host "If image generation later fails with billing or quota errors, check billing and credit balance." -ForegroundColor Green
        Write-Host ""
    }

    while ($true) {
        $secureKey = Read-Host "Paste your OPENAI_API_KEY (input is hidden)" -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
        try {
            $plainKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
        }
        finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }

        if ([string]::IsNullOrWhiteSpace($plainKey)) {
            Write-Host "No API key was entered." -ForegroundColor Yellow
            continue
        }

        if ($plainKey -notmatch "^sk-[A-Za-z0-9_-]+$") {
            Write-Host ""
            Write-Host "That does not look like a typical OpenAI API key." -ForegroundColor Yellow
            Write-Host "Paste the secret key from the OpenAI API keys page, not a project name or account email." -ForegroundColor Yellow
            Write-Host ""
            $continueAnyway = Read-Host "Save it anyway? (y/N)"
            if (-not ($continueAnyway -match "^[Yy]")) {
                continue
            }
        }

        return $plainKey
    }
}

Write-Host ""
Write-Host "Local Batch Image Generator setup" -ForegroundColor Cyan
Write-Host ""

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python was not found on PATH. Install Python 3.10+ first, then re-run this script."
}

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment..."
    python -m venv .venv
}

Write-Host "Installing dependencies..."
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt

$existingKey = [System.Environment]::GetEnvironmentVariable("OPENAI_API_KEY", "User")
if ([string]::IsNullOrWhiteSpace($existingKey)) {
    $plainKey = Prompt-ForOpenAIApiKey
    [System.Environment]::SetEnvironmentVariable("OPENAI_API_KEY", $plainKey, "User")
    $env:OPENAI_API_KEY = $plainKey
    Write-Host "OPENAI_API_KEY saved to your Windows user environment." -ForegroundColor Green
}
else {
    $env:OPENAI_API_KEY = $existingKey
    Write-Host "OPENAI_API_KEY already exists in your Windows user environment." -ForegroundColor Green
    Write-Host "If you want to replace it later, run SET_API_KEY.bat." -ForegroundColor Green
}

if (-not (Test-Path ".\prompts_to_generate.txt")) {
    Copy-Item ".\sample.txt" ".\prompts_to_generate.txt"
}

Write-Host ""
Write-Host "Opening prompts_to_generate.txt in Notepad..." -ForegroundColor Cyan
Start-Process notepad.exe -ArgumentList (Join-Path $projectRoot "prompts_to_generate.txt")

Write-Host "Launching the app..." -ForegroundColor Cyan
& ".\.venv\Scripts\python.exe" app.py
