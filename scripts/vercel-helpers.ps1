# Shared helpers for the scripts in this folder.
#
# Windows PowerShell 5.1 turns anything a native program writes to stderr
# into an error record; with $ErrorActionPreference = "Stop" the Vercel CLI's
# normal banner ("Vercel CLI 66.x") would abort the script. Run it with
# errors relaxed and judge success by the exit code instead.

function Invoke-Vercel {
    param(
        [Parameter(Mandatory)][string[]]$VercelArgs,
        [switch]$Quiet  # capture stdout, hide stderr (also keeps values off screen)
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $output = $null
    try {
        if ($Quiet) {
            $output = & vercel @VercelArgs 2>$null
        }
        else {
            & vercel @VercelArgs 2>&1 | ForEach-Object { Write-Host "$_" }
        }
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previous
    }
    if ($code -ne 0) {
        # Only the sub-command is named: arguments may contain secret values.
        throw "vercel $($VercelArgs[0]) $($VercelArgs[1]) failed (exit code $code)"
    }
    return ($output -join "`n")
}

function Get-VercelEnvNames([string]$Project, [string]$Scope) {
    $json = Invoke-Vercel -Quiet -VercelArgs @("env", "ls", "--json", "--project", $Project, "--scope", $Scope)
    $data = $json | ConvertFrom-Json
    $list = if ($data.envs) { $data.envs } else { $data }
    return @($list | ForEach-Object { $_.key } | Sort-Object -Unique)
}

function Set-VercelVar([string]$Name, [string]$Value, [string]$Project, [string]$Scope) {
    Write-Host "Setting $Name on Vercel..."
    Invoke-Vercel -Quiet -VercelArgs @(
        "env", "add", $Name, "--environment", "production,preview", "--value", $Value,
        "--sensitive", "--force", "--yes", "--project", $Project, "--scope", $Scope
    ) | Out-Null
}

function Invoke-VercelDeploy([string]$Project, [string]$Scope) {
    # Rebuild the live deployment (the code from GitHub) so new values take
    # effect; never upload this folder, so the site keeps matching GitHub.
    Write-Host "Redeploying production so the new values take effect..."
    Invoke-Vercel -VercelArgs @(
        "redeploy", "salesforce-automation-omega.vercel.app", "--environment", "production", "--scope", $Scope
    ) | Out-Null
}
