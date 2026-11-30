# Transcribe installer (Windows 10/11). Run via "Install Transcribe.bat".
# Installs into %LOCALAPPDATA%\Transcribe. No admin rights needed. Never touches CleanRead.
# -Root, -NoShortcuts and -NoOpen are for testing it.
param([string]$Root = (Join-Path $env:LOCALAPPDATA 'Transcribe'), [switch]$NoShortcuts, [switch]$NoOpen)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$AppDir = Join-Path $Root 'app'
$Venv   = Join-Path $Root 'venv'
$Tmp    = Join-Path $Root 'downloads'
$PyInstallerUrl = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe'

function Step($n, $text) { Write-Host ""; Write-Host "[$n/4] $text" -ForegroundColor Cyan }
function Ok($text) { Write-Host "      $text" -ForegroundColor Green }
function Fail($text) { throw $text }

function Download($url, $dest) {
    $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
    if (Test-Path $curl) {
        & $curl -L --fail --retry 3 -o $dest $url
        if ($LASTEXITCODE -ne 0) { Fail "Download failed: $url" }
    } else {
        Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing
    }
}

function Find-Python {
    # A Python 3.12, 3.13 or 3.11 that includes tkinter (the window toolkit)
    $check = 'import sys, tkinter; print(sys.executable)'
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        foreach ($v in '3.12', '3.13', '3.11') {
            try {
                $exe = (& py "-$v" -c $check 2>$null | Select-Object -Last 1)
                if ($LASTEXITCODE -eq 0 -and $exe -and (Test-Path $exe)) { return $exe.Trim() }
            } catch {}
        }
    }
    foreach ($v in '312', '313', '311') {
        $exe = Join-Path $env:LOCALAPPDATA "Programs\Python\Python$v\python.exe"
        if (Test-Path $exe) {
            try {
                & $exe -c $check *> $null
                if ($LASTEXITCODE -eq 0) { return $exe }
            } catch {}
        }
    }
    return $null
}

try {
    Write-Host "Transcribe setup" -ForegroundColor White
    Write-Host "This takes a few minutes. Leave this window open."
    $from = Join-Path $PSScriptRoot 'app'
    if (-not ((Test-Path (Join-Path $from 'Transcribe.pyw')) -and (Test-Path (Join-Path $from 'launcher.pyw')))) {
        Fail "Some of the setup files are missing. Right-click the zip file, choose Extract All, then run Install Transcribe from the extracted folder."
    }
    New-Item -ItemType Directory -Force -Path $Root, $AppDir, $Tmp | Out-Null

    Step 1 "Checking for Python..."
    $python = Find-Python
    if (-not $python) {
        Write-Host "      Python not found - installing Python 3.12 (just for you, no admin needed)..."
        $winget = Get-Command winget -ErrorAction SilentlyContinue
        if ($winget) {
            & winget install -e --id Python.Python.3.12 --scope user --silent `
                --accept-package-agreements --accept-source-agreements | Out-Host
            $python = Find-Python
        }
        if (-not $python) {
            $inst = Join-Path $Tmp 'python-installer.exe'
            Download $PyInstallerUrl $inst
            Start-Process -FilePath $inst -Wait -ArgumentList `
                '/quiet', 'InstallAllUsers=0', 'PrependPath=0', 'Include_tcltk=1', `
                'Include_launcher=1', 'Include_test=0', 'Shortcuts=0'
            Remove-Item $inst -Force -ErrorAction SilentlyContinue
            $python = Find-Python
        }
        if (-not $python) { Fail "Couldn't install Python automatically. Install Python 3.12 from python.org, then run this setup again." }
    }
    Ok "Using $python"

    Step 2 "Getting the parts that open pictures and PDFs..."
    $vpy = Join-Path $Venv 'Scripts\python.exe'
    if (-not (Test-Path $vpy)) {
        & $python -m venv $Venv
        if ($LASTEXITCODE -ne 0) { Fail "Couldn't create Transcribe's own Python." }
    }
    & $vpy -m pip install --quiet --disable-pip-version-check numpy pillow pypdfium2
    if ($LASTEXITCODE -ne 0) { Fail "Couldn't get them. Check that this computer is on the internet and run setup again." }
    & $vpy -c "import numpy, pypdfium2, tkinter; from PIL import Image, ImageTk"
    if ($LASTEXITCODE -ne 0) { Fail "They were installed but won't start. Restart the computer and run setup again." }
    Ok "Done"

    Step 3 "Copying Transcribe..."
    Copy-Item -Path (Join-Path $from '*') -Destination $AppDir -Recurse -Force
    Ok "Done"

    Step 4 "Adding Transcribe to your Desktop and Start menu..."
    $pyw = Join-Path $Venv 'Scripts\pythonw.exe'
    $script = Join-Path $AppDir 'launcher.pyw'   # checks for updates, then opens Transcribe
    if (-not $NoShortcuts) {
        $shell = New-Object -ComObject WScript.Shell
        foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
            $lnk = $shell.CreateShortcut((Join-Path $dir 'Transcribe.lnk'))
            $lnk.TargetPath = $pyw
            $lnk.Arguments = "`"$script`""
            $lnk.WorkingDirectory = $AppDir
            $lnk.IconLocation = (Join-Path $AppDir 'cleanread.ico')
            $lnk.Description = 'Read printed and handwritten pages and typeset them'
            $lnk.Save()
        }
    }
    Ok "Done"

    Write-Host ""
    Write-Host "All set! Transcribe is on your Desktop." -ForegroundColor Green
    if (-not $NoOpen) { Start-Process -FilePath $pyw -ArgumentList "`"$script`"" -WorkingDirectory $AppDir }
    exit 0
}
catch {
    Write-Host ""
    Write-Host "Setup stopped: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Nothing is broken - you can run setup again."
    exit 1
}
