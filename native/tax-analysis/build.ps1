[CmdletBinding()]
param(
    [string]$Source = "$PSScriptRoot\..\..\.dev-state\tax-current",
    [string]$BuildDir = "$PSScriptRoot\..\..\.dev-state\analysis-adapter-1220",
    [string]$Output = "$PSScriptRoot\..\..\.dev-state\tax-analysis.exe",
    [string]$QtRoot = "$HOME\Qt\5.9\mingw53_32",
    [string]$MingwRoot = "$HOME\Qt\Tools\mingw530_32",
    [ValidateRange(1,12)][int]$Jobs = 2
)
$ErrorActionPreference = "Stop"
$ref = git -C $Source rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $ref -ne "ba24bf33dd6db5b72026f1fadde2075c522b769a") {
    throw "Expected the 2.0.0.1220 source checkout."
}
$changes = git -C $Source status --porcelain --untracked-files=normal
if ($LASTEXITCODE -ne 0 -or $changes) { throw "Use a clean tax advisor source checkout." }
$pro = (Resolve-Path "$Source\tests\analysis-review-integration.pro").Path
$adapter = (Resolve-Path "$PSScriptRoot\analysis.cpp").Path.Replace('\','/')
$destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
$oldPath = $env:Path
$build = New-Item -Path $BuildDir -ItemType Directory -Force
Push-Location $build
try {
    $env:Path = "$QtRoot\bin;$MingwRoot\bin;$oldPath"
    # Use the source repository's list of engine dependencies, with the production adapter entry.
    & "$QtRoot\bin\qmake.exe" $pro "CONFIG+=release" -after "TARGET=tax-analysis" "SOURCES-=analysis-review-integration.cpp" "SOURCES+=$adapter"
    if ($LASTEXITCODE) { throw "qmake failed" }
    & "$MingwRoot\bin\mingw32-make.exe" "-j$Jobs" -f Makefile.Release
    if ($LASTEXITCODE) { throw "Analysis build failed" }
    Copy-Item -LiteralPath "release\tax-analysis.exe" -Destination $destination
    Get-FileHash -LiteralPath $destination
} finally {
    Pop-Location
    $env:Path = $oldPath
}
