<#
  Sets up portal access on Vercel, then redeploys production:

    ADMIN_PASSWORD   - required. Admins add/edit Salesforce orgs and write
                       tests in the browser (Settings, Test cases > New test).
    PORTAL_PASSWORD  - optional. When set, everyone must sign in to view the
                       portal and run tests. Press Enter to skip.
    SETTINGS_KEY     - encryption key for org secrets stored in the database.
                       Generated randomly, only if it does not exist yet
                       (changing it would make saved secrets unreadable).

  Run:
    powershell -ExecutionPolicy Bypass -File scripts\set-admin-password.ps1

  Passwords are typed hidden and stored on Vercel as Sensitive variables.
  Nothing secret is printed.
#>

param(
    [string]$Scope = "prolifics-si-team",
    [string]$Project = "salesforce-automation",
    [switch]$NoDeploy
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "vercel-helpers.ps1")

function Read-Secret([string]$Prompt) {
    $secure = Read-Host -Prompt $Prompt -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}

$admin = Read-Secret "Admin password (min 10 characters)"
if ($admin.Length -lt 10) { throw "Admin password must be at least 10 characters" }
$confirm = Read-Secret "Repeat admin password"
if ($admin -ne $confirm) { throw "Passwords do not match" }

$portal = Read-Secret "Portal password for everyone (optional, Enter to skip)"
if ($portal -and $portal -eq $admin) { throw "Use a different password for everyone than for admins" }

Push-Location $root
try {
    $existing = Get-VercelEnvNames $Project $Scope

    Set-VercelVar "ADMIN_PASSWORD" $admin $Project $Scope
    if ($portal) { Set-VercelVar "PORTAL_PASSWORD" $portal $Project $Scope }

    if ($existing -contains "SETTINGS_KEY") {
        Write-Host "SETTINGS_KEY already exists; keeping it."
    }
    else {
        $bytes = New-Object byte[] 32
        [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        Set-VercelVar "SETTINGS_KEY" ([Convert]::ToBase64String($bytes)) $Project $Scope
    }

    Write-Host "Done."
    if (-not $NoDeploy) { Invoke-VercelDeploy $Project $Scope }
}
finally {
    $admin = $null; $confirm = $null; $portal = $null
    Pop-Location
}
