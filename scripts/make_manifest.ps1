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

$SetupName = "DirectTrans-Setup_v$Version.exe"
$AppName = "DirectTrans_v$Version.exe"
$LauncherName = "dtlauncher_v$Version.exe"

$SetupPath = Join-Path $DistDir $SetupName
$AppPath = Join-Path $DistDir $AppName
$LauncherPath = Join-Path $DistDir $LauncherName

foreach ($p in @($SetupPath, $AppPath, $LauncherPath)) {
    if (-not (Test-Path -LiteralPath $p -PathType Leaf)) {
        throw "Missing exact version artifact: $p"
    }
}

function Get-ArtifactMeta([string]$FilePath, [string]$FileName) {
    $item = Get-Item -LiteralPath $FilePath
    $hash = (Get-FileHash -LiteralPath $FilePath -Algorithm SHA256).Hash.ToLowerInvariant()
    return [ordered]@{
        name   = $FileName
        sha256 = $hash
        size   = [int64]$item.Length
    }
}

$Manifest = [ordered]@{
    schema            = 1
    version           = $Version
    app_protocol      = 1
    launcher_protocol = 1
    config_schema     = 1
    files             = [ordered]@{
        setup    = Get-ArtifactMeta -FilePath $SetupPath -FileName $SetupName
        app      = Get-ArtifactMeta -FilePath $AppPath -FileName $AppName
        launcher = Get-ArtifactMeta -FilePath $LauncherPath -FileName $LauncherName
    }
}

$OutPath = Join-Path $DistDir "release-manifest.json"
$Json = $Manifest | ConvertTo-Json -Depth 5
[System.IO.File]::WriteAllText($OutPath, $Json + "`n", [System.Text.UTF8Encoding]::new($false))
Write-Host "Wrote $OutPath for version $Version"
