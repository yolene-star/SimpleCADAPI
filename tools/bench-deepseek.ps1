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
    Write-Host 'SimpleCAD #18 | DeepSeek | five-turn live benchmark'
    Write-Host 'API key input is hidden. Press Ctrl+C to cancel. This run uses your API credits.'
    & $python $bench --live --isolated --base https://api.deepseek.com --model deepseek-flash --out $out
    $status = $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $previousPath
    $env:SCA_AGENT_EXECUTION = $previousMode
}
exit $status
