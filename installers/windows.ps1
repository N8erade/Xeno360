# Installs everything Xeno360 needs on Windows. Safe to run again: finished parts are skipped.
# Each tool comes from its publisher. Pinned files are checked by SHA-256. The Visual Studio file always
# changes, so it is checked by Microsoft's signature instead.
# -FromLauncher: started by the Setup page, in a console window. -Quiet: also started there, but the page shows the
# progress and has already asked. -Python: the Python that comes with the single-file version.
param([switch]$FromLauncher, [switch]$Quiet, [string]$Python)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$Root = Split-Path -Parent $PSScriptRoot
$DataHome = if ($env:XENO360_HOME) { $env:XENO360_HOME } else { Join-Path $env:LOCALAPPDATA 'Recomp' }
$Tools = Join-Path $DataHome 'tools'
$Downloads = Join-Path $DataHome 'downloads'
$ProgramFiles64 = if ($env:ProgramW6432) { $env:ProgramW6432 } else { $env:ProgramFiles }
$VSInstallerDir = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer'
$VenvPython = if ($Python) { $Python } else { Join-Path $Root '.venv\Scripts\python.exe' }
$MinClang = 22
$script:RestartNeeded = $false

$Files = @{
    Python = @{ Url = 'https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe'
                Sha256 = '5DA012101BA2E17113A9A1CD901E9CE1441086F2B7ECB5DE06EC94163899A190' }
    LLVM   = @{ Url = 'https://github.com/llvm/llvm-project/releases/download/llvmorg-22.1.8/LLVM-22.1.8-win64.exe'
                Sha256 = '16E5709785FEF73C854646241C4A92C5CD574318D1B33C63330DD7721903E55C' }
    CMake  = @{ Url = 'https://github.com/Kitware/CMake/releases/download/v4.3.4/cmake-4.3.4-windows-x86_64.zip'
                Sha256 = '86E5FCAFB38BDF58346A78B187C7B6B4F252AE5242CFFE24C463A92BBD2E77D1' }
    Ninja  = @{ Url = 'https://github.com/ninja-build/ninja/releases/download/v1.13.2/ninja-win.zip'
                Sha256 = '07FC8261B42B20E71D1720B39068C2E14FFCEE6396B76FB7A795FB460B78DC65' }
    VisualStudio = @{ Url = 'https://aka.ms/vs/stable/vs_community.exe'; Signer = 'Microsoft Corporation' }
}

# --- helpers -------------------------------------------------------------------------------------

function Get-ToolVersion([string]$Path) {
    if (-not $Path -or -not (Test-Path -LiteralPath $Path)) { return $null }
    try { $text = (& $Path --version 2>&1 | Out-String) } catch { return $null }
    if ($text -match '(\d+)\.(\d+)(\.(\d+))?') { return [version]("{0}.{1}" -f $Matches[1], $Matches[2]) }
    return $null
}

function Find-OnPath([string]$Name) {
    @(Get-Command $Name -CommandType Application -All -ErrorAction SilentlyContinue | ForEach-Object { $_.Source })
}

