$ErrorActionPreference='Stop'
# Never print connection settings. This convenience runner only targets the isolated local test database.
$entry=Get-Content -Encoding utf8 "$PSScriptRoot/../deploy/.env.local" | Where-Object { $_ -like 'POSTGRES_PASSWORD=*' } | Select-Object -First 1
if (-not $entry) { throw 'Local test database configuration unavailable' }
$env:TEST_DATABASE_URL='postgresql+psycopg://youxu:'+ [uri]::EscapeDataString($entry.Substring(18)) +'@127.0.0.1:18766/youxu_test'
Push-Location $PSScriptRoot
try { & ./.venv/Scripts/python.exe -m pytest -q --tb=short @args; exit $LASTEXITCODE } finally { Pop-Location }
