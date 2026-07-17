Set-Location $PSScriptRoot
Write-Host "Activating virtual environment..."
if (Test-Path ".\.venv\Scripts\Activate.ps1") {
    & ".\.venv\Scripts\Activate.ps1"
} else {
    Write-Host "Warning: .venv not found!" -ForegroundColor Yellow
}
Write-Host "Starting app.py..."
python app.py
