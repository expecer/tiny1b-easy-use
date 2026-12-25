# Exclusive readback or combined preview. Never run beside a UVC preview.
# Sharing the camera may make it visible to other hosts until disconnected.
# No WSL, --force, firewall change, or persistent policy.
[CmdletBinding()]
param([switch]$TemporaryShare, [ValidateSet('read','stream','session')][string]$Mode='read')
$ErrorActionPreference = 'Stop'
$usb = 'C:\Program Files\usbipd-win\usbipd.exe'
$project = Split-Path -Parent $PSScriptRoot
$python = Join-Path $project '.venv\Scripts\python.exe'
$client = Join-Path $project 'windows_readback.py'
if ($Mode -eq 'stream') { $client = Join-Path $project 'coexist_probe.py' }
function Get-TinyTarget {
    $devices = (& $usb state | ConvertFrom-Json).Devices
    if ($LASTEXITCODE -ne 0) { throw 'usbipd state failed' }
    $targets = @($devices | Where-Object { $_.InstanceId -like 'USB\VID_0BDA&PID_3901\*' })
    if ($targets.Count -ne 1 -or !$targets[0].BusId) { throw 'Expected one connected Tiny1-B' }
    $targets[0]
}
$device = Get-TinyTarget
if ($device.PersistedGuid -or $device.ClientIPAddress -or $device.IsForced) {
    throw 'Device already bound. Leaving it untouched.'
}
if (!$TemporaryShare) {
    Write-Output "Tiny1-B at $($device.BusId), unshared. -TemporaryShare enables temporary USB/IP sharing for this test."
    return
}
if ($Mode -ne 'session' -and (!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath $client))) { throw 'Missing client or Python' }
if (Get-Process -Name ffmpeg,Hotimage -ErrorAction SilentlyContinue) { throw 'Close active camera clients first' }
$created = $false
$lock = [Threading.Mutex]::new($false,'Local\Tiny1B_0BDA_3901_stream_or_control',[ref]$created)
if (!$created) { $lock.Dispose(); throw 'Camera in use by workbench' }
$signal = $null
$worker = $null
try {
    $token = [guid]::NewGuid().ToString('N')
    $signal = [Threading.EventWaitHandle]::new($false,'ManualReset',"Local\TinyRead_$token")
    # Only the fixed, target-specific bind and cleanup run elevated. The
    # privileged helper never executes project files or accepts device commands.
    $admin = @'
$usb = 'C:\Program Files\usbipd-win\usbipd.exe'
$signal = [Threading.EventWaitHandle]::OpenExisting('Local\TinyRead_TOKEN')
$devices = (& $usb state | ConvertFrom-Json).Devices
$d = @($devices | Where-Object { $_.InstanceId -like 'USB\VID_0BDA&PID_3901\*' })
if ($d.Count -ne 1 -or !$d[0].BusId -or $d[0].PersistedGuid -or $d[0].ClientIPAddress -or $d[0].IsForced) {exit 21}
& $usb bind --hardware-id 0bda:3901
if ($LASTEXITCODE) {exit 22}
try {
    $owner = Get-Process -Id OWNERPID -ErrorAction Stop
    $deadline = (Get-Date).AddSeconds(45)
    while (!$signal.WaitOne(1000) -and !$owner.HasExited) {
        if (SESSIONFLAG -eq 0 -and (Get-Date) -ge $deadline) { break }
    }
} finally {
    & $usb unbind --hardware-id 0bda:3901
}
exit $LASTEXITCODE
'@
    $live = if ($Mode -eq 'session') { '1' } else { '0' }
    $command = '"' + $admin.Replace('TOKEN',$token).Replace('OWNERPID',[string]$PID).Replace('SESSIONFLAG',$live) + '"'
    $worker = Start-Process -FilePath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Verb RunAs -WindowStyle Hidden -PassThru -ArgumentList @('-NoProfile','-NonInteractive','-Command',$command)
    for ($i=0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 200
        $bound = Get-TinyTarget
        if ($bound.PersistedGuid -or $worker.HasExited) { break }
    }
    if (!$bound.PersistedGuid -or $bound.BusId -ne $device.BusId -or $bound.InstanceId -ne $device.InstanceId -or $bound.ClientIPAddress) {
        throw "Temporary bind failed or target changed. Helper exit $($worker.ExitCode)"
    }
    if ($Mode -eq 'session') {
        [Console]::WriteLine("READY " + $device.BusId)
        [Console]::Out.Flush()
        $null = [Console]::ReadLine()
    } else {
        & $python $client $device.BusId $Mode
        if ($LASTEXITCODE) { throw "Readback failed ($LASTEXITCODE)" }
    }
} finally {
    try {
        if ($signal) { $null = $signal.Set() }
        if ($worker) {
            if (!$worker.WaitForExit(40000) -or $worker.ExitCode -ne 0) {
                throw "Check usbipd state. Helper exit $($worker.ExitCode)"
            }
            for ($i=0; $i -lt 32; $i++) {
                try { $after = Get-TinyTarget; break } catch {
                    if ($i -eq 31) { throw }
                    Start-Sleep -Milliseconds 400
                }
            }
            if ($after.PersistedGuid -or $after.ClientIPAddress -or $after.IsForced) {
                throw 'Cleanup not confirmed. Check usbipd state.'
            }
            Write-Output 'USB/IP cleanup verified: not shared.'
        }
    } finally {
        if ($signal) { $signal.Dispose() }
        $lock.Dispose()
    }
}
