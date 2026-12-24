[CmdletBinding()]
param(
    [string]$Source = "$PSScriptRoot\..\..\.dev-state\tax-current",
    [string]$QtRoot = "$HOME\Qt\5.9\mingw53_32",
    [string]$MingwRoot = "$HOME\Qt\Tools\mingw530_32",
    [ValidateRange(1,12)][int]$Jobs = 2
)
$ErrorActionPreference = 'Stop'
$Source = (Resolve-Path -LiteralPath $Source).Path
if ((git -C $Source rev-parse HEAD) -ne 'ecef32cac72400e46f24c85cf405b12fd9231444' -or (git -C $Source status --porcelain)) {
    throw 'Use a clean 2.0.0.1219 source checkout.'
}
$build = [IO.Path]::GetFullPath("$PSScriptRoot\..\..\.dev-state\embedded-build")
[IO.Directory]::CreateDirectory($build) | Out-Null
$oldPath = $env:Path
Push-Location -LiteralPath $build
try {
    $env:Path = "$MingwRoot\bin;$QtRoot\bin;$oldPath"
    $entry = (Resolve-Path "$PSScriptRoot\embedded.cpp").Path.Replace('\','/')
    & "$QtRoot\bin\qmake.exe" "$Source\app\caishui-ui-shell.pro" CONFIG+=business_engine CONFIG+=release -after TARGET=tax-embedded SOURCES-=main.cpp "SOURCES+=$entry" "INCLUDEPATH+=$($Source.Replace('\','/'))/app"
    if ($LASTEXITCODE) { throw 'qmake failed' }
    & "$MingwRoot\bin\mingw32-make.exe" -f Makefile.Release "-j$Jobs"
    if ($LASTEXITCODE) { throw 'Qt build failed' }
    Copy-Item -LiteralPath "$build\release\tax-embedded.exe" -Destination "$build\..\tax-embedded.exe"
} finally {
    Pop-Location
    $env:Path = $oldPath
}
