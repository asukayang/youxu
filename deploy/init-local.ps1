$ErrorActionPreference = 'Stop'
$file = Join-Path $PSScriptRoot '.env.local'
if (Test-Path -LiteralPath $file) { Write-Host 'Local configuration already exists; credentials were not rotated.'; return }
function New-Secret([switch]$UrlSafe) {
  $bytes = New-Object byte[] 32
  $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
  try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
  if ($UrlSafe) { return [Convert]::ToBase64String($bytes).Replace('+','-').Replace('/','_') }
  return [BitConverter]::ToString($bytes).Replace('-','').ToLowerInvariant()
}
$db = New-Secret
$content = "POSTGRES_PASSWORD=$db`nADMIN_PASSWORD=admin`nMODEL_ENCRYPTION_KEY=$(New-Secret -UrlSafe)`n"
$stream = [IO.File]::Open($file,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
try { $bytes = [Text.Encoding]::ASCII.GetBytes($content); $stream.Write($bytes,0,$bytes.Length) } finally { $stream.Dispose() }
Write-Host 'Created local environment. Do not share or commit it.'
