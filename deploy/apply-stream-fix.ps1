param([switch]$UsePreparedFrontend, [string]$EnvironmentFile = "$PSScriptRoot/.env.local")
# Run from a normal PowerShell session with access to the local Docker engine.
# Backs up the business database before migration; never drops volumes or tasks.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$composeArgs = @('compose','--env-file',$EnvironmentFile,'-f',"$PSScriptRoot/compose.yml")
function Invoke-Compose {
    & docker @composeArgs @args
    if ($LASTEXITCODE -ne 0) { throw 'Local Docker operation failed; no later deployment step was executed.' }
}

& docker info --format '{{.ServerVersion}}'
if ($LASTEXITCODE -ne 0) { throw 'Cannot access the local Docker engine. Existing frontend files were not changed.' }

if (-not $UsePreparedFrontend) {
  Push-Location "$projectRoot/apps/client"
  try {
    & npm test
    if ($LASTEXITCODE -ne 0) { throw 'Client tests failed.' }
    & npm run build -- --outDir dist-stream-preview
    if ($LASTEXITCODE -ne 0) { throw 'Client build failed.' }
  } finally { Pop-Location }
} elseif (-not (Test-Path -LiteralPath "$projectRoot/apps/client/dist-stream-preview/index.html")) {
  throw 'Prepared frontend is missing.'
}

Invoke-Compose build migrate
$backupDir = Join-Path $PSScriptRoot 'backups'
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
$backupName = 'before-chat-stream-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.dump'
Invoke-Compose exec -T db pg_dump -U youxu -Fc -f "/tmp/$backupName" youxu
Invoke-Compose cp "db:/tmp/$backupName" (Join-Path $backupDir $backupName)
if ((Get-Item -LiteralPath (Join-Path $backupDir $backupName)).Length -le 0) { throw 'Database backup is empty.' }

Invoke-Compose run --rm --no-deps migrate
Invoke-Compose up -d --no-deps --force-recreate api worker
Invoke-Compose run --rm --no-deps web nginx -t
$ready = $false
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    try {
        & docker @composeArgs exec -T api python -c "import json,urllib.request,sys;sys.exit(0 if json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/health/ready',timeout=3)).get('ok') else 1)" 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    } catch { }
    Start-Sleep -Seconds 1
}
if (-not $ready) { throw 'Updated backend is not ready; existing frontend files were preserved.' }

# Copy hashed assets first, index last. Keep old assets so open browser tabs keep working.
$staged = Join-Path $projectRoot 'apps/client/dist-stream-preview'
$published = Join-Path $projectRoot 'apps/client/dist'
New-Item -ItemType Directory -Path $published -Force | Out-Null
Get-ChildItem -LiteralPath $staged | Where-Object Name -ne 'index.html' | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $published -Recurse -Force
}
Copy-Item -LiteralPath (Join-Path $staged 'index.html') -Destination (Join-Path $published 'index.html') -Force
Invoke-Compose up -d --no-deps --force-recreate web
Write-Output 'Stream frontend and backend deployed. Refresh http://127.0.0.1:18765/ .'
Write-Output ('Database backup: ' + (Join-Path $backupDir $backupName))
