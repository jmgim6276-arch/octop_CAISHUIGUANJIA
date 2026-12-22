# The only installation mode is explicitly selected by the machine installer.
# Verification and checks never start the redistributable or fetch an installer.
param(
    [ValidateSet('Check', 'Verify', 'Ensure')]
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

function Assert-KxczVcPackage {
    if ((Get-FileHash -LiteralPath $PackagePath -Algorithm SHA256).Hash -ne $expectedHash) {
        throw 'Unexpected Visual C++ x64 redistributable.'
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $PackagePath
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '^CN=Microsoft Corporation,') {
        throw 'Invalid Microsoft redistributable signature.'
    }
}

try {
    if ($Mode -eq 'Verify') {
        Assert-KxczVcPackage
        exit 0
    }
    if (-not [Environment]::Is64BitProcess) { exit 1 }
    if (Test-KxczVcRuntime) { exit 0 }
    if ($Mode -ne 'Ensure') { exit 1 }
    Assert-KxczVcPackage
    $process = Start-Process -FilePath $PackagePath -ArgumentList '/install', '/quiet', '/norestart' -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode -in 3010, 1641) { exit 3010 }
    if ($process.ExitCode -notin 0, 1638) { exit $process.ExitCode }
    # Another instance may have installed a compatible runtime during setup.
    if (-not (Test-KxczVcRuntime)) { exit 1 }
    exit 0
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
