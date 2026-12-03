# Non-destructive restore drill. Leaves source DB and persistent local backups untouched.
$ErrorActionPreference='Stop'
$c=@('compose','--env-file',(Join-Path $PSScriptRoot '.env.local'),'-f',(Join-Path $PSScriptRoot 'compose.yml'),'exec','-T','db')
$id=[guid]::NewGuid().ToString('N'); $probe="youxu_restore_$id"; $dump="/tmp/youxu_$id.dump"
function Invoke-DbTool { & docker @c @args; if ($LASTEXITCODE -ne 0) { throw "Database utility failed: $($args[0])" } }
Invoke-DbTool pg_dump -U youxu -Fc -f $dump youxu
try {
  Invoke-DbTool createdb -U youxu $probe
  try {
    Invoke-DbTool pg_restore -U youxu -d $probe --single-transaction --exit-on-error $dump
    Invoke-DbTool psql -U youxu -d $probe -v ON_ERROR_STOP=1 -Atc 'SELECT version_num FROM alembic_version'
  } finally { if($probe -cmatch '^youxu_restore_[a-f0-9]{32}$'){Invoke-DbTool dropdb -U youxu $probe} }
} finally { if($dump -cmatch '^/tmp/youxu_[a-f0-9]{32}\.dump$'){Invoke-DbTool rm -- $dump} }
