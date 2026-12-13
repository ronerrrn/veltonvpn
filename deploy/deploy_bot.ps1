# ═══════════════════════════════════════════════════════════════
#  VelTon VPN — Windows Deploy Script (PowerShell)
# ═══════════════════════════════════════════════════════════════
param(
    [string]$Server = $(if ($env:DEPLOY_SERVER) { $env:DEPLOY_SERVER } else { "user@your-server-ip" }),
    [string]$Port = $(if ($env:DEPLOY_PORT) { $env:DEPLOY_PORT } else { "22" })
)

$ProjectDir = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectDir

python "$ProjectDir\deploy.py" $Server $Port
