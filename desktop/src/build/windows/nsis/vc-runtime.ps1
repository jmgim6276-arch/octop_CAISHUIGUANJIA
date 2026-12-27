# Verify and Check only inspect files. Ensure is for the legacy machine installer.
# The per-user installer selects a Customer action only after an interactive opt-in.
param(
    [ValidateSet('Check', 'Verify', 'Ensure', 'CustomerVC', 'CustomerWebView')]
    [string]$Mode = 'Check',
    [string]$PackagePath = (Join-Path $PSScriptRoot 'vc_redist.x64.exe')
)
$ErrorActionPreference = 'Stop'
# A build tool or a launcher may pass the module locations of another PowerShell version.
$env:PSModulePath = Join-Path $PSHOME 'Modules'
$expectedHash = '9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9'

function Test-KxczVcRuntime {
    if (-not [Environment]::Is64BitProcess) { return $false }
    foreach ($name in 'msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll') {
        $path = Join-Path ([Environment]::SystemDirectory) $name
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $false }
        $info = (Get-Item -LiteralPath $path).VersionInfo
        $version = [version]::new($info.FileMajorPart, $info.FileMinorPart, $info.FileBuildPart, $info.FilePrivatePart)
        if ($version -lt [version]'14.52.37029.0') { return $false }
    }
    return $true
}

function Assert-KxczPackage([string]$File, [string]$Digest) {
    if ((Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash -ne $Digest) {
        throw 'Unexpected Microsoft installer.'
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $File
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '^CN=Microsoft Corporation,') {
        throw 'Invalid Microsoft redistributable signature.'
    }
}

function Test-KxczWebView {
    $suffix = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    foreach ($key in "HKLM:\SOFTWARE\WOW6432Node\$suffix", "HKCU:\Software\$suffix") {
        if (-not (Test-Path -LiteralPath $key)) { continue }
        $version = (Get-Item -LiteralPath $key).GetValue('pv')
        if ($version -match '^\d{1,9}(\.\d{1,9}){3}$' -and [version]$version -gt [version]'0.0.0.0') {
            return $true
        }
    }
    return $false
}

function Install-KxczCustomerComponent([bool]$WebView) {
    # No arbitrary package path, caller-supplied arguments, script elevation or
    # policy overrides. Leave any Windows consent to the Microsoft bootstrapper.
    if ($WebView) {
        if (Test-KxczWebView) { return 0 }
        $file = Join-Path $PSScriptRoot 'webview2bootstrapper\MicrosoftEdgeWebview2Setup.exe'
        $digest = '7EBC4CE80143EF89CEA86A61EA151502868DB6CAAA678B8B43660A66ACE11C3A'
        $arguments = '/silent', '/install'
    } else {
        if (Test-KxczVcRuntime) { return 0 }
        $file = Join-Path $PSScriptRoot 'vc_redist.x64.exe'
        $digest = $expectedHash
        $arguments = '/install', '/quiet', '/norestart'
    }
    foreach ($item in $PSScriptRoot, [IO.Path]::GetDirectoryName($file), $file) {
        if ([IO.File]::GetAttributes($item) -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Unexpected link in prerequisite path.'
        }
    }
    # Deny replacement or writes from verification through process completion.
    $guard = [IO.File]::Open($file, 'Open', 'Read', 'Read')
    try {
        Assert-KxczPackage $file $digest
        $process = Start-Process -FilePath $file -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru -WorkingDirectory ([Environment]::SystemDirectory)
        $code = $process.ExitCode
    } finally {
        $guard.Dispose()
    }
    if ($code -in 3010, 1641) { return 3010 }
    if ($code -in 1223, 1602, -2147023673) { return 1223 }
    if ($WebView) {
        if ($code -ne 0 -or -not (Test-KxczWebView)) { return 1 }
    } elseif ($code -notin 0, 1638 -or -not (Test-KxczVcRuntime)) { return 1 }
    return 0
}

try {
    if ($Mode -eq 'Verify') {
        Assert-KxczPackage $PackagePath $expectedHash
        exit 0
    }
    if (-not [Environment]::Is64BitProcess) { exit 1 }
    if ($Mode -in 'CustomerVC', 'CustomerWebView') {
        exit (Install-KxczCustomerComponent ($Mode -eq 'CustomerWebView'))
    }
    if (Test-KxczVcRuntime) { exit 0 }
    if ($Mode -ne 'Ensure') { exit 1 }
    Assert-KxczPackage $PackagePath $expectedHash
    $process = Start-Process -FilePath $PackagePath -ArgumentList '/install', '/quiet', '/norestart' -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode -in 3010, 1641) { exit 3010 }
    if ($process.ExitCode -notin 0, 1638) { exit $process.ExitCode }
    # Another instance may have installed a compatible runtime during setup.
    if (-not (Test-KxczVcRuntime)) { exit 1 }
    exit 0
} catch {
    if ($_.Exception.NativeErrorCode -eq 1223) { exit 1223 }
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
