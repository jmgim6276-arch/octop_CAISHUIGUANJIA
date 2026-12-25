param(
    [string]$Source = "$PSScriptRoot\..\..\.dev-state\tax-current",
    [string]$MingwRoot = "$PSScriptRoot\..\..\.dev-state\embedded-sdk\Tools\mingw810_64",
    [string]$BuildDir = "$PSScriptRoot\..\..\.dev-state\excel-build-1220",
    [string]$Output = "$PSScriptRoot\..\..\.dev-state\excel-parser.exe",
    [ValidateRange(1,12)][int]$Jobs = 2
)
$ErrorActionPreference = 'Stop'
$Source = (Resolve-Path -LiteralPath $Source).Path
if ((git -C $Source rev-parse HEAD) -ne 'ba24bf33dd6db5b72026f1fadde2075c522b769a') {
    throw 'Expected the 2.0.0.1220 source checkout.'
}
$changes = git -C $Source status --porcelain -- excel-parser packaging/windows
if ($LASTEXITCODE -ne 0 -or $changes) { throw 'Modified Excel parser or Windows resources.' }
$bin = (Resolve-Path -LiteralPath "$MingwRoot\bin").Path
$windres = (Resolve-Path -LiteralPath "$bin\windres.exe").Path
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BuildDir)
$destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
$oldPath, $oldWindres = $env:Path, $env:SYY_WINDRES
Push-Location -LiteralPath "$Source\excel-parser"
try {
    $env:Path = "$bin;$oldPath"
    $env:SYY_WINDRES = $windres
    # Preserve the upstream helper metadata and its Windows manifest.
    & cargo +stable-x86_64-pc-windows-gnu build --locked --release --target-dir $target --jobs $Jobs
    if ($LASTEXITCODE) { throw 'Excel parser build failed.' }
    Copy-Item -LiteralPath "$target\release\excel-parser.exe" -Destination $destination
    Get-FileHash -LiteralPath $destination
} finally {
    $env:Path = $oldPath
    $env:SYY_WINDRES = $oldWindres
    Pop-Location
}
