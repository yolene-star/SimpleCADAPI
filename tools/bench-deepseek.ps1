param([switch]$Suite, [switch]$Repair)
if ($Suite -and $Repair) { throw "Choose one benchmark." }
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$previousPath = $env:PYTHONPATH
$previousMode = $env:SCA_AGENT_EXECUTION
try {
    $env:PYTHONPATH = Join-Path $root 'src'
    $env:SCA_AGENT_EXECUTION = 'docker'
    $python = Join-Path $root '.venv/Scripts/python.exe'
    $bench = Join-Path $root 'tools/bench_flange.py'
    $out = Join-Path $root '.tools/rubric26/live18'
    & docker image inspect sca-agent-worker:local --format '{{.Id}}' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Build the worker with tools/model-worker/build.py first.' }
    if ($Repair) {
        $bench = Join-Path $root 'tools/bench_repair.py'
        $out = Join-Path $root '.tools/rubric26/live14'
        Write-Host 'SimpleCAD #14 + #18 | DeepSeek | four-bar repair and five-turn flange'
    } elseif ($Suite) {
        $bench = Join-Path $root 'tools/bench_suite.py'
        $out = Join-Path $root '.tools/rubric26/live21'
        Write-Host 'SimpleCAD #21 | DeepSeek | plate, assembly, five-turn flange'
    } else {
        Write-Host 'SimpleCAD #18 | DeepSeek | five-turn live benchmark'
    }
    Write-Host 'Using the saved Windows credential if available, otherwise prompting privately. This run uses API credits. Ctrl+C cancels.'
    & $python $bench --live --isolated --base https://api.deepseek.com --model deepseek-flash --out $out
    $status = $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $previousPath
    $env:SCA_AGENT_EXECUTION = $previousMode
}
exit $status
