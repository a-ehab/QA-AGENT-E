# Puts the emulator window in front of the other windows once, without taking the keyboard.
# Windows opens it behind them, because the runner is a background program.
#   pc_show_window.ps1 -Port 5580
param([Parameter(Mandatory = $true)][int]$Port)
Add-Type -Name Win -Namespace Qa -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool SetWindowPos(System.IntPtr h, System.IntPtr after, int x, int y, int w, int t, uint flags);
[DllImport("user32.dll")] public static extern bool ShowWindow(System.IntPtr h, int cmd);
[DllImport("user32.dll")] public static extern bool IsIconic(System.IntPtr h);
'@
$p = Get-Process | Where-Object { $_.MainWindowTitle -like "Android Emulator - *:$Port" } | Select-Object -First 1
if (-not $p) { Write-Output "No emulator window found"; exit 1 }
$h = $p.MainWindowHandle
if ([Qa.Win]::IsIconic($h)) { [void][Qa.Win]::ShowWindow($h, 4) }   # restore, not activated
$flags = 0x0001 -bor 0x0002 -bor 0x0010 -bor 0x0040                  # keep size and place, no activate, show
[void][Qa.Win]::SetWindowPos($h, [IntPtr](-1), 0, 0, 0, 0, $flags)   # on top ...
[void][Qa.Win]::SetWindowPos($h, [IntPtr](-2), 0, 0, 0, 0, $flags)   # ... but not pinned there
Write-Output "The emulator window is in front"
