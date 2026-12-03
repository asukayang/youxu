# Read only the boolean match; never print unrelated notification contents.
param([parameter(Mandatory)][string]$Needle)
$ErrorActionPreference='Stop'
$history=[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]::History
foreach($source in 'app.youxu.desktop','{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'){
    foreach($entry in $history.GetHistory($source)) {if($entry.Content.GetXml().Contains($Needle)){Write-Output 'matched';return}}
}
Write-Output 'not-found'
