param(
    [string]$Version = "",
    [string]$DistDir = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($DistDir)) {
    $DistDir = Join-Path $RepoRoot "dist"
}
if ([string]::IsNullOrWhiteSpace($Version)) {
    $Version = (& python (Join-Path $PSScriptRoot "print_app_version.py")).Trim()
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($Version)) {
        throw "Failed to determine APP_VERSION from scripts/print_app_version.py"
    }
}

$ExactFiles = @(
    "DirectTrans-Setup_v$Version.exe",
    "DirectTrans_v$Version.exe",
    "dtlauncher_v$Version.exe",
    "release-manifest.json"
)

$Lines = [System.Collections.Generic.List[string]]::new()
foreach ($name in $ExactFiles) {
    $fullPath = Join-Path $DistDir $name
    if (-not (Test-Path -LiteralPath $fullPath -PathType Leaf)) {
        throw "Missing exact version artifact for checksums: $fullPath"
    }
    $hash = (Get-FileHash -LiteralPath $fullPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $Lines.Add("$hash  $name")
}

$OutPath = Join-Path $DistDir "SHA256SUMS.txt"
$Content = ($Lines -join "`n") + "`n"
[System.IO.File]::WriteAllText($OutPath, $Content, [System.Text.UTF8Encoding]::new($false))
Write-Host "Wrote $OutPath for version $Version"
