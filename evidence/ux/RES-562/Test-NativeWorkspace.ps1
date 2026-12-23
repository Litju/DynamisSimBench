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
  focus_observations=@()
  scenario='Desktop workspace inspection and mutation'
  utc=[datetime]::UtcNow.ToString('o'); revision=$head; build='Tauri development with Vite, Windows x64'
  binary_sha256=(Get-FileHash $exe).Hash; os=[Environment]::OSVersion.Version.ToString()
  elevated=$false; ready=$false; document=$false; modules=$false; sidecar_reaped=$false
  not_tested=@('packaged app','NVDA','human usability','physical keyboard','visual contrast','installed lifecycle','other scaling settings')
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
  $scratch=New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ("db-ux-"+[guid]::NewGuid().ToString('N')))
  $fixture=& (Join-Path $root 'python/.venv/Scripts/python.exe') (Join-Path $root 'python/tools/e2e_workspace.py') --root $scratch.FullName | ConvertFrom-Json
  if ($LASTEXITCODE -or !$fixture.valid_digest) {throw 'Fixture setup failed'}
  $nodeArgs='../../node_modules/vite/bin/vite.js','--strictPort'
  $server=Start-Process node.exe -ArgumentList $nodeArgs -WorkingDirectory (Join-Path $root 'apps/workbench') -WindowStyle Hidden -PassThru
  $deadline=[datetime]::UtcNow.AddSeconds(60)
  do {
    if ($server.HasExited -or [datetime]::UtcNow -gt $deadline) {throw 'Vite start failed'}
    Start-Sleep -Milliseconds 500
    try { $page=Invoke-WebRequest http://localhost:5173/ -TimeoutSec 4 } catch {continue}
  } until ($page.StatusCode -eq 200)
  if ($server.HasExited -or (Get-NetTCPConnection -LocalPort 5173 -State Listen).OwningProcess -ne $server.Id) {throw 'Incorrect Vite owner'}
  $policy=$page.Headers['Content-Security-Policy'] -join ''
  $receipt.dev_policy_served=([string]$policy).Contains("default-src 'none'") -and $policy.Contains("script-src 'self' 'sha256-")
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
      $receipt.document=($ui.Current.ControlType.ProgrammaticName -contains 'ControlType.Document')
      $receipt.modules=$names -contains 'Modules'
      $receipt.control_count=$ui.Count
      $receipt.dpi=[WindowDpi]::GetDpiForWindow($app.MainWindowHandle)
    }
  } until (($receipt.ready) -or [datetime]::UtcNow -gt $deadline)
  $receipt.lineage=@(Get-AppLineage)
  $python=@($receipt.lineage | Where-Object name -eq 'python.exe' | ForEach-Object {Get-Process -Id $_.id})
  $web=$receipt.lineage | Where-Object name -eq 'msedgewebview2.exe' | Select-Object -First 1
  if ($web) { $receipt.webview2=(Get-Process -Id $web.id).MainModule.FileVersionInfo.ProductVersion }

  if (!$receipt.ready) {throw 'session_not_ready'}
  function Find-WorkspaceControl([string]$kind,[string]$pattern) {
    $deadline=[datetime]::UtcNow.AddSeconds(12)
    do {
      $match=Read-Controls | Where-Object { $_.Current.ControlType.ProgrammaticName -eq "ControlType.$kind" -and $_.Current.Name -match $pattern } | Select-Object -First 1
      if ($match) {return $match}
      Start-Sleep -Milliseconds 350
    } while ([datetime]::UtcNow -lt $deadline)
    throw "Missing $kind"
  }
  function Confirm-Observation([string]$key,[scriptblock]$test) {
    $receipt.stage=$key
    $deadline=[datetime]::UtcNow.AddSeconds(18)
    do {
      $labels=@(Read-Controls | ForEach-Object {$_.Current.Name})
      $text=($labels -join ' ') -replace '\s+', ' '
      if (& $test) { $receipt[$key]=$true; return }
      Start-Sleep -Milliseconds 400
    } while ([datetime]::UtcNow -lt $deadline)
    $receipt.bounded_tokens=@($labels | Where-Object { $_ -match '^(?:[0-9]{1,3}|[012]? ?(?:valid|invalid)|[Ee]vents:?|live|sha256|(?:[012] )?artifacts?|Explorer|Ready|Loaded countermovement jump|No validated content is published for this artifact\.)$' })
    $receipt.digest_present=($text.Contains($fixture.valid_digest))
    $receipt[$key]=$false
    throw "Observation failed"
  }
  function Set-RootInput([string]$label,[string]$value) {
    $control=Find-WorkspaceControl Edit $label
    $control.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($value)
  }
  function Press-Button([string]$label) {
    $button=Find-WorkspaceControl Button $label
    $button.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
  }
  function Select-Definition([string]$pattern) {
    $item=Find-WorkspaceControl ListItem $pattern
    $item.SetFocus()
    $deadline=[datetime]::UtcNow.AddSeconds(2)
    do {
      Start-Sleep -Milliseconds 100
      $focused=$item.Current.HasKeyboardFocus
    } until ($focused -or [datetime]::UtcNow -gt $deadline)
    $receipt.focus_observations+=[bool]$focused
    $action=$null
    if ($item.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern,[ref]$action)) { $action.Invoke() }
    else { $item.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select() }
  }
  $receipt.fixture_digest=$fixture.valid_digest
  $receipt.stage='invalid_root_form'
  Set-RootInput '^Source root' ($fixture.source_root+'-missing')
  Set-RootInput '^Evidence root' $fixture.evidence_root
  Press-Button '^Open workspace$'
  Confirm-Observation failed_root { $labels -contains 'The declared workspace roots could not be opened.' }
  Set-RootInput '^Source root' $fixture.source_root
  Press-Button '^Open workspace$'
  Confirm-Observation discovery { $text -match '\b1 valid 1 invalid\b' }
  Confirm-Observation live_events { $text.Contains('Events: live') }
  $receipt.stage='select_valid'
  Select-Definition 'sc\.loaded-cmj'
  Confirm-Observation original_identity { $text.Contains($fixture.valid_digest) -and [bool]($labels -match 'Loaded countermovement jump') }
  $receipt.stage='select_invalid'
  Select-Definition 'invalid_scenario\.json'
  Confirm-Observation invalid_refused { $labels -contains 'No validated content is published for this artifact.' -and !$text.Contains($fixture.valid_digest) }
  Select-Definition 'sc\.loaded-cmj'
  Confirm-Observation restored_selection { $text.Contains($fixture.valid_digest) }
  $target=Join-Path $scratch.FullName 'authority-repository/benchmarks/scenario/valid_scenario.json'
  $original=[IO.File]::ReadAllBytes($target)
  [IO.File]::WriteAllText($target,'{}')
  Press-Button '^Re-read$'
  Confirm-Observation invalidated { !$text.Contains('Loaded countermovement jump') -and $text.Contains('schema_validation') -and $text -match '\b0 valid 2 invalid\b' -and !$text.Contains($fixture.valid_digest) -and $labels -contains 'No validated content is published for this artifact.' }
  [IO.File]::WriteAllBytes($target,$original)
  Press-Button '^Re-read$'
  Confirm-Observation restored_digest { $text.Contains($fixture.valid_digest) -and $text -match '\b1 valid 1 invalid\b' }
  $receipt.stage='complete'
} catch {
  $receipt.failure_type=$_.Exception.GetType().Name
  if ($app -and !$app.HasExited) {
    $receipt.controls=@(Read-Controls | Where-Object { $_.Current.Name -match 'Source root|Evidence root|loaded-cmj|scenario\.json|Open workspace|Re-read' } | ForEach-Object { $_.Current.ControlType.ProgrammaticName })
  }
} finally {
  if ($app -and !$app.HasExited) {
    $receipt.close_requested=$app.CloseMainWindow()
    $receipt.exited=$app.WaitForExit(20000)
    if ($receipt.exited) { $receipt.host_exit=$app.ExitCode }
  }
  if ($python.Count) { $receipt.sidecar_reaped=(@($python | Where-Object { !$_.WaitForExit(3000) }).Count -eq 0) }
  if ($server -and !$server.HasExited) {$server.Kill($true); $server.WaitForExit()}
  if ($scratch -and $scratch.Parent.FullName -eq [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetTempPath()) -and $scratch.Name -match '^db-ux-[0-9a-f]{32}$') {
    Remove-Item -LiteralPath $scratch.FullName -Recurse -Force
    $receipt.fixture_removed=!(Test-Path -LiteralPath $scratch.FullName)
  }
  $receipt.uia_focus=if ($receipt.focus_observations.Count -ne 3) {'NOT_TESTED'} elseif ($receipt.focus_observations -contains $false) {'NOT_CONFIRMED'} else {'OBSERVED'}
  $receipt.workspace_pass=($receipt.stage -eq 'complete' -and $receipt.document -and $receipt.ready -and $receipt.fixture_removed -and
    $receipt.webview2 -and $receipt.exited -and $receipt.host_exit -eq 0 -and $receipt.sidecar_reaped)
  $receipt | ConvertTo-Json -Depth 5
}
if (!$receipt.workspace_pass) {exit 1}
