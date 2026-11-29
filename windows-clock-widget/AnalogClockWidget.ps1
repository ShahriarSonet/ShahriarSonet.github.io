<#
    Windows 11 style Analog Clock desktop widget
    --------------------------------------------
    - Pure PowerShell + WPF, nothing to install.
    - Round clock face that follows your Windows light/dark theme; the second hand uses your accent color.
    - Drag anywhere to move; position is remembered.
    - Right-click for options: size, smooth/ticking second hand, numbers, date, always on top,
      start with Windows, exit.

    Launch it with "Start Analog Clock.vbs" (no console window), or:
        powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File AnalogClockWidget.ps1
#>

# --- Re-launch in STA mode if needed (WPF requires it) -------------------------
if ([Threading.Thread]::CurrentThread.GetApartmentState() -ne 'STA') {
    Start-Process powershell.exe -WindowStyle Hidden -ArgumentList @(
        '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
    return
}

# --- Single instance -----------------------------------------------------------
$createdNew = $false
$script:mutex = [System.Threading.Mutex]::new($true, 'Local\Win11ClockWidget_Analog', [ref]$createdNew)
if (-not $createdNew) { return }

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase

# --- Settings ------------------------------------------------------------------
$settingsDir  = Join-Path $env:APPDATA 'Win11ClockWidget'
$settingsFile = Join-Path $settingsDir 'analog.json'
$script:settings = [ordered]@{
    Left = $null; Top = $null; Topmost = $false
    Size = 200; ShowSeconds = $true; SmoothSeconds = $true; ShowNumbers = $true; ShowDate = $true; BgOpacity = 90; Theme = 'System'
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

# --- Window --------------------------------------------------------------------
[xml]$xaml = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Analog Clock" SizeToContent="WidthAndHeight"
        WindowStyle="None" AllowsTransparency="True" Background="Transparent"
        ShowInTaskbar="False" ResizeMode="NoResize"
        FontFamily="Segoe UI Variable Display, Segoe UI">
  <Grid x:Name="Root" Margin="18">
    <Canvas x:Name="Face"/>
  </Grid>
</Window>
'@
$window = [Windows.Markup.XamlReader]::Load((New-Object System.Xml.XmlNodeReader $xaml))
$root = $window.FindName('Root')
$canvas = $window.FindName('Face')
$culture = [Globalization.CultureInfo]::CurrentCulture

# --- Drawing helpers -----------------------------------------------------------
function New-Line([double]$x1, [double]$y1, [double]$x2, [double]$y2, $brush, [double]$thickness) {
    $l = New-Object System.Windows.Shapes.Line
    $l.X1 = $x1; $l.Y1 = $y1; $l.X2 = $x2; $l.Y2 = $y2
    $l.Stroke = $brush
    $l.StrokeThickness = $thickness
    $l.StrokeStartLineCap = 'Round'
    $l.StrokeEndLineCap = 'Round'
    return $l
}

function New-Dot([double]$cx, [double]$cy, [double]$diameter, $brush) {
    $e = New-Object System.Windows.Shapes.Ellipse
    $e.Width = $diameter; $e.Height = $diameter
    $e.Fill = $brush
    [System.Windows.Controls.Canvas]::SetLeft($e, $cx - $diameter / 2)
    [System.Windows.Controls.Canvas]::SetTop($e, $cy - $diameter / 2)
    return $e
}

function New-Hand([double]$c, [double]$tail, [double]$length, $brush, [double]$thickness) {
    # Drawn pointing at 12 o'clock, rotated around the center
    $l = New-Line $c ($c + $tail) $c ($c - $length) $brush $thickness
    $rt = New-Object System.Windows.Media.RotateTransform 0, $c, $c
    $l.RenderTransform = $rt
    return @{ Line = $l; Rotate = $rt }
}

function Build-Face {
    $canvas.Children.Clear()
    $D = [double]$script:settings.Size
    $c = $D / 2
    $canvas.Width = $D; $canvas.Height = $D

    # Face
    $face = New-Object System.Windows.Shapes.Ellipse
    $face.Width = $D; $face.Height = $D
    $face.Fill = $cardBg
    $face.Stroke = $cardBorder
    $face.StrokeThickness = 1
    $canvas.Effect = New-CardShadow   # shadows the face, or just the ticks and hands when the background is clear
    [void]$canvas.Children.Add($face)

    # Minute and hour ticks
    $pad = $D * 0.045
    for ($i = 0; $i -lt 60; $i++) {
        $major = ($i % 5 -eq 0)
        $len = if ($major) { $D * 0.065 } else { $D * 0.03 }
        $th = if ($major) { [Math]::Max(1.5, $D * 0.013) } else { [Math]::Max(1, $D * 0.006) }
        $br = if ($major) { $fg } else { $dim }
        $tick = New-Line $c $pad $c ($pad + $len) $br $th
        $tick.RenderTransform = New-Object System.Windows.Media.RotateTransform ($i * 6), $c, $c
        [void]$canvas.Children.Add($tick)
    }

    # Hour numbers
    if ($script:settings.ShowNumbers) {
        $r = $c - $D * 0.19
        $fs = [Math]::Round($D * 0.085)
        for ($h = 1; $h -le 12; $h++) {
            $a = $h * 30 * [Math]::PI / 180
            $x = $c + $r * [Math]::Sin($a)
            $y = $c - $r * [Math]::Cos($a)
            $t = New-Object System.Windows.Controls.TextBlock
            $t.Text = "$h"
            $t.FontSize = $fs
            $t.Foreground = $fg
            $t.Width = $fs * 2
            $t.TextAlignment = 'Center'
            [System.Windows.Controls.Canvas]::SetLeft($t, $x - $fs)
            [System.Windows.Controls.Canvas]::SetTop($t, $y - $fs * 0.68)
            [void]$canvas.Children.Add($t)
        }
    }

    # Date (like a watch complication)
    $script:dateText = $null
    if ($script:settings.ShowDate) {
        $fs = [Math]::Max(9, [Math]::Round($D * 0.06))
        $t = New-Object System.Windows.Controls.TextBlock
        $t.FontSize = $fs
        $t.FontWeight = [System.Windows.FontWeights]::SemiBold
        $t.Foreground = $fgSub
        $t.Width = $D * 0.5
        $t.TextAlignment = 'Center'
        [System.Windows.Controls.Canvas]::SetLeft($t, $c - $D * 0.25)
        [System.Windows.Controls.Canvas]::SetTop($t, $c + $D * 0.15)
        [void]$canvas.Children.Add($t)
        $script:dateText = $t
    }

    # Hands
    $script:hourHand = New-Hand $c ($D * 0.05) ($D * 0.25) $fg ([Math]::Max(3, $D * 0.03))
    $script:minuteHand = New-Hand $c ($D * 0.05) ($D * 0.37) $fg ([Math]::Max(2, $D * 0.02))
    [void]$canvas.Children.Add($script:hourHand.Line)
    [void]$canvas.Children.Add($script:minuteHand.Line)
    $script:secondHand = $null
    if ($script:settings.ShowSeconds) {
        $script:secondHand = New-Hand $c ($D * 0.11) ($D * 0.41) $accentBrush ([Math]::Max(1, $D * 0.008))
        [void]$canvas.Children.Add($script:secondHand.Line)
    }

    # Center cap
    [void]$canvas.Children.Add((New-Dot $c $c ($D * 0.055) $fg))
    $capColor = if ($script:settings.ShowSeconds) { $accentBrush } else { $cardBg }
    [void]$canvas.Children.Add((New-Dot $c $c ($D * 0.025) $capColor))

    $script:lastSecond = -1
    Update-Hands
}

function Update-Theme {
    Set-ThemeColors
    Build-Face
}

function Update-Hands {
    $now = Get-Date
    $sec = if ($script:settings.SmoothSeconds) { $now.Second + $now.Millisecond / 1000.0 } else { [double]$now.Second }
    $min = $now.Minute + $sec / 60.0
    $hr = ($now.Hour % 12) + $min / 60.0
    $script:hourHand.Rotate.Angle = $hr * 30
    $script:minuteHand.Rotate.Angle = $min * 6
    if ($script:secondHand) { $script:secondHand.Rotate.Angle = $sec * 6 }
    if ($script:dateText) {
        $script:dateText.Text = $now.ToString('ddd d', $culture).ToUpper()
    }
    $root.ToolTip = $now.ToString('D', $culture)
}

# --- Window position, dragging -------------------------------------------------
$work = [System.Windows.SystemParameters]::WorkArea
$vsLeft = [System.Windows.SystemParameters]::VirtualScreenLeft
$vsTop = [System.Windows.SystemParameters]::VirtualScreenTop
$vsRight = $vsLeft + [System.Windows.SystemParameters]::VirtualScreenWidth
$vsBottom = $vsTop + [System.Windows.SystemParameters]::VirtualScreenHeight

function Set-DefaultPosition {
    # To the left of the Clock / Calendar widgets' default spot
    $window.Left = $work.Right - 332 - ([double]$script:settings.Size + 36) - 10
    $window.Top = $work.Top + 10
}

$L = $script:settings.Left; $T = $script:settings.Top
if ($null -ne $L -and $null -ne $T -and $L -ge ($vsLeft - 100) -and $L -le ($vsRight - 100) -and $T -ge ($vsTop - 20) -and $T -le ($vsBottom - 100)) {
    $window.Left = [double]$L; $window.Top = [double]$T
} else {
    Set-DefaultPosition
}
$window.Topmost = [bool]$script:settings.Topmost

$root.Add_MouseLeftButtonDown({
    try { $window.DragMove() } catch { }
    $script:settings.Left = $window.Left
    $script:settings.Top = $window.Top
    Save-Settings
})

# --- Context menu --------------------------------------------------------------
$startupLnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'Analog Clock Widget.lnk'
$launcherVbs = Join-Path $PSScriptRoot 'Start Analog Clock.vbs'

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

$sizeMenu = New-MenuItem 'Size' $false $false $null
$script:sizeItems = @()
foreach ($opt in @(@('Small', 150), @('Medium', 200), @('Large', 260), @('Extra large', 340))) {
    $mi = New-MenuItem $opt[0] $true ([int]$script:settings.Size -eq $opt[1]) {
        $script:settings.Size = [int]$this.Tag
        foreach ($x in $script:sizeItems) { $x.IsChecked = ($x -eq $this) }
        Save-Settings
        Build-Face
    }
    $mi.Tag = $opt[1]
    $script:sizeItems += $mi
    [void]$sizeMenu.Items.Add($mi)
}
[void]$menu.Items.Add($sizeMenu)

[void]$menu.Items.Add((New-MenuItem 'Second hand' $true ([bool]$script:settings.ShowSeconds) {
    $script:settings.ShowSeconds = $this.IsChecked; Save-Settings; Build-Face; Set-TimerSpeed }))
[void]$menu.Items.Add((New-MenuItem 'Smooth second hand' $true ([bool]$script:settings.SmoothSeconds) {
    $script:settings.SmoothSeconds = $this.IsChecked; Save-Settings; Set-TimerSpeed; Update-Hands }))
[void]$menu.Items.Add((New-MenuItem 'Show numbers' $true ([bool]$script:settings.ShowNumbers) {
    $script:settings.ShowNumbers = $this.IsChecked; Save-Settings; Build-Face }))
[void]$menu.Items.Add((New-MenuItem 'Show date' $true ([bool]$script:settings.ShowDate) {
    $script:settings.ShowDate = $this.IsChecked; Save-Settings; Build-Face }))
[void]$menu.Items.Add((New-Object System.Windows.Controls.Separator))
Add-AppearanceMenus $menu
[void]$menu.Items.Add((New-Object System.Windows.Controls.Separator))
[void]$menu.Items.Add((New-MenuItem 'Always on top' $true ([bool]$script:settings.Topmost) {
    $script:settings.Topmost = $this.IsChecked; $window.Topmost = $this.IsChecked; Save-Settings }))
[void]$menu.Items.Add((New-MenuItem 'Start with Windows' $true (Test-Path $startupLnk) {
    try { Set-Startup $this.IsChecked $startupLnk $launcherVbs }
    catch {
        [System.Windows.MessageBox]::Show("Couldn't update startup setting:`n$($_.Exception.Message)", 'Analog Clock') | Out-Null
        $this.IsChecked = Test-Path $startupLnk
    }
}))
[void]$menu.Items.Add((New-MenuItem 'Reset position' $false $false {
    Set-DefaultPosition
    $script:settings.Left = $window.Left; $script:settings.Top = $window.Top; Save-Settings }))
[void]$menu.Items.Add((New-Object System.Windows.Controls.Separator))
[void]$menu.Items.Add((New-MenuItem 'Exit' $false $false { $window.Close() }))
$root.ContextMenu = $menu

# --- Timer ---------------------------------------------------------------------
$timer = New-Object System.Windows.Threading.DispatcherTimer
function Set-TimerSpeed {
    # Smooth sweep needs frequent updates; a ticking hand only needs a few per second
    $ms = if ($script:settings.SmoothSeconds -and $script:settings.ShowSeconds) { 40 } else { 200 }
    $timer.Interval = [TimeSpan]::FromMilliseconds($ms)
}
$timer.Add_Tick({
    Test-ThemeChanged
    if ($script:settings.SmoothSeconds -and $script:settings.ShowSeconds) { Update-Hands; return }
    $s = (Get-Date).Second
    if ($s -ne $script:lastSecond) { $script:lastSecond = $s; Update-Hands }
})

$window.Add_Closing({
    $timer.Stop()
    $script:settings.Left = $window.Left; $script:settings.Top = $window.Top
    Save-Settings
})

Build-Face
Set-TimerSpeed
$timer.Start()
[void]$window.ShowDialog()
try { $script:mutex.ReleaseMutex() } catch { }
