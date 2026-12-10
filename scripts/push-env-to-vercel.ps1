<#
  Copies the Salesforce settings from your local .env file into the
  Vercel project's environment variables, then redeploys production.

  Run from anywhere:
    powershell -ExecutionPolicy Bypass -File scripts\push-env-to-vercel.ps1

  Values are stored on Vercel as Sensitive (write-only) variables for the
  Production and Preview environments. Nothing is printed to the console.
#>

param(
    [string]$Scope = "prolifics-si-team",
    [string]$Project = "salesforce-automation",
    [switch]$NoDeploy
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root ".env"

if (-not (Test-Path $envFile)) {
    throw "No .env file found at $envFile"
}

$keys = @("SF_CLIENT_ID", "SF_CLIENT_SECRET", "SF_LOGIN_URL", "SF_API_VERSION", "SF_USERNAME")

$values = @{}
foreach ($line in Get-Content $envFile) {
    if ($line -match '^\s*#' -or $line -notmatch '=') { continue }
    $name, $value = $line -split '=', 2
    $name = $name.Trim()
    $value = $value.Trim().Trim('"').Trim("'")
    if ($keys -contains $name -and $value) { $values[$name] = $value }
}

foreach ($required in @("SF_CLIENT_ID", "SF_CLIENT_SECRET")) {
    if (-not $values.ContainsKey($required)) {
        throw "$required is missing or empty in .env"
    }
}

Push-Location $root
try {
    foreach ($name in $values.Keys) {
        Write-Host "Setting $name on Vercel..."
        & vercel env add $name --environment "production,preview" --value $values[$name] `
            --sensitive --force --yes --project $Project --scope $Scope *> $null
        if ($LASTEXITCODE -ne 0) { throw "Failed to set $name" }
    }

    Write-Host "Done: $($values.Count) variable(s) set."

    if (-not $NoDeploy) {
        Write-Host "Redeploying production so the new values take effect..."
        & vercel deploy --prod --yes --project $Project --scope $Scope
    }
}
finally {
    Pop-Location
}
