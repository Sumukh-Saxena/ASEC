[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
    [Parameter(Mandatory = $true)][string]$ServiceAccount,
    [PSCredential]$Credential,
    [string]$InstallDirectory = "$env:ProgramFiles\ASEC",
    [string]$EnvironmentFile = "$env:ProgramData\ASEC\asec.env",
    [string]$Profile,
    [string]$Runner = "$PSScriptRoot\Run-AsecProcess.ps1"
)

$ErrorActionPreference = 'Stop'
$deploymentFile = if ($Profile) { $Profile } else { $EnvironmentFile }
if (-not (Test-Path -LiteralPath $deploymentFile -PathType Leaf)) {
    throw "ASEC deployment configuration is missing: $deploymentFile"
}
$deploymentFile = (Resolve-Path -LiteralPath $deploymentFile).Path
$configurationArgument = if ($Profile) { '-Profile' } else { '-EnvironmentFile' }
if (-not (Test-Path -LiteralPath $Runner -PathType Leaf)) {
    throw "ASEC process runner is missing: $Runner"
}

$existing = @('ASEC-serve-api', 'ASEC-deliver') | Where-Object {
    Get-ScheduledTask -TaskName $_ -ErrorAction SilentlyContinue
}
if ($existing) {
    throw "An ASEC task already exists ($($existing -join ', ')); review existing tasks before registration."
}
if ($PSCmdlet.ShouldProcess('ASEC API and delivery', 'Register two startup tasks')) {
    if (-not $Credential) {
        $Credential = Get-Credential -UserName $ServiceAccount -Message 'Enter the dedicated ASEC service-account credential.'
    }
    if ($Credential.UserName -ne $ServiceAccount) {
        throw 'The credential account must match ServiceAccount.'
    }
    $principal = New-ScheduledTaskPrincipal -UserId $ServiceAccount -LogonType Password -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -StartWhenAvailable
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Credential.Password)
    try {
        $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
        foreach ($command in @('serve-api', 'deliver')) {
            $name = "ASEC-$command"
            $arguments = "-NoProfile -NonInteractive -File `"$Runner`" -Command $command -InstallDirectory `"$InstallDirectory`" $configurationArgument `"$deploymentFile`""
            $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments
            $task = New-ScheduledTask -Action $action -Trigger $trigger -Principal $principal -Settings $settings
            Register-ScheduledTask -TaskName $name -InputObject $task -User $ServiceAccount -Password $password | Out-Null
        }
    }
    finally {
        if ($bstr -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
        Remove-Variable password -ErrorAction SilentlyContinue
    }
}
