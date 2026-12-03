# Run only with no other Youxu instance open. Does not install the application or log in.
param([string]$Exe = "$PSScriptRoot/../apps/client/src-tauri/target/release/youxu-desktop.exe")
$ErrorActionPreference='Stop'
if(Get-Process 'youxu-desktop' -ErrorAction Ignore){throw 'Quit the existing Youxu instance first.'}
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class YouxuSmokeWin {
 [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h,int m,IntPtr w,IntPtr l);
 [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern IntPtr FindWindow(IntPtr cls,string title);
}
'@
function Await-State([scriptblock]$Check,[string]$Failure){
    $stop=[DateTime]::UtcNow.AddSeconds(20)
    while([DateTime]::UtcNow -lt $stop){if(& $Check){return};Start-Sleep -Milliseconds 200};throw $Failure
}
$app=Start-Process (Resolve-Path $Exe) -PassThru
try{
    # Single-instance IPC uses a separate visible-but-transparent Win32 host: do not use Process.MainWindowHandle.
    $title=(-join ((0x6709,0x5E8F,32,183,32,0x4E2A,0x4EBA,0x5DE5,0x4F5C,0x53F0) | ForEach-Object { [char]$_ }))
    Await-State { !$app.HasExited -and [YouxuSmokeWin]::IsWindowVisible([YouxuSmokeWin]::FindWindow([IntPtr]::Zero,$title)) } 'Main window did not open.'
    $hwnd=[YouxuSmokeWin]::FindWindow([IntPtr]::Zero,$title)
    if(![YouxuSmokeWin]::PostMessage($hwnd,0x10,[IntPtr]::Zero,[IntPtr]::Zero)){throw 'WM_CLOSE failed'}
    Await-State { !$app.HasExited -and ![YouxuSmokeWin]::IsWindowVisible($hwnd) } 'Window close did not hide to tray.'
    $second=Start-Process (Resolve-Path $Exe) -PassThru
    Await-State { $second.HasExited -and !$app.HasExited -and [YouxuSmokeWin]::IsWindowVisible($hwnd) } 'Second launch did not restore the original window.'
    'PASS: main window opened, close hid it without exiting, relaunch restored same window.'
} finally {
    foreach($p in @($second,$app)){if($p -and !$p.HasExited){$p.Kill();$p.WaitForExit()}}
}