function Get-Download([string]$Name) {
    $file = $Files[$Name]
    New-Item -ItemType Directory -Force -Path $Downloads | Out-Null
    $target = Join-Path $Downloads ([IO.Path]::GetFileName(([uri]$file.Url).AbsolutePath))
    if ($file.Sha256 -and (Test-Path -LiteralPath $target) -and
        (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -eq $file.Sha256) { return $target }
    Write-Host "  Downloading from $(([uri]$file.Url).Host)"
    Save-Url $file.Url $target
    try { Assert-Download $target $file } catch { Remove-Item -LiteralPath $target -Force; throw }
    return $target
}

function Save-Url([string]$Url, [string]$Target) {
    $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
    if (Test-Path -LiteralPath $curl) {
        $style = if ($Quiet) { @('--silent', '--show-error') } else { @('--progress-bar') }
        & $curl --location --fail --retry 3 --proto '=https' --proto-redir '=https' @style --output $Target $Url | Out-Host
        if ($LASTEXITCODE) { throw "The download failed (curl code $LASTEXITCODE). Check your internet connection." }
    } else {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $Url -OutFile $Target -UseBasicParsing
    }
}

function Assert-Download([string]$Path, $File) {
    if ($File.Sha256) {
        if ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $File.Sha256) {
            throw 'The downloaded file does not match its expected checksum, so it was deleted.'
        }
        return
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    if ("$($signature.Status)" -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch "O=$([regex]::Escape($File.Signer))(,|$)") {
        throw "The downloaded file is not signed by $($File.Signer), so it was deleted."
    }
}

function Invoke-Installer([string]$Path, [string]$Arguments, [switch]$Admin) {
    $options = @{ FilePath = $Path; ArgumentList = $Arguments; Wait = $true; PassThru = $true }
    if ($Admin) { $options.Verb = 'RunAs' }
    try { $process = Start-Process @options }
    catch { throw "The installer did not start. If Windows asked for permission, choose Yes next time. ($($_.Exception.Message))" }
    $code = $process.ExitCode
    if ($code -eq 3010 -or $code -eq 1641) { $script:RestartNeeded = $true; return }
    if ($code -eq 1602 -or $code -eq 5004) { throw 'The installer was cancelled.' }
    if ($code -eq 1618 -or $code -eq 1001) { throw 'Another installer is already running. Let it finish, then run this again.' }
    if ($code -eq 5007 -or $code -eq 8010) { throw 'This PC or Windows version does not meet the installer requirements. Run Windows Update first.' }
    if ($code) { throw "The installer reported error $code." }
}

# --- what is already here --------------------------------------------------------------------------

function Find-VisualStudio([switch]$WithCpp) {
    $vswhere = Join-Path $VSInstallerDir 'vswhere.exe'
    if (-not (Test-Path -LiteralPath $vswhere)) { return $null }
    $query = @('-latest', '-products', '*', '-version', '18.0', '-property', 'installationPath', '-utf8')
    if ($WithCpp) { $query += @('-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64') }
    return (& $vswhere @query | Select-Object -First 1)
}

function Find-Clang {
    $places = @((Join-Path $DataHome 'tools\llvm\bin\clang++.exe'), (Join-Path $ProgramFiles64 'LLVM\bin\clang++.exe'))
    $vs = Find-VisualStudio
    if ($vs) { $places += Join-Path $vs 'VC\Tools\Llvm\x64\bin\clang++.exe' }
    foreach ($place in $places + (Find-OnPath 'clang++.exe')) {
        $version = Get-ToolVersion $place
        if ($version -and $version.Major -ge $MinClang) { return $place }
    }
    return $null
}

function Find-BuildTool([string]$Exe, [string]$InTools, [string]$InVisualStudio, [version]$Minimum) {
    $places = @(Join-Path $Tools $InTools)
    $vs = Find-VisualStudio
    if ($vs) { $places += Join-Path $vs "Common7\IDE\CommonExtensions\Microsoft\CMake\$InVisualStudio" }
    foreach ($place in $places + (Find-OnPath $Exe)) {
        $version = Get-ToolVersion $place
        if ($version -and $version -ge $Minimum) { return $place }
    }
    return $null
}

function Find-CMake { Find-BuildTool 'cmake.exe' 'cmake\bin\cmake.exe' 'CMake\bin\cmake.exe' ([version]'3.25') }
function Find-Ninja { Find-BuildTool 'ninja.exe' 'ninja\ninja.exe' 'Ninja\ninja.exe' ([version]'1.10') }

function Find-Python {
    $places = @(13, 14, 12, 11 | ForEach-Object { Join-Path $env:LOCALAPPDATA "Programs\Python\Python3$_\python.exe" })
    $places += @(13, 14, 12, 11 | ForEach-Object { Join-Path $ProgramFiles64 "Python3$_\python.exe" })
    foreach ($place in $places + (Find-OnPath 'python.exe')) {
        if (-not (Test-Path -LiteralPath $place)) { continue }
        # The Microsoft Store placeholder is also called python.exe, but it fails this test.
        try { $answer = & $place -c "import sys, venv; print(sys.version_info >= (3, 11) and sys.maxsize > 2**32)" 2>$null } catch { continue }
        if ("$answer".Trim() -eq 'True') { return $place }
    }
    return $null
}

function Test-Window {
    if (-not (Test-Path -LiteralPath $VenvPython)) { return $false }
    try { & $VenvPython -c 'import PySide6.QtWidgets' 2>$null | Out-Null } catch { return $false }
    return $LASTEXITCODE -eq 0
}

function Test-Sdk {
    return [bool](Get-ChildItem -Path (Join-Path $DataHome 'sdk\*\win-amd64\bin\rexglue.exe') -ErrorAction SilentlyContinue) -and
        (Test-Path -LiteralPath $VenvPython) -and ((Invoke-Launcher '--has-sdk') -eq 0)
}

function Invoke-Launcher([string]$Option) {
    & $VenvPython -E -s (Join-Path $Root 'run.py') $Option | Out-Host
    return $LASTEXITCODE
}

# --- installing --------------------------------------------------------------------------------------

function Install-Python {
    Invoke-Installer (Get-Download 'Python') '/passive InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0'
}

function Install-Window {
    $python = Find-Python
    if (-not $python) { throw 'Python is needed first.' }
    & $python -m venv (Join-Path $Root '.venv') | Out-Host
    if ($LASTEXITCODE) { throw 'Python could not prepare the launcher folder. Move the launcher somewhere you can write to, such as Documents.' }
    & $VenvPython -m pip install --quiet --disable-pip-version-check -r (Join-Path $Root 'requirements.txt') | Out-Host
    if ($LASTEXITCODE) { throw 'The window toolkit did not download. Check your internet connection.' }
}

function Install-VisualStudio {
    $wanted = '--add Microsoft.VisualStudio.Workload.NativeDesktop --includeRecommended --passive --norestart'
    $existing = Find-VisualStudio
    if ($existing) {
        Write-Host "  Adding the C++ tools to $existing"
        Invoke-Installer (Join-Path $VSInstallerDir 'setup.exe') "modify --installPath `"$existing`" $wanted" -Admin
    } else {
        Invoke-Installer (Get-Download 'VisualStudio') "$wanted --wait" -Admin
    }
}

function Install-Clang { Invoke-Installer (Get-Download 'LLVM') '/S' -Admin }

function Expand-Tool([string]$Name, [string]$Folder) {
    $archive = Get-Download $Name
    $work = Join-Path $Tools "$Folder.tmp"
    $final = Join-Path $Tools $Folder
    foreach ($old in $work, $final) { if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Recurse -Force } }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($archive, $work)
    $inside = @(Get-ChildItem -LiteralPath $work)
    if ($inside.Count -eq 1 -and $inside[0].PSIsContainer) {
        Move-Item -LiteralPath $inside[0].FullName -Destination $final
        Remove-Item -LiteralPath $work -Recurse -Force
    } else {
        Move-Item -LiteralPath $work -Destination $final
    }
}

function Install-CMake { Expand-Tool 'CMake' 'cmake' }
function Install-Ninja { Expand-Tool 'Ninja' 'ninja' }
function Install-Sdk { if ((Invoke-Launcher '--install-sdk') -ne 0) { throw 'The SDK was not installed. The reason is above.' } }

$Steps = @(
    @{ Name = 'Python 3.13';                 Note = 'runs the launcher';                          Test = { [bool](Find-Python) };                 Install = { Install-Python } }
    @{ Name = 'Launcher window (PySide6)';   Note = 'kept in the launcher folder';                Test = { Test-Window };                         Install = { Install-Window } }
    @{ Name = 'Visual Studio 2026 C++ tools'; Note = 'several GB, the slowest part';              Test = { [bool](Find-VisualStudio -WithCpp) };  Install = { Install-VisualStudio } }
    @{ Name = 'Clang 22 (LLVM)';             Note = '435 MB download';                            Test = { [bool](Find-Clang) };                  Install = { Install-Clang } }
    @{ Name = 'CMake';                       Note = '50 MB, kept with the launcher data';         Test = { [bool](Find-CMake) };                  Install = { Install-CMake } }
    @{ Name = 'Ninja';                       Note = 'under 1 MB, kept with the launcher data';    Test = { [bool](Find-Ninja) };                  Install = { Install-Ninja } }
    @{ Name = 'ReXGlue SDK';                 Note = '115 MB download, the recompiler itself';     Test = { Test-Sdk };                            Install = { Install-Sdk } }
)

if ($Python) { $Steps = @($Steps | Select-Object -Skip 2) }       # the single-file version brings those two along

# --- running -------------------------------------------------------------------------------------------

function Invoke-Steps($Wanted) {
    $failed = @()
    $number = 0
    foreach ($step in $Wanted) {
        $number++
        Write-Host ''
        if ($Quiet) { Write-Host "@@step $number of $(@($Wanted).Count): $($step.Name)" }
        Write-Host "Installing $($step.Name)" -ForegroundColor Yellow
        try {
            & $step.Install | Out-Host
            if (-not (& $step.Test)) {
                if ($script:RestartNeeded) { throw 'Windows has to restart before this can be used.' }
                throw 'The installer finished, but the tool still cannot be found.'
            }
            Write-Host '  Done' -ForegroundColor Green
        } catch {
            Write-Host "  $($_.Exception.Message)" -ForegroundColor Red
            $failed += $step.Name
        }
    }
    return ,$failed
}

function New-Shortcut {
    try {
        $shell = New-Object -ComObject WScript.Shell
        $link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Xeno360.lnk'))
        $link.TargetPath = Join-Path $Root '.venv\Scripts\pythonw.exe'
        $link.Arguments = '"' + (Join-Path $Root 'run.py') + '"'
        $link.WorkingDirectory = $Root
        $link.Save()
    } catch { Write-Host '  The desktop shortcut could not be made. Use start-windows.bat instead.' }
}

function Main {
    Write-Host 'Xeno360: install' -ForegroundColor Yellow
    Write-Host ''
    if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64') {
        Write-Host 'This needs 64-bit Windows on an Intel or AMD processor.' -ForegroundColor Red
        return 1
    }
    Write-Host 'Checking what is already installed...'
    $missing = @()
    foreach ($step in $Steps) {
        if (& $step.Test) { Write-Host "  [ready]   $($step.Name)" }
        else { Write-Host "  [missing] $($step.Name) ($($step.Note))"; $missing += $step }
    }
    if ($missing.Count) {
        $drive = Get-PSDrive -Name $env:SystemDrive.Substring(0, 1) -ErrorAction SilentlyContinue
        Write-Host ''
        if ($drive -and $drive.Free -lt 40GB) {
            Write-Host ("Drive {0} has {1:N0} GB free. The tools plus one large game can need more than that." -f $env:SystemDrive, ($drive.Free / 1GB)) -ForegroundColor Red
        }
        Write-Host 'The missing items are downloaded from their official sites. Windows may ask for permission'
        Write-Host 'for Visual Studio and Clang. Installing them means you accept their license terms:'
        Write-Host '  Visual Studio  https://visualstudio.microsoft.com/license-terms/'
        Write-Host '  LLVM           https://llvm.org/LICENSE.txt'
        Write-Host ''
        if (-not $Quiet) {
            $answer = Read-Host 'Type Y and press Enter to install, or anything else to stop'
            if ($answer -notmatch '^\s*y(es)?\s*$') { Write-Host 'Nothing was installed.'; return 2 }
        }
        $failed = Invoke-Steps $missing
        Write-Host ''
        if ($failed.Count) {
            Write-Host "Not finished: $($failed -join ', ')." -ForegroundColor Red
            if ($Quiet) { Write-Host "@@failed $($failed -join ', ')$(if ($script:RestartNeeded) { '. Restart Windows, then try again' })" }
            if ($script:RestartNeeded) { Write-Host 'Restart Windows, then run this again.' }
            else { Write-Host 'Run this again to retry only those parts.' }
            return 1
        }
        if (Test-Path -LiteralPath $Downloads) { Remove-Item -LiteralPath $Downloads -Recurse -Force -ErrorAction SilentlyContinue }
    }
    Write-Host 'Everything is installed.' -ForegroundColor Green
    if ($script:RestartNeeded) { Write-Host 'Visual Studio asks you to restart Windows before you recompile a game.' }
    if (-not $FromLauncher) {
        New-Shortcut
        Start-Process -FilePath (Join-Path $Root '.venv\Scripts\pythonw.exe') -ArgumentList 'run.py' -WorkingDirectory $Root
    }
    return 0
}

if ($MyInvocation.InvocationName -ne '.') {
    $code = Main
    if (-not $Quiet -and ($code -ne 0 -or $FromLauncher)) { Write-Host ''; Read-Host 'Press Enter to close this window' | Out-Null }
    exit $code
}
