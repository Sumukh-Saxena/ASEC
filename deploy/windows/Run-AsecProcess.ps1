param(
    [Parameter(Mandatory = $true)][ValidateSet('serve-api', 'deliver')][string]$Command,
    [string]$Profile,
    [string]$EnvironmentFile = "$env:ProgramData\ASEC\asec.env",
    [string]$InstallDirectory = "$env:ProgramFiles\ASEC"
)

$ErrorActionPreference = 'Stop'
if (!$Profile -and -not (Test-Path -LiteralPath $EnvironmentFile -PathType Leaf)) {
    throw "ASEC environment file is missing: $EnvironmentFile"
}

# The environment file must be ACL-restricted to the service account and administrators.
if ($Profile) {
    $Profile = (Resolve-Path -LiteralPath $Profile -ErrorAction Stop).Path
} else {
    foreach ($line in [System.IO.File]::ReadLines($EnvironmentFile)) {
        if ([string]::IsNullOrWhiteSpace($line) -or $line.TrimStart().StartsWith('#')) { continue }
        $separator = $line.IndexOf('=')
        if ($separator -le 0) { throw 'Invalid ASEC environment file entry.' }
        $name = $line.Substring(0, $separator).Trim()
        $value = $line.Substring($separator + 1)
        if ($name -notmatch '^[A-Z][A-Z0-9_]*$') { throw 'Invalid ASEC environment variable name.' }
        [Environment]::SetEnvironmentVariable($name, $value, 'Process')
    }
}

Push-Location -LiteralPath $InstallDirectory
try {
    $backendArgs = if ($Profile) { @('--profile', $Profile, $Command) } else { @($Command) }
    & "$InstallDirectory\.venv\Scripts\python.exe" -m backend @backendArgs
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
