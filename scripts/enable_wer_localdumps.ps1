param([string]$ExeName = "DirectTrans.exe", [string]$DumpFolder = "$env:LOCALAPPDATA\DirectTrans\crashes", [int]$DumpType = 2)
$k = "HKLM:\SOFTWARE\Microsoft\Windows\Windows Error Reporting\LocalDumps\$ExeName"
New-Item -Path $k -Force | Out-Null
New-Item -ItemType Directory -Force -Path $DumpFolder | Out-Null
Set-ItemProperty -Path $k -Name DumpFolder -Value $DumpFolder
Set-ItemProperty -Path $k -Name DumpType -Value $DumpType
Set-ItemProperty -Path $k -Name DumpCount -Value 10
Write-Host "WER LocalDumps: $ExeName -> $DumpFolder"