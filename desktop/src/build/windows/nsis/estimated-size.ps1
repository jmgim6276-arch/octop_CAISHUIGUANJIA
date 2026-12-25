# Build only. Read central-directory lengths without extracting or opening members.
param(
    [Parameter(Mandatory)][string]$RuntimeZip,
    [Parameter(Mandatory)][string]$Binary,
    [Parameter(Mandatory)][string]$OutputFile
)
$ErrorActionPreference = 'Stop'
$env:PSModulePath = Join-Path $PSHOME 'Modules'
Add-Type -AssemblyName System.IO.Compression.FileSystem

$program = Get-Item -LiteralPath $Binary
if ($program.PSIsContainer -or $program.Length -le 0) { throw 'Missing program binary.' }
$archive = [IO.Compression.ZipFile]::OpenRead((Get-Item -LiteralPath $RuntimeZip).FullName)
try {
    [long]$payload = 0
    foreach ($entry in $archive.Entries) {
        if ($entry.Name) { $payload += $entry.Length }
    }
} finally {
    $archive.Dispose()
}

$kib = [Math]::Ceiling(($program.Length + $payload) / 1024)
if ($payload -le 0 -or $kib -gt [uint32]::MaxValue) { throw 'Invalid installed size.' }
[IO.File]::WriteAllText($OutputFile, ('0x{0:X8}' -f [uint32]$kib), [Text.Encoding]::ASCII)
