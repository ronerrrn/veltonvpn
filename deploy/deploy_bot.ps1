param(
    [string]$Server,
    [string]$Port,
    [string]$Jump,
    [string]$Key,
    [string]$JumpKey,
    [string]$JumpPort,
    [switch]$Check
)

& {
    $options = @()
    if ($Server) { $options += $Server }
    if ($Port) { $options += '--port', $Port }
    if ($Jump) { $options += '--jump', $Jump }
    if ($Key) { $options += '--key', $Key }
    if ($JumpKey) { $options += '--jump-key', $JumpKey }
    if ($JumpPort) { $options += '--jump-port', $JumpPort }
    if ($Check) { $options += '--check' }
    python "$PSScriptRoot\..\deploy.py" @options
}
exit $LASTEXITCODE
