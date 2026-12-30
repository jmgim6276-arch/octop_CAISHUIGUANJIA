<# Build the 1219 x64 worker overlay, keeping x86 Qt in the UI directory.
With -Fetch, install Qt 5.15.2 / GCC 8.1.0 under Sdk and rebuild the pinned
OFD adapter if missing. Without -Fetch use the prepared, offline SDK.
The Excel parser is the separate release build from that same checkout.
#>
param(
    [Parameter(Mandatory)][string]$BaseInstallation,
    [string]$Source = '.dev-state\tax-current',
    [string]$Sdk = '.dev-state\embedded-sdk',
    [string]$Excel = '.dev-state\excel-parser.exe',
    [string]$Output = '.dev-state\tax-embedded-overlay',
    [switch]$Fetch
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath "$PSScriptRoot\..\..").Path
$Source = (Resolve-Path -LiteralPath $Source).Path
if ($Fetch -and -not (Test-Path -LiteralPath $Sdk)) {
    New-Item -ItemType Directory -Path $Sdk | Out-Null
}
$Sdk = (Resolve-Path -LiteralPath $Sdk).Path
$Excel = (Resolve-Path -LiteralPath $Excel).Path
$base = (Resolve-Path -LiteralPath $BaseInstallation).Path
$Output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
if (Test-Path -LiteralPath $Output) { throw "Choose a fresh output directory: $Output" }
if ((git -C $Source rev-parse HEAD) -ne 'ecef32cac72400e46f24c85cf405b12fd9231444' -or
    (git -C $Source status --porcelain)) { throw 'A clean 2.0.0.1219 candidate checkout is required.' }
$python = "$repo\.venv\Scripts\python.exe"
$qt = "$Sdk\5.15.2\mingw81_64"
$mingw = "$Sdk\Tools\mingw810_64"
$qtSource = "$Sdk\qtbase-everywhere-src-5.15.2"
$font = "$Sdk\scm-ofd-font-view.jar"
$program = "$base\versions\stable-bridge-1208\program"
function Assert-AdvisorDigest([string]$File, [string]$Expected) {
    if ((Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash -ne $Expected) {
        throw "Unexpected build input: $File"
    }
}
Assert-AdvisorDigest "$base\manifests\stable-bridge-1208.json" 'f7528cd7fe28fb69cb2afc54f162a01f0dc1f3e2acd73da32526f9965825e5eb'
if ($Fetch) {
    & $python -B "$PSScriptRoot\prepare-sdk.py" --sdk $Sdk --source $Source --program $program
    if ($LASTEXITCODE) { throw 'Could not bootstrap the worker SDK.' }
}
Assert-AdvisorDigest $font '1f62d8fb205263f5a9b72546f99e16dbef713faff7d998ac836505d883acc821'
Assert-AdvisorDigest "$Sdk\qt-source.zip" '6bc369d0a9d24f185abcd718ee0f003b8da09ddeef4f90b35088bd46152b7507'
$build = Join-Path $Sdk ("native-" + [guid]::NewGuid().ToString('N').Substring(0, 10))
$savedPath = $env:PATH
$env:PATH = "$mingw\bin;$qt\bin;$savedPath"
New-Item -ItemType Directory -Path $build | Out-Null
Push-Location -LiteralPath $build
try {
    if ((& "$qt\bin\qmake.exe" -query QT_VERSION) -ne '5.15.2') { throw 'Incorrect Qt version.' }
    if ((& "$mingw\bin\gcc.exe" -dumpmachine) -ne 'x86_64-w64-mingw32') { throw 'Use x64 MinGW.' }
    & "$qt\bin\qmake.exe" "$Source\app\word-worker\word-worker.pro" -spec win32-g++ 'CONFIG+=release'
    if ($LASTEXITCODE) { throw 'Word worker qmake failed.' }
    & "$mingw\bin\mingw32-make.exe" -s -j2 release
    if ($LASTEXITCODE) { throw 'Word worker compilation failed.' }
    & "$Source\packaging\windows\build_native_pdf_helpers.ps1" -QtBuild $qt -Mingw $mingw -Build "$build\pdf"
    $overlay = "$build\overlay"
    $fetchArgs = @()
    if ($Fetch) { $fetchArgs += '--fetch' }
    & $python -B "$Source\packaging\prepare_native_runtime.py" --helpers "$build\pdf\helpers" --qt "$qt\bin" --qt-source $qtSource --mingw "$mingw\bin" --previous-program $program --cache "$Sdk\cache" --output $overlay @fetchArgs
    if ($LASTEXITCODE) { throw 'The pinned Python and PDF runtime could not be prepared.' }
    $dest = "$overlay\program"
    Copy-Item -LiteralPath "$build\release\word-export-worker.exe","$qt\bin\Qt5Gui.dll" -Destination "$dest\runtime\native64"
    Copy-Item -LiteralPath $Excel -Destination "$dest\excel-parser.exe"
    New-Item -ItemType Directory -Path "$dest\invoicebatch-ofd" | Out-Null
    Copy-Item -LiteralPath $font -Destination "$dest\invoicebatch-ofd"
    Copy-Item -LiteralPath "$mingw\licenses\zlib" -Destination "$dest\third-party\native64\mingw" -Recurse
    Copy-Item -LiteralPath "$qtSource\src\3rdparty\zlib\LICENSE" -Destination "$dest\third-party\native64\qt\zlib-LICENSE.txt"
    & $python -B "$repo\scripts\windows\build_tax_advisor.py" --seal-overlay $overlay --source $Source
    if ($LASTEXITCODE) { throw 'Embedded worker validation failed.' }
    if ((Resolve-Path -LiteralPath $overlay).Path -ne "$build\overlay" -or
        (Test-Path -LiteralPath $Output)) { throw 'Staging path changed during build.' }
    [System.IO.Directory]::Move($overlay, $Output)
    Write-Output "KXCZ_TAX_ADVISOR_OVERLAY=$Output"
} finally {
    Pop-Location
    $env:PATH = $savedPath
}
