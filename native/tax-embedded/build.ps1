[CmdletBinding()]
param(
    [string]$Source,
    [string]$QtRoot = "$HOME\Qt\5.9\mingw53_32",
    [string]$MingwRoot = "$HOME\Qt\Tools\mingw530_32",
    [ValidateRange(1,12)][int]$Jobs = 2,
    [string]$Output,
    [string]$BuildRoot,
    [switch]$Check,
    [switch]$ViewportCheck
)
$ErrorActionPreference = 'Stop'
if (-not $Source) { $Source = "$PSScriptRoot\..\..\.dev-state\tax-current" }
if ($Check -and $ViewportCheck) { throw 'Build one test target at a time.' }
$target = if ($Check) { "tax-embedded-check" } elseif ($ViewportCheck) { "tax-viewport-check" } else { "tax-embedded" }
if (-not $Output) {
    $Output = if ($BuildRoot) { "$BuildRoot\$target.exe" } else { "$PSScriptRoot\..\..\.dev-state\$target.exe" }
}
$Source = (Resolve-Path -LiteralPath $Source).Path
if ((git -C $Source rev-parse HEAD) -ne 'ecef32cac72400e46f24c85cf405b12fd9231444' -or (git -C $Source status --porcelain)) {
    throw 'Use a clean 2.0.0.1219 source checkout.'
}
if (-not $BuildRoot) { $BuildRoot = "$PSScriptRoot\..\..\.dev-state\embedded-cloud-build" }
$build = [IO.Path]::GetFullPath($BuildRoot)
$Output = [IO.Path]::GetFullPath($Output)
[IO.Directory]::CreateDirectory($build) | Out-Null
& python "$PSScriptRoot\stage.py" $Source "$build\src"
if ($LASTEXITCODE) { throw 'Failed to stage embedded sources.' }
$Source = "$build\src"
$oldPath = $env:Path
Push-Location -LiteralPath $build
try {
    $env:Path = "$MingwRoot\bin;$QtRoot\bin;$oldPath"
    $main = if ($Check) { "check.cpp" } elseif ($ViewportCheck) { "viewportcheck.cpp" } else { "embedded.cpp" }
    $entry = (Resolve-Path "$PSScriptRoot\$main").Path.Replace('\','/')
    $archive = (Resolve-Path "$PSScriptRoot\archive.cpp").Path.Replace('\','/')
    & "$QtRoot\bin\qmake.exe" "$Source\app\caishui-ui-shell.pro" CONFIG+=business_engine CONFIG+=release -after "TARGET=$target" SOURCES-=main.cpp "SOURCES+=$entry" "SOURCES+=$archive" "INCLUDEPATH+=$($Source.Replace('\','/'))/app" "INCLUDEPATH+=$($PSScriptRoot.Replace('\','/'))"
    if ($LASTEXITCODE) { throw 'qmake failed' }
    & "$MingwRoot\bin\mingw32-make.exe" -f Makefile.Release "-j$Jobs"
    if ($LASTEXITCODE) { throw 'Qt build failed' }
    if ($Output -ne "$build\release\$target.exe") {
        Copy-Item -LiteralPath "$build\release\$target.exe" -Destination $Output
    }
} finally {
    Pop-Location
    $env:Path = $oldPath
}
