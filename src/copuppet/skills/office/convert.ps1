# copuppet's fixed Office script (#151 S10, CM-85). Shipped and hash-checked (skills/MANIFEST.json) before each run;
# never Copilot's text. It sees only in.<ext> and out.<ext> in a fresh temporary folder, so no name or path chosen
# by Copilot or by a document reaches it. Office started through COM is not a child of PowerShell: copuppet's
# watchdog ends the process id printed below if the script runs past its wall clock.
param(
  [Parameter(Mandatory = $true)][ValidateSet('word', 'excel', 'powerpoint')][string]$App,
  [Parameter(Mandatory = $true)][ValidateSet('pdf', 'recalculated')][string]$To,
  [Parameter(Mandatory = $true)][string]$Folder
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2
$exe = @{ word = 'WINWORD'; excel = 'EXCEL'; powerpoint = 'POWERPNT' }[$App]
$ext = @{ word = 'docx'; excel = 'xlsx'; powerpoint = 'pptx' }[$App]
$progid = @{ word = 'Word.Application'; excel = 'Excel.Application'; powerpoint = 'PowerPoint.Application' }[$App]
if ($To -eq 'recalculated' -and $App -ne 'excel') { throw 'only Excel workbooks are recalculated' }
# plain strings: Join-Path returns a PowerShell-wrapped string, and Word's save waits forever on one (#151, live)
[string]$in = Join-Path $Folder "in.$ext"
[string]$out = if ($To -eq 'pdf') { Join-Path $Folder 'out.pdf' } else { Join-Path $Folder 'out.xlsx' }

$before = @(Get-Process -Name $exe -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
if ($App -eq 'powerpoint' -and $before.Count -gt 0) {
  # PowerPoint has one instance: Quit() would close the person's own presentations
  'COPUPPET-OFFICE-PID none'
  'COPUPPET-OFFICE-REFUSED PowerPoint is open'
  exit 3
}
$office = $null
$doc = $null
try {
  $office = New-Object -ComObject $progid
  $new = @(Get-Process -Name $exe -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.Id })
  if ($new.Count -eq 1) { "COPUPPET-OFFICE-PID $($new[0].Id)" } else { 'COPUPPET-OFFICE-PID none' }
  "COPUPPET-OFFICE-VERSION $($office.Version)"
  [Console]::Out.Flush()
  $office.AutomationSecurity = 3                       # msoAutomationSecurityForceDisable: no macros, before any open
  if ($App -eq 'word') {
    $office.Visible = $false
    $office.DisplayAlerts = 0                          # wdAlertsNone
    # FileName, ConfirmConversions, ReadOnly, AddToRecentFiles
    $doc = $office.Documents.Open($in, $false, $true, $false)
    $doc.ExportAsFixedFormat($out, [int]17)              # wdExportFormatPDF
  }
  elseif ($App -eq 'excel') {
    $office.Visible = $false
    $office.DisplayAlerts = $false
    $office.EnableEvents = $false
    $office.AskToUpdateLinks = $false
    $doc = $office.Workbooks.Open($in, 0, $true)       # FileName, UpdateLinks 0 (never), ReadOnly
    if ($To -eq 'pdf') { $doc.ExportAsFixedFormat(0, $out) }      # xlTypePDF
    else { $office.CalculateFull(); $doc.SaveCopyAs($out) }         # the input is never saved
  }
  else {
    $office.DisplayAlerts = 1                          # ppAlertsNone
    $doc = $office.Presentations.Open($in, -1, 0, 0)   # ReadOnly, Untitled no, WithWindow no
    $doc.SaveAs($out, 32)                           # ppSaveAsPDF
  }
  'COPUPPET-OFFICE-DONE'
}
finally {
  if ($null -ne $doc) {
    try { if ($App -eq 'word') { $doc.Close(0) } elseif ($App -eq 'excel') { $doc.Close($false) } else { $doc.Close() } } catch { }
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($doc)
  }
  if ($null -ne $office) {
    try { $office.Quit() } catch { }
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($office)
  }
  [GC]::Collect()
  [GC]::WaitForPendingFinalizers()
}
