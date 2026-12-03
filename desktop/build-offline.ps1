param([string]$FrontendDirectory = 'dist-stream-preview',
      [string]$NsisDirectory = (Join-Path $env:LOCALAPPDATA 'tauri/NSIS'))
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$client = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../apps/client'))
$crate = Join-Path $client 'src-tauri'
$config = Get-Content -LiteralPath (Join-Path $crate 'tauri.conf.json') -Raw -Encoding utf8 | ConvertFrom-Json
$frontend = [IO.Path]::GetFullPath((Join-Path $client $FrontendDirectory))
if (-not $frontend.StartsWith($client + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw 'Frontend directory must stay inside this client workspace.' }
if (-not (Test-Path -LiteralPath (Join-Path $frontend 'index.html'))) { throw 'Build the staged frontend before packaging.' }
$template = Join-Path $crate 'target/release/nsis/x64'
if (-not (Test-Path -LiteralPath (Join-Path $template 'installer.nsi'))) { throw 'Cached Tauri-generated NSIS template is missing; use the regular Tauri build.' }
$compiler = Join-Path $NsisDirectory 'Bin/makensis.exe'
if (-not (Test-Path -LiteralPath $compiler)) { throw 'The installed NSIS compiler is missing.' }

$oldConfig = $env:TAURI_CONFIG
try {
    $env:TAURI_CONFIG = @{ build = @{ frontendDist = '../' + $FrontendDirectory } } | ConvertTo-Json -Depth 3 -Compress
    Push-Location $crate
    try {
        & cargo build --release --locked --offline --features custom-protocol
        if ($LASTEXITCODE -ne 0) { throw 'Offline desktop build failed.' }
    } finally { Pop-Location }
} finally { $env:TAURI_CONFIG = $oldConfig }

$stage = Join-Path $PSScriptRoot ('package-work/' + $config.version)
New-Item -ItemType Directory -Path $stage -Force | Out-Null
foreach ($file in @('installer.nsi','English.nsh','SimpChinese.nsh','utils.nsh','FileAssociation.nsh')) {
    Copy-Item -LiteralPath (Join-Path $template $file) -Destination $stage -Force
}
$executable = Get-Item -LiteralPath (Join-Path $crate 'target/release/youxu-desktop.exe')
$release = New-Item -ItemType Directory -Path (Join-Path $PSScriptRoot 'release') -Force
$output = Join-Path $release.FullName ('Youxu_' + $config.version + '_x64-setup.exe')
$source = Get-Content -LiteralPath (Join-Path $stage 'installer.nsi') -Encoding utf8
if (-not ($source | Where-Object { $_ -eq ('!define BUNDLEID "' + $config.identifier + '"') })) { throw 'Cached installer template belongs to another application.' }
$source = $source | ForEach-Object {
    if ($_ -match '^!define VERSION "') { '!define VERSION "' + $config.version + '"' }
    elseif ($_ -match '^!define VERSIONWITHBUILD "') { '!define VERSIONWITHBUILD "' + $config.version + '.0"' }
    elseif ($_ -match '^!define MAINBINARYSRCPATH "') { '!define MAINBINARYSRCPATH "' + $executable.FullName + '"' }
    elseif ($_ -match '^!define OUTFILE "') { '!define OUTFILE "' + $output + '"' }
    elseif ($_ -match '^!define ESTIMATEDSIZE "') { '!define ESTIMATEDSIZE "' + [Math]::Ceiling($executable.Length/1024) + '"' }
    else { $_ }
}
$source | Set-Content -LiteralPath (Join-Path $stage 'installer.nsi') -Encoding utf8
Push-Location $stage
try {
    & $compiler '/V2' '/INPUTCHARSET' 'UTF8' 'installer.nsi'
    if ($LASTEXITCODE -ne 0) { throw 'Offline NSIS packaging failed.' }
} finally { Pop-Location }
$hash = Get-FileHash -LiteralPath $output -Algorithm SHA256
($hash.Hash + '  ' + [IO.Path]::GetFileName($output)) | Set-Content -LiteralPath ($output + '.sha256') -Encoding ascii
Get-Item -LiteralPath $output | Select-Object FullName,Length
