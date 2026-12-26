param(
    [string]$Workspace = "examples/star_lamp",
    [string]$BaseUrl = "https://api.deepseek.com",
    [string]$Model = "deepseek-flash",
    [int]$Port = 60735
)

$projectRoot = Split-Path -Parent $PSScriptRoot
$launcher = Join-Path $PSScriptRoot 'sca-local.ps1'
$workspacePath = if ([System.IO.Path]::IsPathRooted($Workspace)) { $Workspace } else { Join-Path $projectRoot $Workspace }
& $launcher doctor --base $BaseUrl --model $Model
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $launcher edit $workspacePath --openai-base $BaseUrl --model $Model --port $Port --no-browser
exit $LASTEXITCODE
