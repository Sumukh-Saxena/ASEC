param(
    [Parameter(Mandatory = $true)][ValidateSet('serve-api', 'run-live', 'deliver')][string]$Command,
    [string]$EnvironmentFile = "$env:ProgramData\ASEC\asec.env",
    [string]$InstallDirectory = "$env:ProgramFiles\ASEC"
)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $EnvironmentFile -PathType Leaf)) {
    throw "ASEC environment file is missing: $EnvironmentFile"
}

# The environment file must be ACL-restricted to the service account and administrators.
foreach ($line in [System.IO.File]::ReadLines($EnvironmentFile)) {
    if ([string]::IsNullOrWhiteSpace($line) -or $line.TrimStart().StartsWith('#')) { continue }
    $separator = $line.IndexOf('=')
    if ($separator -le 0) { throw 'Invalid ASEC environment file entry.' }
    $name = $line.Substring(0, $separator).Trim()
    $value = $line.Substring($separator + 1)
    if ($name -notmatch '^[A-Z][A-Z0-9_]*$') { throw 'Invalid ASEC environment variable name.' }
    [Environment]::SetEnvironmentVariable($name, $value, 'Process')
}

Push-Location -LiteralPath $InstallDirectory
try {
    & "$InstallDirectory\.venv\Scripts\python.exe" -m backend $Command
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
