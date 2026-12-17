$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$Version = (& python (Join-Path $PSScriptRoot "print_app_version.py")).Trim()
$DistDir = Join-Path $RepoRoot "dist"
$SetupExe = Join-Path $DistDir "DirectTrans-Setup_v$Version.exe"
$ManifestPath = Join-Path $DistDir "release-manifest.json"
if (-not (Test-Path -LiteralPath $SetupExe)) { throw "Missing $SetupExe" }
if (-not (Test-Path -LiteralPath $ManifestPath)) { throw "Missing $ManifestPath" }
$Manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json

$SmokeRoot = Join-Path $env:TEMP ("dt-app-install-smoke-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
$InstallDir = Join-Path $SmokeRoot "Programs\DirectTrans"
$LocalAppData = Join-Path $SmokeRoot "Local"
$RoamingAppData = Join-Path $SmokeRoot "Roaming"
$StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\DirectTrans"
$DesktopDir = [Environment]::GetFolderPath("Desktop")
$ProgramsDir = [Environment]::GetFolderPath("Programs")
$TaskbarPinnedDir = Join-Path ([Environment]::GetFolderPath("ApplicationData")) "Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"
$SmokeOldDesktopLnk = Join-Path $DesktopDir "DirectTrans_SmokeOld_v2.0.19.lnk"
$SmokeKeepLauncherLnk = Join-Path $DesktopDir "DirectTrans_SmokeKeep_Launcher.lnk"
$SmokeKeepOtherLnk = Join-Path $DesktopDir "DirectTrans_SmokeKeep_Other.lnk"
$SmokeOldProgramsLnk = Join-Path $ProgramsDir "DirectTrans_SmokeOld_v2.0.18.lnk"
$SmokeOldSubLnk = Join-Path $StartMenuDir "DirectTrans_SmokeOld_Sub_v2.0.19.lnk"
$SmokeOldTaskbarLnk = $null
$DesktopDirectTransLnk = Join-Path $DesktopDir "DirectTrans.lnk"
$DesktopLnkBackup = Join-Path $SmokeRoot "backup_desktop_DirectTrans.lnk"
$StartMenuBackup = Join-Path $SmokeRoot "backup_startmenu"
$UninstallRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{A9C5D7B2-6F4A-4B2E-9D1C-3E8F7A2B4C1D}_is1"
$RunKeyPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$RunValueName = "DirectTrans"
$LegacyExtraRunName = "DirectTrans_v2.0.18"
$NonDirectTransRunName = "SmokeNonDirectTransApp"

New-Item -ItemType Directory -Path $LocalAppData, $RoamingAppData -Force | Out-Null

# Snapshot existing HKCU Run value, Start Menu, Desktop shortcut, and Inno Uninstall PreviousData
$HadRunBefore = $false
$OldRunValue = $null
if (Test-Path -LiteralPath $RunKeyPath) {
    $props = Get-ItemProperty -LiteralPath $RunKeyPath -Name $RunValueName -ErrorAction SilentlyContinue
    if ($null -ne $props -and $null -ne $props.$RunValueName) {
        $HadRunBefore = $true
        $OldRunValue = $props.$RunValueName
    }
}
$HadStartMenuBefore = Test-Path -LiteralPath $StartMenuDir
if ($HadStartMenuBefore) {
    New-Item -ItemType Directory -Path $StartMenuBackup -Force | Out-Null
    Copy-Item -Path (Join-Path $StartMenuDir "*") -Destination $StartMenuBackup -Recurse -Force -ErrorAction SilentlyContinue
}
$HadDesktopLnkBefore = Test-Path -LiteralPath $DesktopDirectTransLnk
if ($HadDesktopLnkBefore) {
    Copy-Item -LiteralPath $DesktopDirectTransLnk -Destination $DesktopLnkBackup -Force
    Remove-Item -LiteralPath $DesktopDirectTransLnk -Force
}
$HadUninstallRegBefore = $false
$OldUninstallRegEntries = @()
if (Test-Path -LiteralPath $UninstallRegPath) {
    $HadUninstallRegBefore = $true
    $regKey = Get-Item -LiteralPath $UninstallRegPath
    foreach ($valName in $regKey.GetValueNames()) {
        $OldUninstallRegEntries += [pscustomobject]@{
            Name  = $valName
            Value = $regKey.GetValue($valName, $null, [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
            Kind  = $regKey.GetValueKind($valName)
        }
    }
    Remove-Item -LiteralPath $UninstallRegPath -Force
}

$OrigLocal = $env:LOCALAPPDATA
$OrigRoaming = $env:APPDATA
$env:LOCALAPPDATA = $LocalAppData
$env:APPDATA = $RoamingAppData

function Assert-True([bool]$Cond, [string]$Msg) {
    if (-not $Cond) { throw "ASSERTION FAILED: $Msg" }
}

function New-SmokeShortcut([string]$ShortcutPath, [string]$TargetPath) {
    $parent = Split-Path -Parent $ShortcutPath
    if (-not (Test-Path -LiteralPath $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    $ws = New-Object -ComObject WScript.Shell
    $sc = $ws.CreateShortcut($ShortcutPath)
    $sc.TargetPath = $TargetPath
    $sc.Save()
}

function Stop-SmokeDirectTrans([string]$RootDir) {
    $prefix = ($RootDir.TrimEnd("\") + "\").ToLowerInvariant()
    $procs = Get-CimInstance Win32_Process -Filter "Name LIKE 'DirectTrans%'" -ErrorAction SilentlyContinue
    foreach ($pr in $procs) {
        if ($pr.ExecutablePath -and $pr.ExecutablePath.ToLowerInvariant().StartsWith($prefix)) {
            Stop-Process -Id $pr.ProcessId -Force -ErrorAction SilentlyContinue
        }
    }
}

function Invoke-InnoWait([string]$ExePath, [string[]]$ArgList) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $ExePath
    $psi.Arguments = ($ArgList -join ' ')
    $psi.UseShellExecute = $false
    $p = [System.Diagnostics.Process]::Start($psi)
    $ok = $p.WaitForExit(120000)
    if (-not $ok) {
        Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
        throw "Process timed out: $ExePath $($ArgList -join ' ')"
    }
    $p.WaitForExit()
    return $p.ExitCode
}

function Invoke-UninstallWait([string]$UninsExePath, [string[]]$ArgList, [string]$LogFilePath) {
    if (Test-Path -LiteralPath $LogFilePath) { Remove-Item -LiteralPath $LogFilePath -Force }
    $null = Invoke-InnoWait $UninsExePath $ArgList
    $deadline = (Get-Date).AddSeconds(30)
    while ((Get-Date) -lt $deadline) {
        if ((Test-Path -LiteralPath $LogFilePath) -and -not (Test-Path -LiteralPath $UninsExePath)) {
            Start-Sleep -Milliseconds 300
            return 0
        }
        Start-Sleep -Milliseconds 200
    }
    return 1
}

$Results = [System.Collections.Generic.List[string]]::new()

try {
    # 1. Seed v2 Roaming config with auto_start=false + legacy HKCU Run entries + running external portable DirectTrans_v2.0.19.exe
    $RoamingCfgDir = Join-Path $RoamingAppData "DirectTrans"
    New-Item -ItemType Directory -Path $RoamingCfgDir -Force | Out-Null
    $RoamingCfgPath = Join-Path $RoamingCfgDir "config.json"
    $RoamingJson = '{"translation_provider":"groq","auto_start":false,"api_keys":{"groq":"dpapi:deadbeef"},"hotkeys":[]}'
    [System.IO.File]::WriteAllText($RoamingCfgPath, $RoamingJson, [System.Text.UTF8Encoding]::new($false))

    $ExternalPortableDir = Join-Path $SmokeRoot "Downloads"
    New-Item -ItemType Directory -Path $ExternalPortableDir -Force | Out-Null
    $ExternalPortableExe = Join-Path $ExternalPortableDir "DirectTrans_v2.0.19.exe"
    Copy-Item -LiteralPath (Join-Path $env:SystemRoot "System32\waitfor.exe") -Destination $ExternalPortableExe -Force
    $ExternalPortableProc = Start-Process -FilePath $ExternalPortableExe -ArgumentList @("/T", "60", "DTSmokePortable") -PassThru
    Start-Sleep -Milliseconds 300
    Assert-True (-not $ExternalPortableProc.HasExited) "Fake portable DirectTrans_v2.0.19.exe failed to stay alive before install"

    New-Item -Path $RunKeyPath -Force | Out-Null
    Set-ItemProperty -LiteralPath $RunKeyPath -Name $RunValueName -Value "`"$ExternalPortableExe`" --windows-autostart"
    Set-ItemProperty -LiteralPath $RunKeyPath -Name $LegacyExtraRunName -Value "`"$SmokeRoot\Desktop\DirectTrans_v2.0.18.exe`""
    Set-ItemProperty -LiteralPath $RunKeyPath -Name $NonDirectTransRunName -Value '"C:\Windows\System32\notepad.exe"'

    # Seed legacy portable shortcuts (DirectTrans_v*.exe) and keep-shortcuts (dtlauncher.exe, notepad.exe)
    New-SmokeShortcut $SmokeOldDesktopLnk $ExternalPortableExe
    New-SmokeShortcut $SmokeKeepLauncherLnk (Join-Path $InstallDir "dtlauncher.exe")
    New-SmokeShortcut $SmokeKeepOtherLnk (Join-Path $env:SystemRoot "System32\notepad.exe")
    New-SmokeShortcut $SmokeOldProgramsLnk (Join-Path $SmokeRoot "Desktop\DirectTrans_v2.0.18.exe")
    New-SmokeShortcut $SmokeOldSubLnk $ExternalPortableExe
    if (Test-Path -LiteralPath $TaskbarPinnedDir) {
        $SmokeOldTaskbarLnk = Join-Path $TaskbarPinnedDir "DirectTrans_SmokeOld_Taskbar_v2.0.19.lnk"
        New-SmokeShortcut $SmokeOldTaskbarLnk $ExternalPortableExe
    }

    # Install #1 (clean per-user install)
    $Log1 = Join-Path $SmokeRoot "install1.log"
    $rc1 = Invoke-InnoWait $SetupExe @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
        "/DIR=$InstallDir", "/LOGFILE=$Log1"
    )
    Assert-True ($rc1 -eq 0) "Install #1 exited with $rc1"
    $ExternalPortableProc.Refresh()
    Assert-True $ExternalPortableProc.HasExited "Installer did not terminate running external DirectTrans_v2.0.19.exe"

    $RootLauncher = Join-Path $InstallDir "dtlauncher.exe"
    $CurrentPath = Join-Path $InstallDir "current.json"
    $UninsExe = Join-Path $InstallDir "unins000.exe"
    Assert-True (Test-Path -LiteralPath $RootLauncher) "Missing root dtlauncher.exe"
    Assert-True (Test-Path -LiteralPath $CurrentPath) "Missing current.json"
    Assert-True (Test-Path -LiteralPath $UninsExe) "Missing unins000.exe"

    $Gens1 = @(Get-ChildItem -LiteralPath (Join-Path $InstallDir "generations") -Directory)
    Assert-True ($Gens1.Count -eq 1) "Expected 1 generation after clean install, got $($Gens1.Count)"
    $Gen1Name = $Gens1[0].Name
    $Gen1Dir = $Gens1[0].FullName
    Assert-True ($Gen1Name.StartsWith("$Version-")) "Generation name $Gen1Name should start with $Version-"
    Assert-True (Test-Path -LiteralPath (Join-Path $Gen1Dir "DirectTrans.exe")) "Missing gen1 DirectTrans.exe"
    Assert-True (Test-Path -LiteralPath (Join-Path $Gen1Dir "dtlauncher.exe")) "Missing gen1 dtlauncher.exe"
    Assert-True (Test-Path -LiteralPath (Join-Path $Gen1Dir "manifest.json")) "Missing gen1 manifest.json"

    $Cur1 = Get-Content -LiteralPath $CurrentPath -Raw | ConvertFrom-Json
    Assert-True ($Cur1.generation -eq $Gen1Name) "current.json generation mismatch"
    Assert-True ($Cur1.app_sha256 -eq $Manifest.files.app.sha256) "current.json app_sha256 mismatch"
    Assert-True ($Cur1.launcher_sha256 -eq $Manifest.files.launcher.sha256) "current.json launcher_sha256 mismatch"

    # Verify config migration hook ran during install and preserved Roaming source + DPAPI key
    $LocalCfgPath = Join-Path $LocalAppData "DirectTrans\config.json"
    Assert-True (Test-Path -LiteralPath $LocalCfgPath) "Local config.json not migrated during install"
    $LocalCfg = Get-Content -LiteralPath $LocalCfgPath -Raw | ConvertFrom-Json
    Assert-True ($LocalCfg.config_version -eq 1) "config_version should be 1"
    Assert-True ($LocalCfg.translation_provider -eq "groq") "Migrated provider mismatch"
    Assert-True ($LocalCfg.api_keys.groq -eq "dpapi:deadbeef") "DPAPI blob not preserved"
    $MigPath = Join-Path $LocalAppData "DirectTrans\migration.json"
    Assert-True (Test-Path -LiteralPath $MigPath) "migration.json missing"
    $MigObj = Get-Content -LiteralPath $MigPath -Raw | ConvertFrom-Json
    Assert-True ($MigObj.from_schema -eq 0) "migration.json from_schema should be 0"
    Assert-True ($MigObj.to_schema -eq 1) "migration.json to_schema should be 1"
    Assert-True (-not [string]::IsNullOrWhiteSpace($MigObj.backup_path) -and (Test-Path -LiteralPath $MigObj.backup_path)) "migration.json backup_path missing on disk"
    Assert-True (Test-Path -LiteralPath $RoamingCfgPath) "Roaming source was not preserved"

    # Verify legacy portable HKCU Run entries removed when auto_start=false, while unrelated Run entry kept
    $RunAfter1 = Get-ItemProperty -LiteralPath $RunKeyPath -Name $RunValueName -ErrorAction SilentlyContinue
    Assert-True ($null -eq $RunAfter1) "HKCU Run DirectTrans pointing to DirectTrans_v2.0.19.exe must be deleted when auto_start=false"
    $ExtraRunAfter1 = Get-ItemProperty -LiteralPath $RunKeyPath -Name $LegacyExtraRunName -ErrorAction SilentlyContinue
    Assert-True ($null -eq $ExtraRunAfter1) "Legacy HKCU Run $LegacyExtraRunName must be deleted when auto_start=false"
    $OtherRunAfter1 = Get-ItemProperty -LiteralPath $RunKeyPath -Name $NonDirectTransRunName -ErrorAction SilentlyContinue
    Assert-True ($null -ne $OtherRunAfter1 -and $OtherRunAfter1.$NonDirectTransRunName -eq '"C:\Windows\System32\notepad.exe"') "Non-DirectTrans HKCU Run entry must NOT be deleted"
    Assert-True (Test-Path -LiteralPath (Join-Path $StartMenuDir "DirectTrans.lnk")) "Start Menu shortcut missing"
    Assert-True (Test-Path -LiteralPath $DesktopDirectTransLnk) "Desktop shortcut DirectTrans.lnk missing on default install"
    $wsShell = New-Object -ComObject WScript.Shell
    $desktopTarget = $wsShell.CreateShortcut($DesktopDirectTransLnk).TargetPath
    Assert-True ($desktopTarget.Equals($RootLauncher, [System.StringComparison]::OrdinalIgnoreCase)) "Desktop shortcut target expected '$RootLauncher', got '$desktopTarget'"
    $Results.Add("[PASS] Install #1 + desktopicon default ON ($desktopTarget) + killed external DirectTrans_v2.0.19.exe + cleaned legacy HKCU Run (auto_start=false) + immutable gen1=$Gen1Name")

    # Verify legacy portable shortcuts (DirectTrans_v*.exe) were cleaned while dtlauncher.exe / unrelated shortcuts and target exe remain
    Assert-True (-not (Test-Path -LiteralPath $SmokeOldDesktopLnk)) "Desktop legacy shortcut $SmokeOldDesktopLnk must be deleted"
    Assert-True (Test-Path -LiteralPath $SmokeKeepLauncherLnk) "Desktop dtlauncher.exe shortcut $SmokeKeepLauncherLnk must NOT be deleted"
    Assert-True (Test-Path -LiteralPath $SmokeKeepOtherLnk) "Desktop unrelated shortcut $SmokeKeepOtherLnk must NOT be deleted"
    Assert-True (-not (Test-Path -LiteralPath $SmokeOldProgramsLnk)) "Start Menu Programs legacy shortcut $SmokeOldProgramsLnk must be deleted"
    Assert-True (-not (Test-Path -LiteralPath $SmokeOldSubLnk)) "Start Menu DirectTrans legacy shortcut $SmokeOldSubLnk must be deleted"
    if ($null -ne $SmokeOldTaskbarLnk) {
        Assert-True (-not (Test-Path -LiteralPath $SmokeOldTaskbarLnk)) "Taskbar pinned legacy shortcut $SmokeOldTaskbarLnk must be deleted"
    }
    Assert-True (Test-Path -LiteralPath $ExternalPortableExe) "Portable target exe $ExternalPortableExe must NOT be deleted"
    $Results.Add("[PASS] Shortcut cleanup: removed DirectTrans_v*.exe .lnk (Desktop/StartMenu/Taskbar), kept dtlauncher.exe + unrelated .lnk + target exe")

    # 2. Launcher smoke: gate pass + spawn child + exit-after-spawn + mutexes free + gate blocks
    # Use a safe standalone Windows binary (timeout/waitfor) as generation DirectTrans.exe in a parallel smoke root
    # so we test the real dtlauncher.exe CreateProcessW + SHA256 + containment without colliding with user's live DirectTrans PID.
    $SpawnTestDir = Join-Path $SmokeRoot "spawn_test"
    $SpawnGen = "$Version-spawn01"
    $SpawnGenDir = Join-Path $SpawnTestDir "generations\$SpawnGen"
    New-Item -ItemType Directory -Path $SpawnGenDir -Force | Out-Null
    Copy-Item -LiteralPath $RootLauncher -Destination (Join-Path $SpawnTestDir "dtlauncher.exe") -Force
    Copy-Item -LiteralPath $RootLauncher -Destination (Join-Path $SpawnGenDir "dtlauncher.exe") -Force
    $WaitforSrc = Join-Path $env:SystemRoot "System32\waitfor.exe"
    $SpawnFakeApp = Join-Path $SpawnGenDir "DirectTrans.exe"
    Copy-Item -LiteralPath $WaitforSrc -Destination $SpawnFakeApp -Force
    $FakeAppSha = (Get-FileHash -LiteralPath $SpawnFakeApp -Algorithm SHA256).Hash.ToLowerInvariant()
    $FakeLauncherSha = $Manifest.files.launcher.sha256
    $SpawnManifest = (@{
        schema = 1; generation = $SpawnGen; version = $Version;
        app_protocol = 1; launcher_protocol = 1; config_schema = 1;
        app_sha256 = $FakeAppSha; launcher_sha256 = $FakeLauncherSha
    } | ConvertTo-Json -Compress)
    [System.IO.File]::WriteAllText((Join-Path $SpawnGenDir "manifest.json"), $SpawnManifest, [System.Text.UTF8Encoding]::new($false))
    $SpawnCurrent = (@{
        schema = 1; generation = $SpawnGen; previous_generation = ""; version = $Version; nonce = "smoke";
        app_sha256 = $FakeAppSha; launcher_sha256 = $FakeLauncherSha;
        app_protocol = 1; launcher_protocol = 1; config_schema = 1
    } | ConvertTo-Json -Compress)
    [System.IO.File]::WriteAllText((Join-Path $SpawnTestDir "current.json"), $SpawnCurrent, [System.Text.UTF8Encoding]::new($false))

    # 2a: Gate blocks when MutationMutex (M) is held
    $holdM = [System.Threading.Mutex]::new($true, "Local\DirectTransMutationMutex")
    try {
        # Note: Mutex ownership is per-thread, so another process (dtlauncher.exe) must contend and fail
        $lpBusy = Start-Process -FilePath (Join-Path $SpawnTestDir "dtlauncher.exe") -ArgumentList @("--install-root", $SpawnTestDir, "--no-ui") -PassThru
        $null = $lpBusy.WaitForExit(15000)
        Assert-True ($lpBusy.ExitCode -eq 10) "Expected exit 10 when M busy, got $($lpBusy.ExitCode)"
    } finally {
        $holdM.ReleaseMutex()
        $holdM.Dispose()
    }

    # 2b: Gate pass + non-blocking spawn + exit-after-spawn (<5s) + child alive + A/M free
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $lp = Start-Process -FilePath (Join-Path $SpawnTestDir "dtlauncher.exe") -ArgumentList @("--install-root", $SpawnTestDir, "--no-ui", "/T", "5", "DTSmokeSignal") -PassThru
    $lexited = $lp.WaitForExit(15000)
    $sw.Stop()
    Assert-True $lexited "dtlauncher.exe did not exit promptly"
    Assert-True ($lp.ExitCode -eq 0) "dtlauncher.exe exited with $($lp.ExitCode)"
    Assert-True ($sw.ElapsedMilliseconds -lt 5000) "dtlauncher.exe took $($sw.ElapsedMilliseconds)ms (>5000ms)"

    # Verify child process is alive after dtlauncher.exe exited
    $spawnPrefix = ($SpawnTestDir.TrimEnd("\") + "\").ToLowerInvariant()
    $childProcs = @(Get-CimInstance Win32_Process -Filter "Name = 'DirectTrans.exe'" -ErrorAction SilentlyContinue | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.ToLowerInvariant().StartsWith($spawnPrefix)
    })
    Assert-True ($childProcs.Count -ge 1) "Spawned child DirectTrans.exe was not alive after dtlauncher.exe exited"
    foreach ($cp in $childProcs) { Stop-Process -Id $cp.ProcessId -Force -ErrorAction SilentlyContinue }

    # Verify mutexes A & M are free immediately after dtlauncher.exe exits
    $mA = [System.Threading.Mutex]::new($false, "Local\DirectTransApplyMutex")
    $gotA = $mA.WaitOne(100)
    if ($gotA) { $mA.ReleaseMutex() }
    $mA.Dispose()
    Assert-True $gotA "ApplyMutex still held after launcher exit"

    $mM = [System.Threading.Mutex]::new($false, "Local\DirectTransMutationMutex")
    $gotM = $mM.WaitOne(100)
    if ($gotM) { $mM.ReleaseMutex() }
    $mM.Dispose()
    Assert-True $gotM "MutationMutex still held after launcher exit"

    $LaunchesDir = Join-Path $LocalAppData "DirectTrans\updates\launches"
    $LaunchFiles = @(Get-ChildItem -LiteralPath $LaunchesDir -Filter "launch.json" -Recurse)
    Assert-True ($LaunchFiles.Count -ge 1) "launch.json was not written"
    $LaunchObj = Get-Content -LiteralPath $LaunchFiles[0].FullName -Raw | ConvertFrom-Json
    Assert-True ($LaunchObj.generation -eq $SpawnGen) "launch.json generation mismatch"
    $Results.Add("[PASS] dtlauncher.exe gate (busy M blocked + verified allow) + exit-after-spawn ($($sw.ElapsedMilliseconds)ms) + child alive + A/M free")

    # 3. Real health recording (via dtlauncher -> DirectTrans.exe when host app is not holding single-instance mutex,
    #    or via launch_health module if host DirectTrans is live) + reinstall with auto_start=true -> immutable gen2, previous_generation=gen1
    $HostAppLive = $false
    try {
        $tmpAppM = [System.Threading.Mutex]::OpenExisting("DirectTrans_SingleInstance_Mutex")
        $tmpAppM.Dispose()
        $HostAppLive = $true
    } catch { }

    if (-not $HostAppLive) {
        $origHealthyDelay = $env:DT_HEALTHY_DELAY_MS
        $env:DT_HEALTHY_DELAY_MS = "1000"
        try {
            $lpReal = Start-Process -FilePath $RootLauncher -ArgumentList @("--install-root", $InstallDir, "--no-ui") -PassThru
            $null = $lpReal.WaitForExit(15000)
            Assert-True ($lpReal.ExitCode -eq 0) "Real dtlauncher exited with $($lpReal.ExitCode)"

            $deadline = (Get-Date).AddSeconds(15)
            $foundHealthy = $false
            while ((Get-Date) -lt $deadline) {
                $hFiles = @(Get-ChildItem -LiteralPath $LaunchesDir -Filter "healthy.json" -Recurse -ErrorAction SilentlyContinue)
                foreach ($hf in $hFiles) {
                    $hObj = Get-Content -LiteralPath $hf.FullName -Raw | ConvertFrom-Json
                    if ($hObj.generation -eq $Gen1Name -and $hObj.app_sha256 -eq $Manifest.files.app.sha256) {
                        $foundHealthy = $true
                        break
                    }
                }
                if ($foundHealthy) { break }
                Start-Sleep -Milliseconds 250
            }
            Assert-True $foundHealthy "Real DirectTrans.exe did not record healthy.json for $Gen1Name"
        } finally {
            $env:DT_HEALTHY_DELAY_MS = $origHealthyDelay
            Stop-SmokeDirectTrans $InstallDir
        }
    } else {
        $SrcDir = Join-Path $RepoRoot "src"
        $pyCmd = "import sys; sys.path.insert(0, sys.argv[1]); from launch_health import record_launch_identity, record_launch_healthy, resolve_data_dir; d = resolve_data_dir(); n = 'smoke-gen1-' + sys.argv[2][:8]; record_launch_identity(d, n, generation=sys.argv[2], version=sys.argv[3], app_sha256=sys.argv[4]); record_launch_healthy(d, n, generation=sys.argv[2], version=sys.argv[3], app_sha256=sys.argv[4], uptime_s=10.5)"
        & python -c $pyCmd $SrcDir $Gen1Name $Version $Manifest.files.app.sha256
        Assert-True ($LASTEXITCODE -eq 0) "Real launch_health recorder failed ($LASTEXITCODE)"
    }

    $LocalCfg.auto_start = $true
    [System.IO.File]::WriteAllText($LocalCfgPath, ($LocalCfg | ConvertTo-Json -Depth 5), [System.Text.UTF8Encoding]::new($false))

    # Re-seed legacy portable Run entries to verify auto_start=true replaces DirectTrans and cleans DirectTrans_v2.0.18
    Set-ItemProperty -LiteralPath $RunKeyPath -Name $RunValueName -Value "`"$ExternalPortableExe`" --windows-autostart"
    Set-ItemProperty -LiteralPath $RunKeyPath -Name $LegacyExtraRunName -Value "`"$SmokeRoot\Desktop\DirectTrans_v2.0.18.exe`""

    $Log2 = Join-Path $SmokeRoot "install2.log"
    $rc2 = Invoke-InnoWait $SetupExe @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
        "/DIR=$InstallDir", "/LOGFILE=$Log2"
    )
    Assert-True ($rc2 -eq 0) "Install #2 exited with $rc2"

    $Gens2 = @(Get-ChildItem -LiteralPath (Join-Path $InstallDir "generations") -Directory)
    Assert-True ($Gens2.Count -eq 2) "Expected 2 immutable generations after reinstall, got $($Gens2.Count)"
    $Cur2 = Get-Content -LiteralPath $CurrentPath -Raw | ConvertFrom-Json
    $Gen2Name = $Cur2.generation
    Assert-True ($Gen2Name -ne $Gen1Name) "Reinstall must create a new generation"
    Assert-True ($Cur2.previous_generation -eq $Gen1Name) "previous_generation should be promoted to $Gen1Name (got $($Cur2.previous_generation))"
    Assert-True (Test-Path -LiteralPath (Join-Path $Gen1Dir "DirectTrans.exe")) "Gen1 must remain intact"

    $RunAfter2 = (Get-ItemProperty -LiteralPath $RunKeyPath -Name $RunValueName).$RunValueName
    $ExpectedRun = "`"$RootLauncher`" --windows-autostart"
    Assert-True ($RunAfter2 -eq $ExpectedRun) "HKCU Run expected '$ExpectedRun', got '$RunAfter2'"
    $ExtraRunAfter2 = Get-ItemProperty -LiteralPath $RunKeyPath -Name $LegacyExtraRunName -ErrorAction SilentlyContinue
    Assert-True ($null -eq $ExtraRunAfter2) "Legacy HKCU Run $LegacyExtraRunName must be deleted when auto_start=true"
    $OtherRunAfter2 = Get-ItemProperty -LiteralPath $RunKeyPath -Name $NonDirectTransRunName -ErrorAction SilentlyContinue
    Assert-True ($null -ne $OtherRunAfter2) "Non-DirectTrans HKCU Run entry must NOT be deleted when auto_start=true"
    $Results.Add("[PASS] Reinstall immutable gen2=$Gen2Name (prev=$Gen1Name) + replaced legacy HKCU Run ($ExpectedRun)")

    # 4. /SILENTUPDATE=1 epoch fence (superseded) & launcher_locked & valid commit
    $UpdatesDir = Join-Path $LocalAppData "DirectTrans\updates"
    $CoordFt = [uint64][long](Get-Process -Id $PID).StartTime.ToFileTimeUtc()
    $CoordHi = [uint32]([Math]::Floor($CoordFt / [uint64]4294967296))
    $CoordLo = [uint32]($CoordFt % [uint64]4294967296)
    $CoordStart = "${CoordHi}:${CoordLo}"

    # 4a: superseded attempt (epoch 9 vs active 10)
    $ActivePath = Join-Path $UpdatesDir "active.json"
    [System.IO.File]::WriteAllText($ActivePath, "{`"schema`":1,`"epoch`":10,`"nonce`":`"n-new`",`"target_version`":`"$Version`",`"status`":`"active`"}", [System.Text.UTF8Encoding]::new($false))
    $AttemptOld = Join-Path $UpdatesDir "attempts\n-old"
    New-Item -ItemType Directory -Path $AttemptOld -Force | Out-Null
    $IntentOld = Join-Path $AttemptOld "intent.json"
    $ResultOld = Join-Path $AttemptOld "result.json"
    $ExpectedJson = "{`"app`":`"$($Manifest.files.app.sha256)`",`"launcher`":`"$($Manifest.files.launcher.sha256)`"}"
    [System.IO.File]::WriteAllText($IntentOld, "{`"schema`":1,`"nonce`":`"n-old`",`"epoch`":9,`"expected`":$ExpectedJson,`"protocols`":{`"app`":1,`"launcher`":1,`"config_schema`":1}}", [System.Text.UTF8Encoding]::new($false))

    $rcSup = Invoke-InnoWait $SetupExe @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=$InstallDir",
        "/SILENTUPDATE=1", "/ATTEMPTNONCE=n-old", "/ATTEMPTEPOCH=9",
        "/INTENTPATH=$IntentOld", "/RESULTPATH=$ResultOld", "/RESULTSCHEMA=1",
        "/EXPECTEDEXESHA256=$($Manifest.files.app.sha256)",
        "/EXPECTEDLAUNCHERSHA256=$($Manifest.files.launcher.sha256)",
        "/EXPECTEDAPPPROTOCOL=1", "/EXPECTEDLAUNCHERPROTOCOL=1", "/EXPECTEDCONFIGSCHEMA=1",
        "/COORDINATORPID=$PID", "/COORDINATORSTART=$CoordStart"
    )
    Assert-True ($rcSup -ne 0) "Superseded /SILENTUPDATE=1 must abort non-zero"
    $ResOldObj = Get-Content -LiteralPath $ResultOld -Raw | ConvertFrom-Json
    Assert-True ($ResOldObj.phase -eq "aborted" -and $ResOldObj.error -eq "superseded") "Expected aborted/superseded, got $($ResOldObj.phase)/$($ResOldObj.error)"
    $CurAfterSup = Get-Content -LiteralPath $CurrentPath -Raw | ConvertFrom-Json
    Assert-True ($CurAfterSup.generation -eq $Gen2Name) "current.json changed during superseded abort"

    # HostAppLive already checked before step 3

    if ($HostAppLive) {
        # 4b (host live): verifies app_still_running gate leaves current.json untouched
        [System.IO.File]::WriteAllText($ActivePath, "{`"schema`":1,`"epoch`":11,`"nonce`":`"n-run`",`"target_version`":`"$Version`",`"status`":`"active`"}", [System.Text.UTF8Encoding]::new($false))
        $AttemptRun = Join-Path $UpdatesDir "attempts\n-run"
        New-Item -ItemType Directory -Path $AttemptRun -Force | Out-Null
        $IntentRun = Join-Path $AttemptRun "intent.json"
        $ResultRun = Join-Path $AttemptRun "result.json"
        [System.IO.File]::WriteAllText($IntentRun, "{`"schema`":1,`"nonce`":`"n-run`",`"epoch`":11,`"expected`":$ExpectedJson,`"protocols`":{`"app`":1,`"launcher`":1,`"config_schema`":1}}", [System.Text.UTF8Encoding]::new($false))
        $rcRun = Invoke-InnoWait $SetupExe @(
            "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=$InstallDir",
            "/SILENTUPDATE=1", "/ATTEMPTNONCE=n-run", "/ATTEMPTEPOCH=11",
            "/INTENTPATH=$IntentRun", "/RESULTPATH=$ResultRun", "/RESULTSCHEMA=1",
            "/EXPECTEDEXESHA256=$($Manifest.files.app.sha256)",
            "/EXPECTEDLAUNCHERSHA256=$($Manifest.files.launcher.sha256)",
            "/EXPECTEDAPPPROTOCOL=1", "/EXPECTEDLAUNCHERPROTOCOL=1", "/EXPECTEDCONFIGSCHEMA=1",
            "/COORDINATORPID=$PID", "/COORDINATORSTART=$CoordStart"
        )
        Assert-True ($rcRun -ne 0) "Expected app_still_running abort while host DirectTrans is running"
        $ResRunObj = Get-Content -LiteralPath $ResultRun -Raw | ConvertFrom-Json
        Assert-True ($ResRunObj.phase -eq "failed" -and $ResRunObj.error -eq "app_still_running") "Expected failed/app_still_running, got $($ResRunObj.phase)/$($ResRunObj.error)"
        $CurAfterRun = Get-Content -LiteralPath $CurrentPath -Raw | ConvertFrom-Json
        Assert-True ($CurAfterRun.generation -eq $Gen2Name) "current.json changed on app_still_running"
        $Results.Add("[PASS] /SILENTUPDATE=1 epoch fence (superseded) + app_still_running (host DirectTrans_SingleInstance_Mutex active)")
    } else {
        # 4b: launcher_locked
        [System.IO.File]::WriteAllText($ActivePath, "{`"schema`":1,`"epoch`":11,`"nonce`":`"n-lock`",`"target_version`":`"$Version`",`"status`":`"active`"}", [System.Text.UTF8Encoding]::new($false))
        $AttemptLock = Join-Path $UpdatesDir "attempts\n-lock"
        New-Item -ItemType Directory -Path $AttemptLock -Force | Out-Null
        $IntentLock = Join-Path $AttemptLock "intent.json"
        $ResultLock = Join-Path $AttemptLock "result.json"
        [System.IO.File]::WriteAllText($IntentLock, "{`"schema`":1,`"nonce`":`"n-lock`",`"epoch`":11,`"expected`":$ExpectedJson,`"protocols`":{`"app`":1,`"launcher`":1,`"config_schema`":1}}", [System.Text.UTF8Encoding]::new($false))

        $fs = [System.IO.File]::Open($RootLauncher, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
        try {
            $rcLock = Invoke-InnoWait $SetupExe @(
                "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=$InstallDir",
                "/SILENTUPDATE=1", "/ATTEMPTNONCE=n-lock", "/ATTEMPTEPOCH=11",
                "/INTENTPATH=$IntentLock", "/RESULTPATH=$ResultLock", "/RESULTSCHEMA=1",
                "/EXPECTEDEXESHA256=$($Manifest.files.app.sha256)",
                "/EXPECTEDLAUNCHERSHA256=$($Manifest.files.launcher.sha256)",
                "/EXPECTEDAPPPROTOCOL=1", "/EXPECTEDLAUNCHERPROTOCOL=1", "/EXPECTEDCONFIGSCHEMA=1",
                "/COORDINATORPID=$PID", "/COORDINATORSTART=$CoordStart"
            )
        } finally {
            $fs.Dispose()
        }
        Assert-True ($rcLock -ne 0) "Locked launcher /SILENTUPDATE=1 must abort non-zero"
        $ResLockObj = Get-Content -LiteralPath $ResultLock -Raw | ConvertFrom-Json
        Assert-True ($ResLockObj.phase -eq "failed" -and $ResLockObj.error -eq "launcher_locked") "Expected failed/launcher_locked, got $($ResLockObj.phase)/$($ResLockObj.error)"
        $CurAfterLock = Get-Content -LiteralPath $CurrentPath -Raw | ConvertFrom-Json
        Assert-True ($CurAfterLock.generation -eq $Gen2Name) "current.json changed on launcher_locked"

        # 4c: valid /SILENTUPDATE=1 commit
        [System.IO.File]::WriteAllText($ActivePath, "{`"schema`":1,`"epoch`":12,`"nonce`":`"n-ok`",`"target_version`":`"$Version`",`"status`":`"active`"}", [System.Text.UTF8Encoding]::new($false))
        $AttemptOk = Join-Path $UpdatesDir "attempts\n-ok"
        New-Item -ItemType Directory -Path $AttemptOk -Force | Out-Null
        $IntentOk = Join-Path $AttemptOk "intent.json"
        $ResultOk = Join-Path $AttemptOk "result.json"
        [System.IO.File]::WriteAllText($IntentOk, "{`"schema`":1,`"nonce`":`"n-ok`",`"epoch`":12,`"expected`":$ExpectedJson,`"protocols`":{`"app`":1,`"launcher`":1,`"config_schema`":1}}", [System.Text.UTF8Encoding]::new($false))
        $rcOk = Invoke-InnoWait $SetupExe @(
            "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=$InstallDir",
            "/SILENTUPDATE=1", "/ATTEMPTNONCE=n-ok", "/ATTEMPTEPOCH=12",
            "/INTENTPATH=$IntentOk", "/RESULTPATH=$ResultOk", "/RESULTSCHEMA=1",
            "/EXPECTEDEXESHA256=$($Manifest.files.app.sha256)",
            "/EXPECTEDLAUNCHERSHA256=$($Manifest.files.launcher.sha256)",
            "/EXPECTEDAPPPROTOCOL=1", "/EXPECTEDLAUNCHERPROTOCOL=1", "/EXPECTEDCONFIGSCHEMA=1",
            "/COORDINATORPID=$PID", "/COORDINATORSTART=$CoordStart"
        )
        Assert-True ($rcOk -eq 0) "Valid /SILENTUPDATE=1 exited with $rcOk"
        $ResOkObj = Get-Content -LiteralPath $ResultOk -Raw | ConvertFrom-Json
        Assert-True ($ResOkObj.phase -eq "done" -and $ResOkObj.current_json_written -eq $true) "Expected phase=done, got $($ResOkObj.phase)"
        $Cur3 = Get-Content -LiteralPath $CurrentPath -Raw | ConvertFrom-Json
        Assert-True ($Cur3.generation -eq $ResOkObj.generation) "current.json did not switch to $($ResOkObj.generation)"
        $Results.Add("[PASS] /SILENTUPDATE=1 epoch fence (superseded) + launcher_locked + valid commit ($($Cur3.generation))")
    }

    # 4d: /ROLLBACK=1 manual rollback restores previous_generation (gen1)
    $rcRb = Invoke-InnoWait $SetupExe @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=$InstallDir", "/ROLLBACK=1")
    Assert-True ($rcRb -eq 0) "Manual /ROLLBACK=1 exited with $rcRb"
    $CurAfterRb = Get-Content -LiteralPath $CurrentPath -Raw | ConvertFrom-Json
    Assert-True ($CurAfterRb.generation -eq $Gen1Name) "Rollback expected $Gen1Name, got $($CurAfterRb.generation)"
    $Results.Add("[PASS] /ROLLBACK=1 restored current.json to previous_generation=$Gen1Name")

    # 5. Uninstall default: keeps LocalAppData, deletes generations/current/dtlauncher + matching HKCU Run
    $LogUn1 = Join-Path $SmokeRoot "uninst1.log"
    $rcUn1 = Invoke-UninstallWait $UninsExe @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOGFILE=$LogUn1") $LogUn1
    Assert-True ($rcUn1 -eq 0) "Uninstall #1 exited with $rcUn1"
    Assert-True (-not (Test-Path -LiteralPath $RootLauncher)) "dtlauncher.exe not deleted on uninstall"
    Assert-True (-not (Test-Path -LiteralPath $CurrentPath)) "current.json not deleted on uninstall"
    Assert-True (-not (Test-Path -LiteralPath (Join-Path $InstallDir "generations"))) "generations not deleted on uninstall"
    Assert-True (-not (Test-Path -LiteralPath $DesktopDirectTransLnk)) "Desktop shortcut DirectTrans.lnk not deleted on uninstall"
    $RunAfterUn1 = Get-ItemProperty -LiteralPath $RunKeyPath -Name $RunValueName -ErrorAction SilentlyContinue
    Assert-True ($null -eq $RunAfterUn1) "Matching HKCU Run entry was not removed on uninstall (got '$($RunAfterUn1.$RunValueName)')"
    Assert-True (Test-Path -LiteralPath $LocalCfgPath) "Default uninstall must preserve LocalAppData config.json"
    $Results.Add("[PASS] Uninstall default: removed install files + matching HKCU Run, preserved %LOCALAPPDATA%\DirectTrans")

    # 6. Reinstall -> set foreign HKCU Run -> Uninstall with /DELETEUSERDATA=1 keeps foreign Run & deletes data dir
    $rc3 = Invoke-InnoWait $SetupExe @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=$InstallDir")
    Assert-True ($rc3 -eq 0) "Install #3 exited with $rc3"
    $ForeignRun = '"C:\OtherInstall\dtlauncher.exe" --windows-autostart'
    Set-ItemProperty -LiteralPath $RunKeyPath -Name $RunValueName -Value $ForeignRun
    $LogUn2 = Join-Path $SmokeRoot "uninst2.log"
    $rcUn2 = Invoke-UninstallWait $UninsExe @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DELETEUSERDATA=1", "/LOGFILE=$LogUn2") $LogUn2
    Assert-True ($rcUn2 -eq 0) "Uninstall #2 exited with $rcUn2"
    $RunAfterUn2 = (Get-ItemProperty -LiteralPath $RunKeyPath -Name $RunValueName).$RunValueName
    Assert-True ($RunAfterUn2 -eq $ForeignRun) "Uninstall deleted foreign HKCU Run entry!"
    Assert-True (-not (Test-Path -LiteralPath (Join-Path $LocalAppData "DirectTrans"))) "/DELETEUSERDATA=1 did not delete %LOCALAPPDATA%\DirectTrans"
    $Results.Add("[PASS] Uninstall /DELETEUSERDATA=1: kept foreign HKCU Run, deleted %LOCALAPPDATA%\DirectTrans")

    # 7. Verify desktopicon task on fresh + upgrade installs:
    #    - Fresh install with /MERGETASKS="!desktopicon" -> OFF (seeds PreviousData without desktopicon)
    #    - Upgrade default (no /TASKS or /MERGETASKS) over PreviousData -> ON (DirectTrans.lnk -> dtlauncher.exe)
    #    - Upgrade with /MERGETASKS="!desktopicon" -> OFF (respects explicit opt-out)
    #    - Upgrade with /TASKS="desktopicon" -> ON + uninstall cleanup
    Assert-True (-not (Test-Path -LiteralPath $DesktopDirectTransLnk)) "Desktop shortcut still exists before !desktopicon test"
    $LogNoDesk = Join-Path $SmokeRoot "install_nodesk.log"
    $rcNoDesk = Invoke-InnoWait $SetupExe @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
        "/DIR=$InstallDir", "/LOGFILE=$LogNoDesk",
        '/MERGETASKS="!desktopicon"'
    )
    Assert-True ($rcNoDesk -eq 0) "Install with /MERGETASKS=`"!desktopicon`" exited with $rcNoDesk"
    Assert-True (-not (Test-Path -LiteralPath $DesktopDirectTransLnk)) "Desktop shortcut must NOT be created when /MERGETASKS=`"!desktopicon`" is passed"

    $LogUpgradeDefaultDesk = Join-Path $SmokeRoot "install_upgrade_default_desk.log"
    $rcUpgradeDefaultDesk = Invoke-InnoWait $SetupExe @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
        "/DIR=$InstallDir", "/LOGFILE=$LogUpgradeDefaultDesk"
    )
    Assert-True ($rcUpgradeDefaultDesk -eq 0) "Upgrade default install exited with $rcUpgradeDefaultDesk"
    Assert-True (Test-Path -LiteralPath $DesktopDirectTransLnk) "Desktop shortcut must be created by default when upgrading over PreviousData"
    $wsShellUpgrade = New-Object -ComObject WScript.Shell
    $deskTargetUpgrade = $wsShellUpgrade.CreateShortcut($DesktopDirectTransLnk).TargetPath
    Assert-True ($deskTargetUpgrade.Equals($RootLauncher, [System.StringComparison]::OrdinalIgnoreCase)) "Upgrade desktop shortcut target expected '$RootLauncher', got '$deskTargetUpgrade'"

    Remove-Item -LiteralPath $DesktopDirectTransLnk -Force
    $LogUpgradeNoDesk = Join-Path $SmokeRoot "install_upgrade_nodesk.log"
    $rcUpgradeNoDesk = Invoke-InnoWait $SetupExe @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
        "/DIR=$InstallDir", "/LOGFILE=$LogUpgradeNoDesk",
        '/MERGETASKS="!desktopicon"'
    )
    Assert-True ($rcUpgradeNoDesk -eq 0) "Upgrade with /MERGETASKS=`"!desktopicon`" exited with $rcUpgradeNoDesk"
    Assert-True (-not (Test-Path -LiteralPath $DesktopDirectTransLnk)) "Desktop shortcut must NOT be created on upgrade when /MERGETASKS=`"!desktopicon`" is passed"

    $LogDesk = Join-Path $SmokeRoot "install_desk.log"
    $rcDesk = Invoke-InnoWait $SetupExe @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
        "/DIR=$InstallDir", "/LOGFILE=$LogDesk",
        '/TASKS="desktopicon"'
    )
    Assert-True ($rcDesk -eq 0) "Install with /TASKS=`"desktopicon`" exited with $rcDesk"
    Assert-True (Test-Path -LiteralPath $DesktopDirectTransLnk) "Desktop shortcut must be created when /TASKS=`"desktopicon`" is passed"
    $wsShellDesk = New-Object -ComObject WScript.Shell
    $deskTargetExplicit = $wsShellDesk.CreateShortcut($DesktopDirectTransLnk).TargetPath
    Assert-True ($deskTargetExplicit.Equals($RootLauncher, [System.StringComparison]::OrdinalIgnoreCase)) "Explicit desktop shortcut target expected '$RootLauncher', got '$deskTargetExplicit'"

    $LogUn3 = Join-Path $SmokeRoot "uninst3.log"
    $rcUn3 = Invoke-UninstallWait $UninsExe @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOGFILE=$LogUn3") $LogUn3
    Assert-True ($rcUn3 -eq 0) "Uninstall #3 exited with $rcUn3"
    Assert-True (-not (Test-Path -LiteralPath $DesktopDirectTransLnk)) "Desktop shortcut must be removed on cleanup uninstall"
    $Results.Add('[PASS] desktopicon task: fresh=ON, upgrade-over-PreviousData default=ON (DirectTrans.lnk -> dtlauncher.exe), upgrade /MERGETASKS="!desktopicon"=OFF, /TASKS="desktopicon"=ON, cleaned on uninstall')

    foreach ($line in $Results) { Write-Host $line }
    Write-Host "SMOKE_SUITE_PASS=$($Results.Count)/$($Results.Count)"
}
finally {
    Stop-SmokeDirectTrans $SmokeRoot
    $env:LOCALAPPDATA = $OrigLocal
    $env:APPDATA = $OrigRoaming

    foreach ($lnk in @($SmokeOldDesktopLnk, $SmokeKeepLauncherLnk, $SmokeKeepOtherLnk, $SmokeOldProgramsLnk, $SmokeOldSubLnk, $SmokeOldTaskbarLnk, $DesktopDirectTransLnk)) {
        if ($lnk -and (Test-Path -LiteralPath $lnk)) {
            Remove-Item -LiteralPath $lnk -Force -ErrorAction SilentlyContinue
        }
    }
    if ($HadDesktopLnkBefore -and (Test-Path -LiteralPath $DesktopLnkBackup)) {
        Copy-Item -LiteralPath $DesktopLnkBackup -Destination $DesktopDirectTransLnk -Force -ErrorAction SilentlyContinue
    }

    Remove-ItemProperty -LiteralPath $RunKeyPath -Name $LegacyExtraRunName -ErrorAction SilentlyContinue
    Remove-ItemProperty -LiteralPath $RunKeyPath -Name $NonDirectTransRunName -ErrorAction SilentlyContinue
    if ($HadRunBefore) {
        New-Item -Path $RunKeyPath -Force | Out-Null
        Set-ItemProperty -LiteralPath $RunKeyPath -Name $RunValueName -Value $OldRunValue
    } else {
        Remove-ItemProperty -LiteralPath $RunKeyPath -Name $RunValueName -ErrorAction SilentlyContinue
    }
    if ($HadStartMenuBefore -and (Test-Path -LiteralPath $StartMenuBackup)) {
        New-Item -ItemType Directory -Path $StartMenuDir -Force | Out-Null
        Copy-Item -Path (Join-Path $StartMenuBackup "*") -Destination $StartMenuDir -Recurse -Force -ErrorAction SilentlyContinue
    } elseif (-not $HadStartMenuBefore -and (Test-Path -LiteralPath $StartMenuDir)) {
        Remove-Item -LiteralPath $StartMenuDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $UninstallRegPath) {
        Remove-Item -LiteralPath $UninstallRegPath -Force -ErrorAction SilentlyContinue
    }
    if ($HadUninstallRegBefore) {
        New-Item -Path $UninstallRegPath -Force | Out-Null
        foreach ($entry in $OldUninstallRegEntries) {
            New-ItemProperty -LiteralPath $UninstallRegPath -Name $entry.Name -Value $entry.Value -PropertyType $entry.Kind -Force | Out-Null
        }
    }
    Remove-Item -LiteralPath $SmokeRoot -Recurse -Force -ErrorAction SilentlyContinue
}
