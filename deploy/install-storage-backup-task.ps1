param(
    [Parameter(Mandatory=$true)][string]$ProjectRoot,
    [string]$SourceRoot = $ProjectRoot,
    [string]$Destination = (Join-Path ([Environment]::GetFolderPath('UserProfile')) 'Runr Backups\databases')
)
$ErrorActionPreference = 'Stop'
$pythonPath = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$version = & $pythonPath --version
if ($version -ne 'Python 3.12.7') { throw 'The project Python 3.12.7 is required.' }
$opsRoot = Join-Path $env:LOCALAPPDATA 'Runr\ops'
New-Item -ItemType Directory -Force -Path $opsRoot,$Destination | Out-Null
$scriptPath = Join-Path $opsRoot 'pull_vps_backups.py'
Copy-Item -LiteralPath (Join-Path $SourceRoot 'scripts\pull_vps_backups.py') -Destination $scriptPath -Force
function Quote-TaskLiteral([string]$value) { return "'" + $value.Replace("'", "''") + "'" }
$arguments = '"' + $scriptPath + '" --destination "' + $Destination + '"'
$runner = '$backupProcess = Start-Process -FilePath ' + (Quote-TaskLiteral $pythonPath) +
    ' -ArgumentList ' + (Quote-TaskLiteral $arguments) +
    ' -WindowStyle Hidden -Wait -PassThru -RedirectStandardOutput ' +
    (Quote-TaskLiteral (Join-Path $opsRoot 'backup-latest.log')) +
    ' -RedirectStandardError ' + (Quote-TaskLiteral (Join-Path $opsRoot 'backup-latest.error.log')) +
    '; exit $backupProcess.ExitCode'
# Encode authored PowerShell solely to preserve Windows paths/quotes in the
# scheduler's command-line field. No credentials are embedded in the task.
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($runner))
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -EncodedCommand $encoded"
# The host uses W. Europe Standard Time (Europe/Berlin). StartWhenAvailable catches
# up after sleep; an interactive user session supplies the existing SSH identity.
$trigger = New-ScheduledTaskTrigger -Daily -At '06:30'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -Hidden -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'Runr Verified Offsite Backups' -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Select-Object TaskName,State
