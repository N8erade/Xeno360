# Checks the logic of installers/windows.ps1 without installing anything.
# Run with: powershell -ExecutionPolicy Bypass -File tests\test_windows_installer.ps1
$ErrorActionPreference = 'Stop'
$temp = Join-Path ([IO.Path]::GetTempPath()) ("recomp-test-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $temp | Out-Null
$env:XENO360_HOME = Join-Path $temp 'data'
foreach ($name in 'LOCALAPPDATA', 'ProgramFiles', 'ProgramW6432', 'ProgramFiles(x86)', 'SystemRoot') {
    if (-not [Environment]::GetEnvironmentVariable($name)) { [Environment]::SetEnvironmentVariable($name, (Join-Path $temp $name)) }
}
. (Join-Path (Join-Path (Split-Path -Parent $PSScriptRoot) 'installers') 'windows.ps1')
$script:bad = 0
function Check([string]$Name, [bool]$Ok) {
    if ($Ok) { Write-Host "ok   $Name" } else { Write-Host "FAIL $Name" -ForegroundColor Red; $script:bad++ }
}
function Throws([scriptblock]$Do, [string]$Like) {
    try { & $Do | Out-Null } catch { return $_.Exception.Message -like $Like }
    return $false
}

# downloads
$file = Join-Path $temp 'a.bin'
Set-Content -LiteralPath $file -Value 'hello'
$hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
Assert-Download $file @{ Sha256 = $hash }
Check 'wrong checksum is refused' (Throws { Assert-Download $file @{ Sha256 = '00' } } '*checksum*')
function Get-AuthenticodeSignature { param($LiteralPath) $script:signature }
$script:signature = [pscustomobject]@{ Status = 'NotSigned'; SignerCertificate = $null }
Check 'unsigned Visual Studio is refused' (Throws { Assert-Download $file $Files.VisualStudio } '*not signed*')
$script:signature = [pscustomobject]@{ Status = 'Valid'; SignerCertificate = @{ Subject = 'CN=x, O=Microsoft Corporation Fake, C=US' } }
Check 'look-alike signer is refused' (Throws { Assert-Download $file $Files.VisualStudio } '*not signed*')
$script:signature = [pscustomobject]@{ Status = 'Valid'; SignerCertificate = @{ Subject = 'CN=Microsoft Corporation, O=Microsoft Corporation, L=Redmond, S=Washington, C=US' } }
Check 'Microsoft signature is accepted' (-not (Throws { Assert-Download $file $Files.VisualStudio } '*'))

# installer exit codes
function Start-Process { param($FilePath, $ArgumentList, [switch]$Wait, [switch]$PassThru, $Verb, $WorkingDirectory)
    $script:call = "$FilePath $ArgumentList"; $script:verb = $Verb
    [pscustomobject]@{ ExitCode = $script:exit } }
$script:exit = 0;    Check 'success' (-not (Throws { Invoke-Installer 'x' '/S' } '*'))
$script:exit = 1602; Check 'cancel is explained' (Throws { Invoke-Installer 'x' '/S' } '*cancelled*')
$script:exit = 1603; Check 'failure is reported' (Throws { Invoke-Installer 'x' '/S' } '*1603*')
$script:exit = 3010; Invoke-Installer 'x' '/S' -Admin
Check 'restart is remembered and admin is asked' ($script:RestartNeeded -and $script:verb -eq 'RunAs')
$script:RestartNeeded = $false; $script:exit = 0

# Visual Studio: new install and adding tools to an existing one
function Get-Download([string]$Name) { "C:\dl\$Name.exe" }
function Find-VisualStudio([switch]$WithCpp) { $null }
Install-VisualStudio
Check 'new Visual Studio install' ($script:call -eq 'C:\dl\VisualStudio.exe --add Microsoft.VisualStudio.Workload.NativeDesktop --includeRecommended --passive --norestart --wait')
function Find-VisualStudio([switch]$WithCpp) { 'C:\Program Files\VS\18' }
Install-VisualStudio
Check 'existing Visual Studio is modified' ($script:call -like '*setup.exe modify --installPath "C:\Program Files\VS\18" --add*' -and $script:call -notlike '*--wait*')

# whole run
$script:have = @{}
$steps = @(@{ Name = 'A'; Test = { $script:have.A }; Install = { 'noise'; $script:have.A = $true } },
           @{ Name = 'B'; Test = { $script:have.B }; Install = { throw 'broken' } },
           @{ Name = 'C'; Test = { $script:have.C }; Install = { } },
           @{ Name = 'D'; Test = { $script:have.D }; Install = { $script:have.D = $true } })
$failed = Invoke-Steps $steps
Check 'one failure does not stop the rest' (($failed -join ',') -eq 'B,C' -and $script:have.D)
$none = Invoke-Steps @($steps[0])
Check 'no failures gives an empty list' ($none.Count -eq 0)

Remove-Item -LiteralPath $temp -Recurse -Force
if ($script:bad) { exit 1 }
Write-Host 'All installer checks passed.'
