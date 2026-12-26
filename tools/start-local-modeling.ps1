param(
    [string]$Workspace = "examples/star_lamp",
    [string]$BaseUrl = "https://api.deepseek.com",
    [string]$Model = "deepseek-flash",
    [int]$Port = 60735,
    [switch]$Isolated
)

$projectRoot = Split-Path -Parent $PSScriptRoot
$launcher = Join-Path $PSScriptRoot 'sca-local.ps1'
$workspacePath = if ([System.IO.Path]::IsPathRooted($Workspace)) { $Workspace } else { Join-Path $projectRoot $Workspace }
& $launcher doctor --base $BaseUrl --model $Model
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$previousMode = $env:SCA_AGENT_EXECUTION
try {
    if ($Isolated) {
        & docker image inspect sca-agent-worker:local --format '{{.Id}}' | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Build the worker first with .venv/Scripts/python.exe tools/model-worker/build.py" }
        $env:SCA_AGENT_EXECUTION = 'docker'
    }
    & $launcher edit $workspacePath --openai-base $BaseUrl --model $Model --port $Port --no-browser
    $status = $LASTEXITCODE
} finally {
    $env:SCA_AGENT_EXECUTION = $previousMode
}
exit $status
