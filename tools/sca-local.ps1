# Run the checkout with its own editor bundle and Windows native extension.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$bin = Join-Path $root '.venv\Scripts'
$python = Join-Path $bin 'python.exe'
$native = Join-Path $root 'src\simplecadapi\_cpp'
if (!(Test-Path $python)) { throw 'Create .venv first. See docs/design-history.zh-CN.md' }
if (!(Get-ChildItem $native -Filter '_native*.pyd')) {
    $wheel = Join-Path $root '.venv\Lib\site-packages'
    $version = & $python -I -c "import importlib.metadata as m; print(m.version('simplecadapi'))"
    if ($version -ne '2.3.0.post1' -or !(Test-Path "$wheel\simplecadapi\_cpp\_native*.pyd")) {
        throw 'Install the matching SimpleCADAPI Windows wheel or build the native extension first.'
    }
    foreach ($file in Get-ChildItem "$wheel\simplecadapi.libs\msvcp*.dll", "$wheel\simplecadapi\_cpp\_native*.pyd") {
        $target = Join-Path $native $file.Name
        if (!(Test-Path $target)) { Copy-Item -LiteralPath $file.FullName -Destination $target }
    }
}
$oldPath = $env:Path
$oldPython = $env:PYTHONPATH
try {
    $env:Path = "$bin;$oldPath"
    $env:PYTHONPATH = Join-Path $root 'src'
    if ($args.Count -gt 0 -and $args[0] -eq 'doctor') {
        $options = @($args | Select-Object -Skip 1)
        & $python (Join-Path $PSScriptRoot 'check_local.py') @options
    } else {
        & $python -m simplecadapi.cli @args
    }
    $status = $LASTEXITCODE
} finally {
    $env:Path = $oldPath
    $env:PYTHONPATH = $oldPython
}
exit $status
