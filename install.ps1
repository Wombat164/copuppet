# copuppet installer for Windows (user scope; no admin, nothing runs at startup).
#
# Run it from the folder you downloaded it to:
#     powershell -ExecutionPolicy Bypass -File .\install.ps1
# It gets uv (a pinned release, checked against its SHA-256), installs copuppet with its own Python under
# %LOCALAPPDATA%\copuppet, and then starts `copuppet install`, the wizard that checks, asks and repairs.
# Run it again any time: every step looks first and only does what is missing.
# To remove copuppet, its Python and uv again:  powershell -ExecutionPolicy Bypass -File .\install.ps1 -Uninstall
#
# If your organisation blocks scripts, use the Python path instead (same result):
#     py -m pip install --user "copuppet[edge,mcp,docs]"
#     py -m copuppet install
#
# This file is ASCII only on purpose (PowerShell 5.1 reads files without a BOM as ANSI).

[CmdletBinding()]
param(
    [string]$Version = "0.1.7.2",
    [switch]$AllowDowngrade,
    [switch]$Yes,
    [switch]$SelfTest,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"                      # RT17-14: downloads are 10x slower with the bar
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$UvVersion = "0.13.10"
$UvBuilds = @{                                               # from the GitHub release metadata (digest field)
    "AMD64" = @{ Name = "uv-x86_64-pc-windows-msvc.zip";  Size = 15641577;
                 Sha256 = "297b3881fe1adfb922becc2c1613202abb41dc83ea5ff43d472aa087ca1f8683" }
    "ARM64" = @{ Name = "uv-aarch64-pc-windows-msvc.zip"; Size = 15841571;
                 Sha256 = "f223bcd3fa010174ffeeb885cc1d5334bb81388640c65baa5b8b42b47017337e" }
}

$Root = Join-Path $env:LOCALAPPDATA "copuppet"
$UvDir = Join-Path $Root "uv"
$Uv = Join-Path $UvDir "uv.exe"
$Bin = Join-Path $Root "bin"
$Log = Join-Path $Root "install.log"
$exe = Join-Path $Bin "copuppet.exe"

function Say([string]$Text) { Write-Host $Text }
function Ask([string]$Question) {
    if ($Yes) { return $true }
    $a = Read-Host "$Question [Y/n]"
    return ($a -eq "" -or $a -match "^(y|yes)$")
}
function Stop-WithHelp([string]$Why, [string]$Next) {
    Say ""
    Say "copuppet could not be installed: $Why"
    Say "Next: $Next"
    Say "The Python path also works: py -m pip install --user ""copuppet[edge,mcp,docs]""  then  py -m copuppet install"
    exit 2
}

function Stop-Removal([string]$Why, [string]$Next) {
    Say ""
    Say "copuppet could not be removed completely: $Why"
    Say "Next: $Next"
    exit 2
}

# ---------- where we are ----------
if ($ExecutionContext.SessionState.LanguageMode -ne "FullLanguage") {
    Stop-WithHelp "PowerShell runs in $($ExecutionContext.SessionState.LanguageMode) mode here (an AppLocker or WDAC policy)." `
                  "ask IT to allow this script, or use the Python path below."
}
$arch = $env:PROCESSOR_ARCHITECTURE
if ($env:PROCESSOR_ARCHITEW6432) { $arch = $env:PROCESSOR_ARCHITEW6432 }
if (-not $UvBuilds.ContainsKey($arch)) { Stop-WithHelp "this PC's processor ($arch) has no uv build here." "use the Python path below." }
$build = $UvBuilds[$arch]

# uv: its own folders under copuppet's (RT17-7), the Windows certificate store and proxy (RT17-4)
$env:UV_TOOL_DIR = Join-Path $Root "tools"
$env:UV_TOOL_BIN_DIR = $Bin
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Root "python"
$env:UV_CACHE_DIR = Join-Path $Root "cache"
$env:UV_SYSTEM_CERTS = "1"                                    # uv 0.13: replaces UV_NATIVE_TLS (#141)
$env:PATH = "$Bin;$env:PATH"                                   # this run finds copuppet; uv does not warn (#141)
$proxy = [Net.WebRequest]::GetSystemWebProxy().GetProxy([Uri]"https://pypi.org")
if ($proxy -and $proxy.Host -ne "pypi.org" -and -not $env:HTTPS_PROXY) { $env:HTTPS_PROXY = $proxy.AbsoluteUri }

if ($SelfTest) {
    Say "self-test: language $($ExecutionContext.SessionState.LanguageMode), arch $arch, uv $UvVersion ($($build.Name)), root $Root"
    exit 0
}

# ---------- uninstall (#141) ----------
if ($Uninstall) {
    if (-not (Test-Path $Root)) { Say "copuppet is not installed in $Root; nothing to remove."; exit 0 }
    Say "This removes copuppet, its Python and uv from $Root, its Start-menu shortcuts and app keys, and the PATH entry."
    $ErrorActionPreference = "Continue"                         # PowerShell 5.1 turns a tool's stderr into a stop
    $running = @(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($Root, [StringComparison]::OrdinalIgnoreCase) })
    if ($running) {
        Stop-Removal "copuppet is still running ($(($running | ForEach-Object { $_.Name }) -join ', '))." `
                      "close the copuppet app, serve or chat windows, then run this again."
    }
    if (-not (Ask "Remove them?")) { Say "Nothing was removed."; exit 1 }
    $env:COPUPPET_INSTALL_PS1 = "uninstall"                      # the wizard then does not point back to this script
    if (Test-Path $exe) {
        if ($Yes) { & $exe install --uninstall --yes } else { & $exe install --uninstall }
    }
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($userPath -and (($userPath -split ";") -contains $Bin)) {      # touched only when our entry is there
        $kept = ($userPath -split ";" | Where-Object { $_ -ne $Bin }) -join ";"
        [Environment]::SetEnvironmentVariable("Path", $kept, "User")
    }
    foreach ($d in "bin", "tools", "python", "cache", "uv") {   # only our own folders; rmdir removes a link, never follows it
        $p = Join-Path $Root $d
        if (Test-Path -LiteralPath $p) { cmd /c "rmdir /s /q `"$p`"" }
    }
    foreach ($f in "install.log", "install-state.json") { Remove-Item -LiteralPath (Join-Path $Root $f) -Force -ErrorAction SilentlyContinue }
    $left = @("bin", "tools", "python", "cache", "uv" | Where-Object { Test-Path -LiteralPath (Join-Path $Root $_) })
    if ($left) {
        Stop-Removal "some files in $Root could not be removed ($($left -join ', ')); a program may still use them." `
                      "close copuppet's windows (or sign out and in again), then run this again."
    }
    if (-not (Get-ChildItem -LiteralPath $Root -Force)) { Remove-Item -LiteralPath $Root -Force }
    if (Test-Path $Root) { Say "Left in place (not created by this script): $Root" }
    Say "copuppet is removed. Your settings, skins, run ledgers and Copilot's Edge profile (with your sign-in) stay in"
    Say "$(Join-Path $HOME '.copuppet'); delete that folder yourself if you want them gone too."
    exit 0
}

New-Item -ItemType Directory -Force $Root | Out-Null
Start-Transcript -Path $Log -Append | Out-Null
Say "copuppet $Version for Windows. Everything goes into $Root (your user account only)."

# ---------- uv ----------
$needUv = $true
if (Test-Path $Uv) {
    try { $v = & $Uv --version 2>$null; if ($v -match [regex]::Escape($UvVersion)) { $needUv = $false } } catch { }
}
if ($needUv) {
    $url = "https://github.com/astral-sh/uv/releases/download/$UvVersion/$($build.Name)"
    Say ""
    Say "Needed: uv $UvVersion, a small tool that installs copuppet and its own Python."
    Say "  from:   $url"
    Say "  size:   $([math]::Round($build.Size / 1MB, 1)) MB"
    Say "  sha256: $($build.Sha256) (checked before use)"
    Say "  to:     $UvDir"
    if (-not (Ask "Download it?")) { Stop-WithHelp "you did not allow the download." "run this again, or use the Python path below." }
    $zip = Join-Path $Root $build.Name
    try { Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing -UseDefaultCredentials }
    catch { Stop-WithHelp "the download failed ($($_.Exception.Message))." "check the network or proxy, or ask IT to allow github.com." }
    $got = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLower()
    if ($got -ne $build.Sha256) {
        Remove-Item $zip -Force
        Stop-WithHelp "the downloaded file does not match its checksum (got $got)." "do not use it; report this at github.com/Wombat164/copuppet."
    }
    New-Item -ItemType Directory -Force $UvDir | Out-Null
    Expand-Archive -Path $zip -DestinationPath $UvDir -Force
    Remove-Item $zip -Force
}
try { & $Uv --version | Out-Null }                              # RT17-3: an AppLocker exe rule shows up here
catch { Stop-WithHelp "Windows blocked running $Uv (an organisation policy)." "ask IT to allow programs in your AppData, or use the Python path below." }

# ---------- copuppet ----------
$have = ""
if (Test-Path $exe) { try { $have = (& $exe --version 2>$null) -replace "[^0-9.]", "" } catch { } }
if ($have -and ([version]$have -gt [version]$Version) -and -not $AllowDowngrade) {   # RT17-13
    Stop-WithHelp "copuppet $have is installed, newer than $Version." "use the newest install.ps1, or add -AllowDowngrade on purpose."
}
if ($have -ne $Version) {
    Say ""
    Say "Needed: copuppet $Version with Microsoft Edge support, and Python 3.12 for it, from pypi.org and python.org"
    Say "builds and the document libraries (about 140 MB in all), installed into $Root."
    if (-not (Ask "Install it?")) { Stop-WithHelp "you did not allow the install." "run this again when you are ready." }
    & $Uv tool install --force --python 3.12 "copuppet[edge,mcp,docs]==$Version"
    if ($LASTEXITCODE -ne 0) { Stop-WithHelp "uv could not install copuppet (exit $LASTEXITCODE)." "see $Log; a proxy or TLS inspection is the usual cause." }
}
try { & $exe --version | Out-Null }
catch { Stop-WithHelp "Windows blocked running $exe (an organisation policy)." "ask IT, or use the Python path below." }

$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not ($userPath -split ";" | Where-Object { $_ -eq $Bin })) {
    if (Ask "Add copuppet to your PATH, so 'copuppet' works in new terminals?") { & $Uv tool update-shell | Out-Null }
}
Stop-Transcript | Out-Null

# ---------- the wizard ----------
Say ""
& $exe install
exit $LASTEXITCODE
