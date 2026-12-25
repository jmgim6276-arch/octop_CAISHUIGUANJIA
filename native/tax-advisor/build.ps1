param(
    [string]$Source = "$PSScriptRoot\..\..\.dev-state\tax-current",
    [string]$QtRoot = "$HOME\Qt\5.9\mingw53_32",
    [string]$MingwRoot = "$HOME\Qt\Tools\mingw530_32",
    [ValidateRange(1,16)][int]$Jobs = 2,
    [string]$BuildDir = "$PSScriptRoot\..\..\.dev-state\tax-cli-build-1220",
    [string]$Output = "$PSScriptRoot\..\..\.dev-state\tax-advisor-cli.exe"
)
$ErrorActionPreference = 'Stop'
$expected = 'ba24bf33dd6db5b72026f1fadde2075c522b769a'
$Source = (Resolve-Path -LiteralPath $Source).Path
if ((git -C $Source rev-parse HEAD) -ne $expected) {
    throw "Expected tax advisor source at $expected"
}
git -C $Source diff --quiet HEAD -- app cwtjbase.cpp cwtjbase.h analysishelpers.cpp analysishelpers.h
if ($LASTEXITCODE -ne 0) { throw 'Modified tax advisor source' }

$build = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BuildDir)
$destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
[IO.Directory]::CreateDirectory($build) | Out-Null
$oldPath = $env:Path
Push-Location -LiteralPath $build
try {
    $env:Path = "$MingwRoot\bin;$QtRoot\bin;$oldPath"
    & "$QtRoot\bin\qmake.exe" "$PSScriptRoot\tax-advisor.pro" "TAX_SOURCE=$($Source.Replace('\','/'))" CONFIG+=release
    if ($LASTEXITCODE -ne 0) { throw 'qmake failed' }
    & "$MingwRoot\bin\mingw32-make.exe" -f Makefile.Release "-j$Jobs"
    if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
    Copy-Item -LiteralPath "$build\release\tax-advisor-cli.exe" -Destination $destination
    Get-FileHash -LiteralPath $destination
} finally {
    $env:Path = $oldPath
    Pop-Location
}
