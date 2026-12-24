param(
    [string]$Repository = "kevin-1-art/local-endpoint-lab",
    [switch]$Silent
)

$ErrorActionPreference = "Stop"

if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    throw "GitHub CLI (gh) is required for private repository downloads. Install it with: winget install --id GitHub.cli"
}
gh auth status *> $null
if ($LASTEXITCODE -ne 0) {
    gh auth login
}

$release = gh api "repos/$Repository/releases/latest" | ConvertFrom-Json
$asset = $release.assets | Where-Object { $_.name -eq "EndpointLab-Setup.exe" } | Select-Object -First 1
if (-not $asset) {
    throw "EndpointLab-Setup.exe was not found in the latest release."
}

$download = Join-Path $env:TEMP "EndpointLab-Setup.exe"
gh api "repos/$Repository/releases/assets/$($asset.id)" -H "Accept: application/octet-stream" --output $download

$arguments = @()
if ($Silent) {
    $arguments += "/VERYSILENT"
    $arguments += "/SUPPRESSMSGBOXES"
    $arguments += "/NORESTART"
}
Start-Process -FilePath $download -ArgumentList $arguments -Wait
