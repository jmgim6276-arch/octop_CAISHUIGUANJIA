[CmdletBinding()]
param(
    [string]$Source,
    [string]$QtRoot = "$HOME\Qt\5.9\mingw53_32",
    [string]$MingwRoot = "$HOME\Qt\Tools\mingw530_32",
    [ValidateRange(1,12)][int]$Jobs = 2,
    [string]$Output,
    [string]$BuildRoot,
    [switch]$Check,
    [switch]$ViewportCheck,
    [switch]$WorkspaceCheck
)
$ErrorActionPreference = 'Stop'
if (-not $Source) { $Source = "$PSScriptRoot\..\..\.dev-state\tax-current-1220" }
if (([int]$Check.IsPresent + [int]$ViewportCheck.IsPresent + [int]$WorkspaceCheck.IsPresent) -gt 1) { throw 'Build one test target at a time.' }
$target = if ($Check) { "tax-embedded-check" } elseif ($ViewportCheck) { "tax-viewport-check" } elseif ($WorkspaceCheck) { "tax-embedded-workspace-check" } else { "tax-embedded" }
if (-not $Output) {
    $Output = if ($BuildRoot) { "$BuildRoot\$target.exe" } else { "$PSScriptRoot\..\..\.dev-state\$target.exe" }
}
$Source = (Resolve-Path -LiteralPath $Source).Path
if ((git -C $Source rev-parse HEAD) -ne 'ba24bf33dd6db5b72026f1fadde2075c522b769a' -or (git -C $Source status --porcelain)) {
    throw 'Use a clean 2.0.0.1220 source checkout.'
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
    $main = if ($Check) { "check.cpp" } elseif ($ViewportCheck) { "viewportcheck.cpp" } elseif ($WorkspaceCheck) { "workspacecheck.cpp" } else { "embedded.cpp" }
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
