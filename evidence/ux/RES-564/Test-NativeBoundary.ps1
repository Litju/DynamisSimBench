param([Parameter(Mandatory)][string]$Checkout)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class WindowDpi {
  [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr hWnd);
}
"@
$root=(Resolve-Path $Checkout).Path
$exe=Join-Path $root 'apps/desktop/src-tauri/target/debug/dynamisbench-desktop.exe'
$head=git -C $root rev-parse HEAD
if ($LASTEXITCODE -or (git -C $root status --porcelain)) { throw 'Requires a clean checkout' }
if ([Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {throw 'Non-elevated account required'}
if (Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue) {throw 'Development port busy'}
if (Get-Process dynamisbench-desktop -ErrorAction SilentlyContinue) {throw 'Desktop already open'}
$receipt=[ordered]@{
  harness_sha256=(Get-FileHash $PSCommandPath).Hash
  probe_sha256=(Get-FileHash (Join-Path $PSScriptRoot 'native-boundary.mjs')).Hash
  scenario='instrumented native navigation and unknown command'
  utc=[datetime]::UtcNow.ToString('o'); revision=$head; build='Tauri development with Vite, Windows x64'
  binary_sha256=(Get-FileHash $exe).Hash; os=[Environment]::OSVersion.Version.ToString()
  elevated=$false; ready=$false; document=$false; modules=$false; sidecar_reaped=$false
  not_tested=@('packaged app','NVDA','human usability','external network destinations','new windows','other scaling settings')
}
function Read-Controls {
  $window=[System.Windows.Automation.AutomationElement]::FromHandle($app.MainWindowHandle)
  $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
}
function Get-AppLineage {
  $all=Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,Name
  $parents=@($app.Id)
  $visited=@{}
  while ($parents.Count -gt 0) {
    foreach ($parent in $parents) { $visited[$parent]=$true }
    $children=@($all | Where-Object { $_.ParentProcessId -in $parents -and !$visited.ContainsKey($_.ProcessId) })
    foreach ($child in $children) {
      if ($child.Name -in 'python.exe','msedgewebview2.exe') {
        [pscustomobject]@{name=$child.Name;id=$child.ProcessId;parent=$child.ParentProcessId}
      }
    }
    $parents=@($children | ForEach-Object ProcessId)
  }
}
$server=$null
$app=$null
$python=@()
try {
  $nodeArgs='"'+(Join-Path $PSScriptRoot 'native-boundary.mjs')+'"'
  $server=Start-Process node.exe -ArgumentList $nodeArgs -WorkingDirectory (Join-Path $root 'apps/workbench') -WindowStyle Hidden -PassThru
  $deadline=[datetime]::UtcNow.AddSeconds(60)
  do {
    if ($server.HasExited -or [datetime]::UtcNow -gt $deadline) {throw 'Vite start failed'}
    Start-Sleep -Milliseconds 500
    try { $page=Invoke-WebRequest http://localhost:5173/ -TimeoutSec 4 } catch {continue}
  } until ($page.StatusCode -eq 200)
  if ($server.HasExited -or (Get-NetTCPConnection -LocalPort 5173 -State Listen).OwningProcess -ne $server.Id) {throw 'Incorrect Vite owner'}
  $policy=$page.Headers['Content-Security-Policy'] -join ''
  $receipt.dev_policy_served=$policy.Contains("default-src 'none'") -and $policy.Contains("script-src 'self' 'sha256-")
  $js=Invoke-WebRequest http://localhost:5173/native-boundary-check.js -TimeoutSec 15
  if ($js.Headers['Content-Type'] -notmatch 'javascript' -or !$js.Content.Contains("Check desktop boundary")) {throw 'Missing probe module'}
  $app=Start-Process -FilePath $exe -WorkingDirectory $root -WindowStyle Hidden -PassThru
  $receipt.host_pid=$app.Id
  $deadline=[datetime]::UtcNow.AddSeconds(75)
  do {
    Start-Sleep -Milliseconds 1000
    $app.Refresh()
    if ($app.HasExited) {throw 'Native host exited during initialization'}
    if ($app.MainWindowHandle -ne 0) {
      $ui=@(Read-Controls)
      $names=@($ui | ForEach-Object {$_.Current.Name})
      $receipt.ready=$names -contains 'Ready'
      $receipt.test_button=$names -contains 'Check desktop boundary'
      $receipt.document=($ui.Current.ControlType.ProgrammaticName -contains 'ControlType.Document')
      $receipt.modules=$names -contains 'Modules'
      $receipt.control_count=$ui.Count
      $receipt.dpi=[WindowDpi]::GetDpiForWindow($app.MainWindowHandle)
    }
  } until (($receipt.ready -and $receipt.test_button) -or [datetime]::UtcNow -gt $deadline)
  $receipt.lineage=@(Get-AppLineage)
  $python=@($receipt.lineage | Where-Object name -eq 'python.exe' | ForEach-Object {Get-Process -Id $_.id})
  $web=$receipt.lineage | Where-Object name -eq 'msedgewebview2.exe' | Select-Object -First 1
  if ($web) { $receipt.webview2=(Get-Process -Id $web.id).MainModule.FileVersionInfo.ProductVersion }
  if ($receipt.ready -and $receipt.test_button) {
    $trigger=$ui | Where-Object {$_.Current.Name -eq 'Check desktop boundary'} | Select-Object -First 1
    $trigger.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    $deadline=[datetime]::UtcNow.AddSeconds(16)
    do {
      Start-Sleep -Milliseconds 500
      $names=@(Read-Controls | ForEach-Object {$_.Current.Name})
      $receipt.command_rejected=$names -contains 'Unknown command rejected'
      $receipt.navigation_attempted=$names -contains 'Navigation requested'
      $receipt.document_retained=$names -contains 'Original document retained'
      $receipt.still_ready=$names -contains 'Ready'
    } until ($receipt.document_retained -or [datetime]::UtcNow -gt $deadline)
    if ($receipt.still_ready) {
      $link=Read-Controls | Where-Object { $_.Current.Name -eq 'Laboratory' -and $_.Current.ControlType.ProgrammaticName -eq 'ControlType.Hyperlink' } | Select-Object -First 1
      if ($link) {
        $link.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
        $deadline=[datetime]::UtcNow.AddSeconds(45)
        do {
          Start-Sleep -Seconds 1
          $names=@(Read-Controls | ForEach-Object {$_.Current.Name})
          $receipt.lab_heading=$names -contains 'Biomechanics Laboratory'
          $receipt.diagnostic_disclaimer=[bool]($names -match 'not sealed DynamisBench evidence')
        } until ($receipt.diagnostic_disclaimer -or [datetime]::UtcNow -gt $deadline)
      }
    }
  }
  $receipt.status_labels=@($names | Where-Object {$_ -in 'Ready','Connecting','Starting','Desktop session failed','Unavailable','Modules','Open workspace','Laboratory','Events: live','API error','Stopped'} | Sort-Object -Unique)
} finally {
  if ($app -and !$app.HasExited) {
    $receipt.close_requested=$app.CloseMainWindow()
    $receipt.exited=$app.WaitForExit(20000)
    if ($receipt.exited) { $receipt.host_exit=$app.ExitCode }
  }
  if ($python.Count) { $receipt.sidecar_reaped=(@($python | Where-Object { !$_.WaitForExit(3000) }).Count -eq 0) }
  if ($server -and !$server.HasExited) {
    try {
      $counts=Invoke-RestMethod http://localhost:5173/native-boundary-count -TimeoutSec 5
      $receipt.chromium_control_hits=$counts.controls
      $receipt.control_favicon_hits=$counts.controlIcons
      $receipt.navigation_hits=$counts.navigation
      $receipt.other_listener_hits=$counts.other
    } finally { $server.Kill($true); $server.WaitForExit() }
  }
  $receipt.pass=($receipt.ready -and $receipt.document -and $receipt.modules -and $receipt.dev_policy_served -and
    $receipt.webview2 -and $receipt.diagnostic_disclaimer -and $receipt.lab_heading -and
    $receipt.exited -and $receipt.host_exit -eq 0 -and $receipt.sidecar_reaped -and
    $receipt.command_rejected -and $receipt.navigation_attempted -and $receipt.document_retained -and
    $receipt.still_ready -and $receipt.chromium_control_hits -eq 1 -and $receipt.navigation_hits -eq 0 -and $receipt.other_listener_hits -eq 0)
  $receipt | ConvertTo-Json -Depth 5
}
if (!$receipt.pass) {exit 1}
