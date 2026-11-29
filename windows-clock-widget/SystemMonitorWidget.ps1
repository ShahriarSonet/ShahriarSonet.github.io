<#
    Windows 11 style System Monitor desktop widget
    ----------------------------------------------
    - Pure PowerShell + WPF, nothing to install.
    - Live graphs for CPU, memory, GPU and network, plus disk space bars.
    - Follows your Windows light/dark theme and accent color; adjustable background transparency.
    - Drag anywhere to move; position is remembered.
    - Right-click for options (what to show, update speed, background, theme, always on top,
      start with Windows, open Task Manager, exit).

    Launch it with "Start System Monitor.vbs" (no console window), or:
        powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File SystemMonitorWidget.ps1
#>

# --- Re-launch in STA mode if needed (WPF requires it) -------------------------
if ([Threading.Thread]::CurrentThread.GetApartmentState() -ne 'STA') {
    Start-Process powershell.exe -WindowStyle Hidden -ArgumentList @(
        '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
    return
}

# --- Single instance -----------------------------------------------------------
$createdNew = $false
$script:mutex = [System.Threading.Mutex]::new($true, 'Local\Win11ClockWidget_SysMon', [ref]$createdNew)
if (-not $createdNew) { return }

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, Microsoft.VisualBasic

$UP = [string][char]0x2191      # up arrow
$DOWN = [string][char]0x2193    # down arrow
$DOT = [string][char]0x00B7     # middle dot

# --- Settings ------------------------------------------------------------------
$settingsDir  = Join-Path $env:APPDATA 'Win11ClockWidget'
$settingsFile = Join-Path $settingsDir 'sysmon.json'
$script:settings = [ordered]@{
    Left = $null; Top = $null; Topmost = $false; BgOpacity = 90; Theme = 'System'; Interval = 1
    ShowCPU = $true; ShowMemory = $true; ShowGPU = $true; ShowNetwork = $true; ShowDisks = $true
}
if (Test-Path $settingsFile) {
    try {
        $loaded = Get-Content $settingsFile -Raw | ConvertFrom-Json
        foreach ($p in $loaded.PSObject.Properties) { $script:settings[$p.Name] = $p.Value }
    } catch { }
}
function Save-Settings {
    try {
        if (-not (Test-Path $settingsDir)) { New-Item -ItemType Directory -Path $settingsDir -Force | Out-Null }
        $script:settings | ConvertTo-Json | Set-Content -Path $settingsFile -Encoding UTF8
    } catch { }
}

# --- Theme (light/dark + accent from Windows, background transparency) --------
$bc = New-Object System.Windows.Media.BrushConverter
function Brush([string]$hex) { $bc.ConvertFromString($hex) }
function New-AlphaBrush([string]$rgb, [double]$alpha) {
    $alpha = [Math]::Max(0.0, [Math]::Min(1.0, $alpha))
    $col = [System.Windows.Media.Color]::FromArgb([byte][Math]::Round($alpha * 255),
        [Convert]::ToByte($rgb.Substring(0, 2), 16), [Convert]::ToByte($rgb.Substring(2, 2), 16), [Convert]::ToByte($rgb.Substring(4, 2), 16))
    New-Object System.Windows.Media.SolidColorBrush $col
}

function Get-ThemeInfo {
    $light = $false
    $mode = "$($script:settings.Theme)"
    if ($mode -eq 'Light') { $light = $true }
    elseif ($mode -ne 'Dark') {
        try { $light = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize' -ErrorAction Stop).AppsUseLightTheme -eq 1 } catch { }
    }
    $acc = [System.Windows.Media.Color]::FromRgb(0, 120, 212)   # default Windows blue
    try {
        $abgr = [int64](Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\DWM' -ErrorAction Stop).AccentColor
        if ($abgr -lt 0) { $abgr += 4294967296 }
        $acc = [System.Windows.Media.Color]::FromRgb([byte]($abgr -band 0xFF), [byte](($abgr -shr 8) -band 0xFF), [byte](($abgr -shr 16) -band 0xFF))
    } catch { }
    [pscustomobject]@{ Light = $light; Accent = $acc; Key = "$light|$acc|$($script:settings.BgOpacity)" }
}

function Set-ThemeColors {
    $t = Get-ThemeInfo
    $script:themeKey = $t.Key
    $script:isLight = $t.Light
    $script:bgOpacity = [Math]::Max(0, [Math]::Min(100, [int]$script:settings.BgOpacity)) / 100.0
    $op = $script:bgOpacity
    if ($t.Light) {
        $script:cardBg = New-AlphaBrush 'F3F3F3' $op
        $script:cardBorder = New-AlphaBrush '000000' (0.13 * $op)
        $script:fg = Brush '#FF1B1B1B'; $script:fgSub = Brush '#CC1B1B1B'; $script:dim = Brush '#661B1B1B'
        $script:hover = Brush '#14000000'; $script:divider = Brush '#1A000000'
    } else {
        $script:cardBg = New-AlphaBrush '202020' $op
        $script:cardBorder = New-AlphaBrush 'FFFFFF' (0.15 * $op)
        $script:fg = Brush '#FFFFFFFF'; $script:fgSub = Brush '#D9FFFFFF'; $script:dim = Brush '#66FFFFFF'
        $script:hover = Brush '#1AFFFFFF'; $script:divider = Brush '#1FFFFFFF'
    }
    $script:accentBrush = New-Object System.Windows.Media.SolidColorBrush $t.Accent
    $lum = (0.299 * $t.Accent.R + 0.587 * $t.Accent.G + 0.114 * $t.Accent.B) / 255
    $script:onAccent = if ($lum -gt 0.6) { Brush '#FF000000' } else { Brush '#FFFFFFFF' }
}

function New-CardShadow {
    $sh = New-Object System.Windows.Media.Effects.DropShadowEffect
    $sh.Direction = 270
    if ($script:bgOpacity -lt 0.15) {
        # Little or no background: a tight shadow around the text keeps it readable on any wallpaper
        $sh.BlurRadius = 6; $sh.ShadowDepth = 1; $sh.Opacity = 0.8
        $sh.Color = if ($script:isLight) { [System.Windows.Media.Colors]::White } else { [System.Windows.Media.Colors]::Black }
    } else {
        $sh.BlurRadius = 24; $sh.ShadowDepth = 4; $sh.Opacity = 0.35 * $script:bgOpacity
    }
    return $sh
}

# Right-click > Background / Theme menus
function New-ChoiceMenu([string]$header, [string]$settingName, $choices) {
    $parent = New-Object System.Windows.Controls.MenuItem
    $parent.Header = $header
    foreach ($ch in $choices) {
        $mi = New-Object System.Windows.Controls.MenuItem
        $mi.Header = $ch[0]
        $mi.IsCheckable = $true
        $mi.IsChecked = ("$($script:settings[$settingName])" -eq "$($ch[1])")
        $mi.Tag = @{ Setting = $settingName; Value = $ch[1]; Group = $parent }
        $mi.Add_Click({
            $t = $this.Tag
            $script:settings[$t.Setting] = $t.Value
            foreach ($x in $t.Group.Items) { $x.IsChecked = ($x -eq $this) }
            Save-Settings
            Update-Theme
        })
        [void]$parent.Items.Add($mi)
    }
    return $parent
}
function Add-AppearanceMenus($menu) {
    [void]$menu.Items.Add((New-ChoiceMenu 'Background' 'BgOpacity' @(
        @('Solid', 100), @('90%', 90), @('75%', 75), @('50%', 50), @('25%', 25), @('Clear (text only)', 0))))
    [void]$menu.Items.Add((New-ChoiceMenu 'Theme' 'Theme' @(
        @('Match Windows', 'System'), @('Dark', 'Dark'), @('Light', 'Light'))))
}

# Follow Windows theme / accent color changes while running
$script:nextThemeCheck = Get-Date
function Test-ThemeChanged {
    $now = Get-Date
    if ($now -lt $script:nextThemeCheck) { return }
    $script:nextThemeCheck = $now.AddSeconds(2)
    if ((Get-ThemeInfo).Key -ne $script:themeKey) { Update-Theme }
}

Set-ThemeColors


# =============================================================================
#  Measurements
# =============================================================================
$MaxSamples = 60
$script:hist = @{}
foreach ($k in 'CPU', 'MEM', 'GPU', 'NETD', 'NETU') { $script:hist[$k] = New-Object System.Collections.Generic.List[double] }
function Push-Sample([string]$key, [double]$value) {
    $h = $script:hist[$key]
    $h.Add($value)
    while ($h.Count -gt $MaxSamples) { $h.RemoveAt(0) }
}

# CPU: same counter Task Manager uses, with fallbacks
$script:cpuCounter = $null
foreach ($spec in @(@('Processor Information', '% Processor Utility', '_Total'), @('Processor', '% Processor Time', '_Total'))) {
    try {
        $c = New-Object System.Diagnostics.PerformanceCounter($spec[0], $spec[1], $spec[2])
        [void]$c.NextValue()
        $script:cpuCounter = $c
        break
    } catch { }
}
function Get-CpuPercent {
    if ($script:cpuCounter) {
        try { return [Math]::Max(0, [Math]::Min(100, [double]$script:cpuCounter.NextValue())) } catch { }
    }
    try { return [double](Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average } catch { return 0 }
}
$script:cpuName = ''
try { $script:cpuName = ((Get-CimInstance Win32_Processor | Select-Object -First 1).Name -replace '\s+', ' ').Trim() } catch { }

# Memory
$script:ci = New-Object Microsoft.VisualBasic.Devices.ComputerInfo

# GPU: busiest GPU engine, like Task Manager (needs Windows 10 1709 or newer)
$script:gpuPrev = @{}
$script:gpuAvailable = $true
function Get-GpuPercent {
    if (-not $script:gpuAvailable) { return $null }
    try {
        $cat = New-Object System.Diagnostics.PerformanceCounterCategory 'GPU Engine'
        $coll = $cat.ReadCategory()['Utilization Percentage']
        if (-not $coll) { $script:gpuAvailable = $false; return $null }
        $engines = @{}
        $newPrev = @{}
        foreach ($inst in $coll.Values) {
            $name = $inst.InstanceName
            $cur = $inst.Sample
            $newPrev[$name] = $cur
            if ($script:gpuPrev.ContainsKey($name)) {
                $v = [System.Diagnostics.CounterSample]::Calculate($script:gpuPrev[$name], $cur)
                $m = [regex]::Match($name, 'luid_\w+?_phys_\d+_eng_\d+')
                $key = if ($m.Success) { $m.Value } else { $name }
                if ($engines.ContainsKey($key)) { $engines[$key] += $v } else { $engines[$key] = $v }
            }
        }
        $script:gpuPrev = $newPrev
        if ($engines.Count -eq 0) { return 0 }
        return [Math]::Min(100, [double]($engines.Values | Measure-Object -Maximum).Maximum)
    } catch {
        $script:gpuAvailable = $false
        return $null
    }
}
[void](Get-GpuPercent)   # first reading only primes the counters

# Network: total bytes across active adapters
$script:netIfs = @()
$script:netIfsTime = [datetime]::MinValue
$script:netPrev = $null
$script:netPrevTime = Get-Date
function Get-NetBytes {
    if (((Get-Date) - $script:netIfsTime).TotalSeconds -gt 30) {
        $script:netIfs = @([System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() | Where-Object {
            $_.OperationalStatus -eq 'Up' -and $_.NetworkInterfaceType -ne 'Loopback' -and $_.NetworkInterfaceType -ne 'Tunnel'
        })
        $script:netIfsTime = Get-Date
        $script:netPrev = $null   # adapter list changed; start counting again
    }
    [double]$rx = 0; [double]$tx = 0
    foreach ($ni in $script:netIfs) {
        try { $s = $ni.GetIPStatistics(); $rx += $s.BytesReceived; $tx += $s.BytesSent } catch { }
    }
    return @($rx, $tx)
}

# Disks
function Get-FixedDisks {
    @([System.IO.DriveInfo]::GetDrives() | Where-Object { $_.DriveType -eq 'Fixed' -and $_.IsReady } | Select-Object -First 4)
}

$script:bootTime = $null
try { $script:bootTime = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime } catch { }

function Format-Bytes([double]$b) {
    if ($b -ge 1TB) { return '{0:N1} TB' -f ($b / 1TB) }
    if ($b -ge 1GB) { return '{0:N1} GB' -f ($b / 1GB) }
    if ($b -ge 1MB) { return '{0:N1} MB' -f ($b / 1MB) }
    if ($b -ge 1KB) { return '{0:N0} KB' -f ($b / 1KB) }
    return '{0:N0} B' -f $b
}

# =============================================================================
#  UI
# =============================================================================
[xml]$xaml = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="System Monitor" Width="332" SizeToContent="Height"
        WindowStyle="None" AllowsTransparency="True" Background="Transparent"
        ShowInTaskbar="False" ResizeMode="NoResize"
        FontFamily="Segoe UI Variable Text, Segoe UI" UseLayoutRounding="True">
  <Border x:Name="Card" Margin="14" CornerRadius="12" BorderThickness="1" Padding="20,16,20,12">
    <StackPanel>
      <StackPanel x:Name="Rows"/>
      <TextBlock x:Name="Footer" FontSize="11" Margin="2,0,0,0" TextTrimming="CharacterEllipsis"/>
    </StackPanel>
  </Border>
</Window>
'@
$window = [Windows.Markup.XamlReader]::Load((New-Object System.Xml.XmlNodeReader $xaml))
$ui = @{}
foreach ($n in 'Card', 'Rows', 'Footer') { $ui[$n] = $window.FindName($n) }

$GraphW = 262
$GraphH = 34
$script:rows = @{}
$script:last = @{}

function New-FillBrush($brush, [byte]$alpha) {
    $c = $brush.Color
    New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.Color]::FromArgb($alpha, $c.R, $c.G, $c.B))
}

function Set-MetricColors {
    $script:colCPU = $accentBrush
    $script:colMEM = Brush '#FFAE7CEB'
    $script:colGPU = Brush '#FF2EC4B6'
    $script:colNET = Brush '#FFF2A541'
    $script:colDisk = Brush '#FF6CCB5F'
    $script:colDiskFull = Brush '#FFE74856'
}

function New-Label([string]$text, [double]$size, $brush, [bool]$bold) {
    $t = New-Object System.Windows.Controls.TextBlock
    $t.Text = $text
    $t.FontSize = $size
    $t.Foreground = $brush
    $t.TextTrimming = 'CharacterEllipsis'
    if ($bold) { $t.FontWeight = [System.Windows.FontWeights]::SemiBold }
    return $t
}

function New-Header([string]$label) {
    $g = New-Object System.Windows.Controls.Grid
    $c0 = New-Object System.Windows.Controls.ColumnDefinition
    $c1 = New-Object System.Windows.Controls.ColumnDefinition; $c1.Width = [System.Windows.GridLength]::Auto
    [void]$g.ColumnDefinitions.Add($c0); [void]$g.ColumnDefinitions.Add($c1)
    $lt = New-Label $label 13 $fg $true
    $vt = New-Label '' 12 $fgSub $false
    $vt.VerticalAlignment = 'Bottom'
    $vt.Margin = New-Object System.Windows.Thickness 8, 0, 0, 0
    [System.Windows.Controls.Grid]::SetColumn($vt, 1)
    [void]$g.Children.Add($lt); [void]$g.Children.Add($vt)
    return @{ Grid = $g; Label = $lt; Value = $vt }
}

function Add-GraphRow([string]$key, [string]$label, $color, [bool]$second) {
    $sp = New-Object System.Windows.Controls.StackPanel
    $sp.Margin = New-Object System.Windows.Thickness 0, 0, 0, 12
    $h = New-Header $label
    [void]$sp.Children.Add($h.Grid)

    $bd = New-Object System.Windows.Controls.Border
    $bd.Height = $GraphH
    $bd.CornerRadius = New-Object System.Windows.CornerRadius 4
    $bd.Background = $hover
    $bd.Margin = New-Object System.Windows.Thickness 0, 6, 0, 0
    $bd.ClipToBounds = $true
    $cv = New-Object System.Windows.Controls.Canvas

    $fill = New-Object System.Windows.Shapes.Polygon
    $fill.Fill = New-FillBrush $color 70
    $line = New-Object System.Windows.Shapes.Polyline
    $line.Stroke = $color
    $line.StrokeThickness = 1.5
    $line.StrokeLineJoin = 'Round'
    [void]$cv.Children.Add($fill)
    [void]$cv.Children.Add($line)

    $line2 = $null
    if ($second) {
        $line2 = New-Object System.Windows.Shapes.Polyline
        $line2.Stroke = $fgSub
        $line2.StrokeThickness = 1.2
        $line2.StrokeLineJoin = 'Round'
        $dash = New-Object System.Windows.Media.DoubleCollection
        $dash.Add(3); $dash.Add(2)
        $line2.StrokeDashArray = $dash
        [void]$cv.Children.Add($line2)
    }
    $bd.Child = $cv
    [void]$sp.Children.Add($bd)
    [void]$ui.Rows.Children.Add($sp)
    $script:rows[$key] = @{ Panel = $sp; Value = $h.Value; Label = $h.Label; Fill = $fill; Line = $line; Line2 = $line2 }
}

function Add-DiskRow($drive) {
    $sp = New-Object System.Windows.Controls.StackPanel
    $sp.Margin = New-Object System.Windows.Thickness 0, 0, 0, 12
    $name = $drive.Name.TrimEnd('\')
    $label = if ($drive.VolumeLabel) { "Disk $name  $DOT  $($drive.VolumeLabel)" } else { "Disk $name" }
    $h = New-Header $label
    [void]$sp.Children.Add($h.Grid)

    $track = New-Object System.Windows.Controls.Border
    $track.Height = 6
    $track.CornerRadius = New-Object System.Windows.CornerRadius 3
    $track.Background = $hover
    $track.Margin = New-Object System.Windows.Thickness 0, 7, 0, 0
    $bar = New-Object System.Windows.Controls.Border
    $bar.HorizontalAlignment = 'Left'
    $bar.CornerRadius = New-Object System.Windows.CornerRadius 3
    $track.Child = $bar
    [void]$sp.Children.Add($track)
    [void]$ui.Rows.Children.Add($sp)
    $script:rows["DISK:$name"] = @{ Panel = $sp; Value = $h.Value; Bar = $bar; Drive = $drive.Name }
}

function Build-UI {
    $ui.Rows.Children.Clear()
    $script:rows = @{}
    Set-MetricColors
    if ($script:settings.ShowCPU) { Add-GraphRow 'CPU' 'CPU' $colCPU $false }
    if ($script:settings.ShowMemory) { Add-GraphRow 'MEM' 'Memory' $colMEM $false }
    if ($script:settings.ShowGPU -and $script:gpuAvailable) { Add-GraphRow 'GPU' 'GPU' $colGPU $false }
    if ($script:settings.ShowNetwork) {
        Add-GraphRow 'NET' 'Network' $colNET $true
        $script:rows.NET.Panel.ToolTip = "Solid line: download`nDashed line: upload"
    }
    if ($script:settings.ShowDisks) { foreach ($d in (Get-FixedDisks)) { Add-DiskRow $d } }
    if ($script:cpuName -and $script:rows.CPU) { $script:rows.CPU.Panel.ToolTip = $script:cpuName }

    $ui.Card.Background = $cardBg
    $ui.Card.BorderBrush = $cardBorder
    $ui.Card.Effect = New-CardShadow
    $ui.Footer.Foreground = $dim
}

# --- Graph drawing -------------------------------------------------------------
function Get-GraphPoints($values, [double]$max) {
    $pc = New-Object System.Windows.Media.PointCollection
    $k = $values.Count
    if ($max -le 0) { $max = 1 }
    for ($i = 0; $i -lt $k; $i++) {
        $x = $GraphW * ($MaxSamples - $k + $i) / ($MaxSamples - 1)
        $v = [Math]::Max(0, [Math]::Min($values[$i], $max))
        $y = $GraphH - 1 - ($v / $max) * ($GraphH - 3)
        $pc.Add((New-Object System.Windows.Point $x, $y))
    }
    return , $pc
}

function Set-Graph($row, $values, [double]$max, $values2) {
    $pts = Get-GraphPoints $values $max
    $row.Line.Points = $pts
    $fp = New-Object System.Windows.Media.PointCollection
    foreach ($p in $pts) { $fp.Add($p) }
    if ($pts.Count -gt 0) {
        $fp.Add((New-Object System.Windows.Point $pts[$pts.Count - 1].X, $GraphH))
        $fp.Add((New-Object System.Windows.Point $pts[0].X, $GraphH))
    }
    $row.Fill.Points = $fp
    if ($row.Line2 -and $null -ne $values2) { $row.Line2.Points = Get-GraphPoints $values2 $max }
}

# --- Sampling and rendering ----------------------------------------------------
function Update-Disks {
    foreach ($key in @($script:rows.Keys | Where-Object { $_ -like 'DISK:*' })) {
        $row = $script:rows[$key]
        try {
            $d = New-Object System.IO.DriveInfo $row.Drive
            $total = [double]$d.TotalSize
            $used = $total - [double]$d.TotalFreeSpace
            $frac = if ($total -gt 0) { $used / $total } else { 0 }
            $row.Value.Text = (Format-Bytes $used) + ' / ' + (Format-Bytes $total)
            $row.Bar.Width = [Math]::Max(6, $GraphW * $frac)
            $row.Bar.Background = if ($frac -ge 0.9) { $colDiskFull } else { $colDisk }
            $row.Panel.ToolTip = (Format-Bytes ([double]$d.TotalFreeSpace)) + ' free (' + ('{0:N0}' -f ((1 - $frac) * 100)) + '%)'
        } catch { }
    }
}

function Update-Stats {
    $now = Get-Date

    $cpu = Get-CpuPercent
    Push-Sample 'CPU' $cpu
    $script:last.CPU = '{0:N0}%' -f $cpu

    try {
        $total = [double]$script:ci.TotalPhysicalMemory
        $avail = [double]$script:ci.AvailablePhysicalMemory
        $used = $total - $avail
        $pct = if ($total -gt 0) { 100 * $used / $total } else { 0 }
        Push-Sample 'MEM' $pct
        $script:last.MEM = ('{0:N1} / {1:N1} GB  ({2:N0}%)' -f ($used / 1GB), ($total / 1GB), $pct)
    } catch { }

    $gpu = Get-GpuPercent
    if ($null -ne $gpu) {
        Push-Sample 'GPU' $gpu
        $script:last.GPU = '{0:N0}%' -f $gpu
    } elseif ($script:rows.GPU) {
        Build-UI   # GPU counters went away; drop the row
    }

    $nb = Get-NetBytes
    $down = 0; $up = 0
    if ($script:netPrev) {
        $dt = ($now - $script:netPrevTime).TotalSeconds
        if ($dt -gt 0) {
            $down = [Math]::Max(0, ($nb[0] - $script:netPrev[0]) / $dt)
            $up = [Math]::Max(0, ($nb[1] - $script:netPrev[1]) / $dt)
        }
    }
    $script:netPrev = $nb
    $script:netPrevTime = $now
    Push-Sample 'NETD' $down
    Push-Sample 'NETU' $up
    $script:last.NET = "$DOWN " + (Format-Bytes $down) + '/s   ' + "$UP " + (Format-Bytes $up) + '/s'

    if ($script:bootTime) {
        $span = $now - $script:bootTime
        $script:last.Footer = 'Up ' + $(if ($span.Days -gt 0) { "$($span.Days)d " } else { '' }) + "$($span.Hours)h $($span.Minutes)m"
    }

    if ($now -ge $script:nextDiskUpdate) {
        $script:nextDiskUpdate = $now.AddSeconds(30)
        Update-Disks
    }
    Show-Stats
}

function Show-Stats {
    if ($script:rows.CPU) { $script:rows.CPU.Value.Text = $script:last.CPU; Set-Graph $script:rows.CPU $script:hist.CPU 100 $null }
    if ($script:rows.MEM) { $script:rows.MEM.Value.Text = $script:last.MEM; Set-Graph $script:rows.MEM $script:hist.MEM 100 $null }
    if ($script:rows.GPU) { $script:rows.GPU.Value.Text = $script:last.GPU; Set-Graph $script:rows.GPU $script:hist.GPU 100 $null }
    if ($script:rows.NET) {
        $peak = 100KB
        foreach ($v in $script:hist.NETD) { if ($v -gt $peak) { $peak = $v } }
        foreach ($v in $script:hist.NETU) { if ($v -gt $peak) { $peak = $v } }
        $script:rows.NET.Value.Text = $script:last.NET
        Set-Graph $script:rows.NET $script:hist.NETD ($peak * 1.15) $script:hist.NETU
    }
    $ui.Footer.Text = $script:last.Footer
    $ui.Footer.Visibility = if ($script:last.Footer) { 'Visible' } else { 'Collapsed' }
}

# --- Window position, dragging -------------------------------------------------
$work = [System.Windows.SystemParameters]::WorkArea
$vsLeft = [System.Windows.SystemParameters]::VirtualScreenLeft
$vsTop = [System.Windows.SystemParameters]::VirtualScreenTop
$vsRight = $vsLeft + [System.Windows.SystemParameters]::VirtualScreenWidth
$vsBottom = $vsTop + [System.Windows.SystemParameters]::VirtualScreenHeight

function Set-DefaultPosition {
    # Top-left corner, away from the clock and calendar widgets
    $window.Left = $work.Left + 10
    $window.Top = $work.Top + 10
}

$L = $script:settings.Left; $T = $script:settings.Top
if ($null -ne $L -and $null -ne $T -and $L -ge ($vsLeft - 100) -and $L -le ($vsRight - 100) -and $T -ge ($vsTop - 20) -and $T -le ($vsBottom - 100)) {
    $window.Left = [double]$L; $window.Top = [double]$T
} else {
    Set-DefaultPosition
}
$window.Topmost = [bool]$script:settings.Topmost

$ui.Card.Add_MouseLeftButtonDown({
    try { $window.DragMove() } catch { }
    $script:settings.Left = $window.Left
    $script:settings.Top = $window.Top
    Save-Settings
})

# --- Timer ---------------------------------------------------------------------
$script:nextDiskUpdate = Get-Date
$timer = New-Object System.Windows.Threading.DispatcherTimer
$timer.Add_Tick({
    Test-ThemeChanged
    Update-Stats
})

function Update-Theme {
    Set-ThemeColors
    $sec = [Math]::Max(1, [int]$script:settings.Interval)
    $timer.Interval = [TimeSpan]::FromSeconds($sec)
    Build-UI
    $script:nextDiskUpdate = Get-Date
    Update-Disks
    Show-Stats
}

# --- Context menu --------------------------------------------------------------
$startupLnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'System Monitor Widget.lnk'
$launcherVbs = Join-Path $PSScriptRoot 'Start System Monitor.vbs'

function New-MenuItem([string]$header, [bool]$checkable, [bool]$checked, [scriptblock]$onClick) {
    $mi = New-Object System.Windows.Controls.MenuItem
    $mi.Header = $header
    $mi.IsCheckable = $checkable
    $mi.IsChecked = $checked
    if ($onClick) { $mi.Add_Click($onClick) }
    return $mi
}

function Set-Startup([bool]$enable, [string]$lnkPath, [string]$vbsPath) {
    if ($enable) {
        $sh = New-Object -ComObject WScript.Shell
        $lnk = $sh.CreateShortcut($lnkPath)
        if (Test-Path $vbsPath) {
            $lnk.TargetPath = Join-Path $env:WINDIR 'System32\wscript.exe'
            $lnk.Arguments = "`"$vbsPath`""
        } else {
            $lnk.TargetPath = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
            $lnk.Arguments = "-NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSCommandPath`""
        }
        $lnk.WorkingDirectory = $PSScriptRoot
        $lnk.Save()
    } elseif (Test-Path $lnkPath) {
        Remove-Item $lnkPath -Force
    }
}

$menu = New-Object System.Windows.Controls.ContextMenu

$showMenu = New-MenuItem 'Show' $false $false $null
foreach ($opt in @(@('CPU', 'ShowCPU'), @('Memory', 'ShowMemory'), @('GPU', 'ShowGPU'), @('Network', 'ShowNetwork'), @('Disks', 'ShowDisks'))) {
    $mi = New-MenuItem $opt[0] $true ([bool]$script:settings[$opt[1]]) {
        $script:settings[[string]$this.Tag] = $this.IsChecked
        Save-Settings
        Build-UI
        Update-Disks
        Show-Stats
    }
    $mi.Tag = $opt[1]
    [void]$showMenu.Items.Add($mi)
}
[void]$menu.Items.Add($showMenu)
[void]$menu.Items.Add((New-ChoiceMenu 'Update speed' 'Interval' @(
    @('Every second', 1), @('Every 2 seconds', 2), @('Every 5 seconds', 5))))
[void]$menu.Items.Add((New-MenuItem 'Open Task Manager' $false $false { Start-Process taskmgr.exe }))
[void]$menu.Items.Add((New-Object System.Windows.Controls.Separator))
Add-AppearanceMenus $menu
[void]$menu.Items.Add((New-Object System.Windows.Controls.Separator))
[void]$menu.Items.Add((New-MenuItem 'Always on top' $true ([bool]$script:settings.Topmost) {
    $script:settings.Topmost = $this.IsChecked; $window.Topmost = $this.IsChecked; Save-Settings }))
[void]$menu.Items.Add((New-MenuItem 'Start with Windows' $true (Test-Path $startupLnk) {
    try { Set-Startup $this.IsChecked $startupLnk $launcherVbs }
    catch {
        [System.Windows.MessageBox]::Show("Couldn't update startup setting:`n$($_.Exception.Message)", 'System Monitor') | Out-Null
        $this.IsChecked = Test-Path $startupLnk
    }
}))
[void]$menu.Items.Add((New-MenuItem 'Reset position' $false $false {
    Set-DefaultPosition
    $script:settings.Left = $window.Left; $script:settings.Top = $window.Top; Save-Settings }))
[void]$menu.Items.Add((New-Object System.Windows.Controls.Separator))
[void]$menu.Items.Add((New-MenuItem 'Exit' $false $false { $window.Close() }))
$ui.Card.ContextMenu = $menu

$window.Add_Closing({
    $timer.Stop()
    $script:settings.Left = $window.Left; $script:settings.Top = $window.Top
    Save-Settings
})

Update-Theme
Update-Stats
$timer.Start()
[void]$window.ShowDialog()
try { $script:mutex.ReleaseMutex() } catch { }
