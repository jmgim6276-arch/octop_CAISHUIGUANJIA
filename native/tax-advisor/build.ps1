param(
    [string]$Source = "$PSScriptRoot\..\..\.dev-state\tax-current",
    [string]$QtRoot = "$HOME\Qt\5.9\mingw53_32",
    [string]$MingwRoot = "$HOME\Qt\Tools\mingw530_32",
    [ValidateRange(1,16)][int]$Jobs = 2
)
$ErrorActionPreference = 'Stop'
$expected = 'ecef32cac72400e46f24c85cf405b12fd9231444'
$Source = (Resolve-Path -LiteralPath $Source).Path
if ((git -C $Source rev-parse HEAD) -ne $expected) {
    throw "Expected tax advisor source at $expected"
}
git -C $Source diff --quiet HEAD -- app cwtjbase.cpp cwtjbase.h analysishelpers.cpp analysishelpers.h
if ($LASTEXITCODE -ne 0) { throw 'Modified tax advisor source' }

$build = [IO.Path]::GetFullPath("$PSScriptRoot\..\..\.dev-state\tax-cli-build-1219")
[IO.Directory]::CreateDirectory($build) | Out-Null
$oldPath = $env:Path
Push-Location -LiteralPath $build
try {
    $env:Path = "$MingwRoot\bin;$QtRoot\bin;$oldPath"
    & "$QtRoot\bin\qmake.exe" "$PSScriptRoot\tax-advisor.pro" "TAX_SOURCE=$($Source.Replace('\','/'))" CONFIG+=release
    if ($LASTEXITCODE -ne 0) { throw 'qmake failed' }
    & "$MingwRoot\bin\mingw32-make.exe" -f Makefile.Release "-j$Jobs"
    if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
    Copy-Item -LiteralPath "$build\release\tax-advisor-cli.exe" -Destination "$build\..\tax-advisor-cli.exe"
} finally {
    $env:Path = $oldPath
    Pop-Location
}
