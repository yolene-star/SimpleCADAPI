param(
    [string]$Workspace = "examples/star_lamp",
    [string]$BaseUrl = "https://api.deepseek.com",
    [string]$Model = "deepseek-flash",
    [int]$Port = 60735
)

$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot ".venv/Scripts/python.exe"
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw "Project Python environment not found: $pythonPath"
}
$workspacePath = if ([System.IO.Path]::IsPathRooted($Workspace)) { $Workspace } else { Join-Path $projectRoot $Workspace }
$previousPythonPath = $env:PYTHONPATH
try {
    $env:PYTHONPATH = Join-Path $projectRoot "src"
    if ($previousPythonPath) { $env:PYTHONPATH += [System.IO.Path]::PathSeparator + $previousPythonPath }
    & $pythonPath -m simplecadapi.cli edit $workspacePath --openai-base $BaseUrl --model $Model --port $Port --no-browser
} finally {
    $env:PYTHONPATH = $previousPythonPath
}
