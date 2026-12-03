# Run on a trusted localhost with PLAYWRIGHT_MODULE and TEST_PASSWORD in process environment.
$ErrorActionPreference='Stop'
if(!$env:TEST_PASSWORD -or (Get-Process youxu-desktop -ErrorAction Ignore)){throw 'Set local test password and quit other app instances first'}
$listener=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,0);$listener.Start();$port=$listener.LocalEndpoint.Port;$listener.Stop()
$env:DESKTOP_TEST_PORT=$port
$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-address=127.0.0.1 --remote-debugging-port=$port"
$app=Start-Process (Resolve-Path "$PSScriptRoot/../apps/client/src-tauri/target/release/youxu-desktop.exe") -PassThru
try {
    $env:DESKTOP_TEST_PID=$app.Id
    for($i=0;$i -lt 100;$i++){try{$p=Invoke-RestMethod "http://127.0.0.1:$port/json/list" -TimeoutSec 2;if($p.url -match '^https?://tauri\.localhost/'){break}}catch{};Start-Sleep -Milliseconds 200}
    node "$PSScriptRoot/smoke-sync.mjs"; if($LASTEXITCODE){throw 'Native integration test failed'}
}finally{if(!$app.HasExited){$app.Kill();$app.WaitForExit()};Remove-Item Env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS,Env:DESKTOP_TEST_PID,Env:DESKTOP_TEST_PORT -ErrorAction Ignore}
