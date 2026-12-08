param(
    [switch]$SkipAppBuild,
    [string]$IsccPath = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$Version = (& python (Join-Path $PSScriptRoot "print_app_version.py")).Trim()
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($Version)) {
    throw "Failed to read APP_VERSION"
}

if ([string]::IsNullOrWhiteSpace($IsccPath)) {
    $Candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )
    foreach ($c in $Candidates) {
        if (Test-Path -LiteralPath $c -PathType Leaf) {
            $IsccPath = $c
            break
        }
    }
}
if ([string]::IsNullOrWhiteSpace($IsccPath) -or -not (Test-Path -LiteralPath $IsccPath -PathType Leaf)) {
    throw "ISCC.exe (Inno Setup 6) not found."
}

if (-not $SkipAppBuild) {
    Write-Host "Building DirectTrans_v$Version.exe..."
    & python -m PyInstaller --clean --noconfirm DirectTrans.spec
    if ($LASTEXITCODE -ne 0) { throw "DirectTrans.spec build failed ($LASTEXITCODE)" }
}

Write-Host "Building dtlauncher_v$Version.exe..."
& python -m PyInstaller --clean --noconfirm installer\launcher.spec
if ($LASTEXITCODE -ne 0) { throw "installer/launcher.spec build failed ($LASTEXITCODE)" }

$AppExe = Join-Path $RepoRoot "dist\DirectTrans_v$Version.exe"
$LauncherExe = Join-Path $RepoRoot "dist\dtlauncher_v$Version.exe"

Write-Host "Compiling installer\directtrans.iss with $IsccPath..."
& $IsccPath "/DAppVersion=$Version" "/DAppExe=$AppExe" "/DLauncherExe=$LauncherExe" "installer\directtrans.iss"
if ($LASTEXITCODE -ne 0) { throw "ISCC.exe failed ($LASTEXITCODE)" }

& pwsh -NoProfile -File (Join-Path $PSScriptRoot "make_manifest.ps1") -Version $Version
if ($LASTEXITCODE -ne 0) { throw "make_manifest.ps1 failed ($LASTEXITCODE)" }

& pwsh -NoProfile -File (Join-Path $PSScriptRoot "make_checksums.ps1") -Version $Version
if ($LASTEXITCODE -ne 0) { throw "make_checksums.ps1 failed ($LASTEXITCODE)" }

Write-Host "Build completed for DirectTrans v$Version"
