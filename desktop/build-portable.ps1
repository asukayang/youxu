param([string]$FrontendDirectory='dist-stream-preview')
$ErrorActionPreference='Stop'
$client=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../apps/client'))
$crate=Join-Path $client 'src-tauri'
$frontend=[IO.Path]::GetFullPath((Join-Path $client $FrontendDirectory))
if (-not $frontend.StartsWith($client+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) {throw 'Frontend must stay inside the workspace.'}
if (-not (Test-Path -LiteralPath (Join-Path $frontend 'index.html'))) {throw 'Build the frontend first.'}
$config=Get-Content -LiteralPath (Join-Path $crate 'tauri.conf.json') -Raw -Encoding utf8 | ConvertFrom-Json
$oldConfig=$env:TAURI_CONFIG
try {
    $env:TAURI_CONFIG=@{build=@{frontendDist='../'+$FrontendDirectory}} | ConvertTo-Json -Compress -Depth 3
    Push-Location $crate
    try { & cargo build --release --locked --offline --features custom-protocol; if($LASTEXITCODE -ne 0){throw 'Portable build failed.'} } finally {Pop-Location}
} finally {$env:TAURI_CONFIG=$oldConfig}
$stage=Join-Path $PSScriptRoot ('package-work/portable-'+$config.version)
$release=Join-Path $PSScriptRoot 'release'
New-Item -ItemType Directory -Force -Path $stage,$release | Out-Null
Copy-Item -LiteralPath (Join-Path $crate 'target/release/youxu-desktop.exe') -Destination (Join-Path $stage 'Youxu.exe') -Force
@'
Youxu 0.1.1 — Windows x64 portable build

1. Fully exit the older Youxu from its tray menu before starting this version.
2. Extract this ZIP, then run Youxu.exe. WebView2 Runtime is required.
3. The backend is separate and must run on http://127.0.0.1:18765 .
4. Settings > Diagnostics provides server and local logs. The login page can show local connection logs even when the backend is unavailable.
5. Existing Windows credentials and backend tasks are retained. The program does not create or replace backend data.

See the matching server package for the migration/deployment files. No passwords, API keys, user tasks, or logs are included in this ZIP.
'@ | Set-Content -LiteralPath (Join-Path $stage 'README.txt') -Encoding utf8
$zip=Join-Path $release ('Youxu_'+$config.version+'_windows-x64-portable.zip')
Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zip -Force
$hash=Get-FileHash -LiteralPath $zip -Algorithm SHA256
($hash.Hash+'  '+[IO.Path]::GetFileName($zip)) | Set-Content -LiteralPath ($zip+'.sha256') -Encoding ascii
Get-Item -LiteralPath $zip | Select-Object FullName,Length
