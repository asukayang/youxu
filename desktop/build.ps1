param([switch]$Offline)
# Requires PowerShell 7, Node/npm, Rust MSVC and Visual Studio C++ tools.
if ($Offline) { & "$PSScriptRoot/build-offline.ps1"; exit $LASTEXITCODE }
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$client = Join-Path $PSScriptRoot '../apps/client'
if (!(Test-Path "$client/dist/index.html")) { throw 'Build the shared client first (apps/client/dist/index.html is missing).' }
Push-Location "$client/src-tauri"
try {
    $env:CARGO_TARGET_DIR = Join-Path (Get-Location) 'target'
    npm exec --yes --package=@tauri-apps/cli@2.12.6 -- tauri build --bundles nsis -- --locked
    if ($LASTEXITCODE -ne 0) { throw "Tauri build failed: $LASTEXITCODE" }
    $config = Get-Content tauri.conf.json -Raw -Encoding utf8 | ConvertFrom-Json
    $setup = Get-Item "$env:CARGO_TARGET_DIR/release/bundle/nsis/$($config.productName)_$($config.version)_x64-setup.exe"
    $release = New-Item -Force -ItemType Directory "$PSScriptRoot/release"
    $published = Copy-Item $setup.FullName $release.FullName -Force -PassThru
    $hash = Get-FileHash $published.FullName -Algorithm SHA256
    "$($hash.Hash)  $($published.Name)" | Set-Content ("$($published.FullName).sha256") -Encoding ascii
    $hash
} finally { Pop-Location }
