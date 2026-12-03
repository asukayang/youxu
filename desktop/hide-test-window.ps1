# Used by smoke-sync.mjs; cannot act on another instance.
$ErrorActionPreference='Stop'
Add-Type @'
using System; using System.Runtime.InteropServices;
public class SmokeHide {
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern IntPtr FindWindow(IntPtr c,string t);
 [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h,out int pid);
 [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h,uint m,IntPtr w,IntPtr l);
 [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
}
'@
$title=(-join ((0x6709,0x5E8F,32,183,32,0x4E2A,0x4EBA,0x5DE5,0x4F5C,0x53F0)|%{[char]$_}))
$h=[SmokeHide]::FindWindow([IntPtr]::Zero,$title);$owner=0;[void][SmokeHide]::GetWindowThreadProcessId($h,[ref]$owner)
if(!$owner -or $owner -ne [int]$env:DESKTOP_TEST_PID){throw 'Not our test instance'}
[void][SmokeHide]::PostMessage($h,0x10,[IntPtr]::Zero,[IntPtr]::Zero)
for($i=0;$i -lt 60 -and [SmokeHide]::IsWindowVisible($h);$i++){Start-Sleep -Milliseconds 100}
if([SmokeHide]::IsWindowVisible($h)){throw 'Test window still visible'}
'PASS test window now hidden to tray'
