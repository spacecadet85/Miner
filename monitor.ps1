param([int[]]$Cpus,[switch]$Native,[ValidateSet("asm","pair","opt","2","3","4","schedule")][string]$Build="opt",[switch]$Rounds,[int]$Runs=1, [int]$Workers=24,[string]$LogDir=$PSScriptRoot)
$ErrorActionPreference='Stop'
if($Workers -lt 1 -or $Workers -gt 24 -or $Runs -lt 1){throw 'Invalid run or worker count'}
if($Cpus -and ($Rounds -or $Cpus.Count -ne $Workers)){throw "Provide one CPU per mining worker"}
$key=Get-Item 'HKCU:\Software\FinalWire\AIDA64\SensorValues'
$platform=if($Native){"windows"}else{"wsl"}
$log=Join-Path $LogDir ("thermal-$platform-$Build-"+(Get-Date -Format yyyyMMdd-HHmmss)+".csv")
function Sample($run) {
    $perf=Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -Filter "Name='_Total'"
    $row=[ordered]@{Time=(Get-Date).ToString('o');Run=$run}
    foreach($id in 'TCPUDIO','TCCD1','TCCD2','FCPU','PCPUPKG'){
        $row[$id]=$key.GetValue("Value.$id")
    }
    $row.LimitPercent=$perf.PercentPerformanceLimit
    $row.LimitFlags=$perf.PerformanceLimitFlags
    $row.PerformancePercent=$perf.PercentProcessorPerformance
    [pscustomobject]$row | Export-Csv $log -Append -NoTypeInformation
    foreach($id in 'TCPUDIO','TCCD1','TCCD2'){
        if($row[$id] -notmatch '^\d+(\.\d+)?$' -or [double]$row[$id] -ge 88){throw "Pause after current short batch: $id $($row[$id])"}
    }
}
Write-Host $log
Sample 0
for($run=1;$run -le $Runs;$run++){
    $output=Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetRandomFileName())
    $mode=if($Rounds){"rounds"}else{$Cpus -join ","}
    $exe="wsl.exe"
    $arguments="-d Ubuntu -- /tmp/miner-$Build $Workers $mode"
    if($Native){
        $exe=Join-Path $env:TEMP "miner-$Build.exe"
        $arguments="$Workers $mode"
    }
    $proc=Start-Process $exe -ArgumentList $arguments -WindowStyle Hidden -RedirectStandardOutput $output -PassThru
    try {
        do {Sample $run} while(!$proc.WaitForExit(350))
    } finally {
        $proc.WaitForExit()
        Get-Content $output | ForEach-Object { "Batch $run $_" } | Tee-Object -FilePath ($log + ".txt") -Append
        Remove-Item -LiteralPath $output
    }
    if($proc.ExitCode -ne 0){throw 'Benchmark failed'}
}
Import-Csv $log | Select Time,TCPUDIO,TCCD1,TCCD2,PCPUPKG,LimitPercent,LimitFlags | Format-Table