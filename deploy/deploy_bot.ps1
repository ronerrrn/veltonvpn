# ═══════════════════════════════════════════════════════════════
#  VelTon VPN — Windows Deploy Script (PowerShell)
# ═══════════════════════════════════════════════════════════════
param(
    [string]$Server = "root@your-server-ip",
    [string]$Port = "48192"
)

$ProjectDir = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectDir

python "$ProjectDir\deploy.py" $Server $Port
