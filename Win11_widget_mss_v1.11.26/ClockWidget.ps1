<#
    Windows 11 style Clock desktop widget
    -------------------------------------
    - Pure PowerShell + WPF, nothing to install.
    - Follows your Windows light/dark theme.
    - Drag anywhere to move; position is remembered.
    - Right-click for options (24-hour, seconds, always on top, start with Windows, exit).

    Launch it with "Start Clock.vbs" (no console window), or:
        powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File ClockWidget.ps1
#>

# --- Re-launch in STA mode if needed (WPF requires it) -------------------------
if ([Threading.Thread]::CurrentThread.GetApartmentState() -ne 'STA') {
    Start-Process powershell.exe -WindowStyle Hidden -ArgumentList @(
        '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
    return
}

# --- Single instance -----------------------------------------------------------
$createdNew = $false
$script:mutex = [System.Threading.Mutex]::new($true, 'Local\Win11ClockWidget_Clock', [ref]$createdNew)
if (-not $createdNew) { return }

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase

# --- Settings ------------------------------------------------------------------
$settingsDir  = Join-Path $env:APPDATA 'Win11ClockWidget'
$settingsFile = Join-Path $settingsDir 'clock.json'
$script:settings = [ordered]@{ Left = $null; Top = $null; Use24h = $false; ShowSeconds = $true; Topmost = $false; BgOpacity = 90; Theme = 'System' }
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

# --- UI ------------------------------------------------------------------------
[xml]$xaml = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Clock" Width="332" SizeToContent="Height"
        WindowStyle="None" AllowsTransparency="True" Background="Transparent"
        ShowInTaskbar="False" ResizeMode="NoResize"
        FontFamily="Segoe UI Variable Display, Segoe UI" UseLayoutRounding="True">
  <Border x:Name="Card" Margin="14" CornerRadius="12" BorderThickness="1" Padding="20,14,20,18">
    <Border.Effect>
      <DropShadowEffect BlurRadius="24" ShadowDepth="4" Direction="270" Opacity="0.35"/>
    </Border.Effect>
    <StackPanel>
      <StackPanel Orientation="Horizontal">
        <TextBlock x:Name="TimeText" FontSize="52" FontWeight="Light" Text="00:00"/>
        <TextBlock x:Name="SecText" FontSize="22" FontWeight="Light" Margin="4,0,0,10" VerticalAlignment="Bottom" Text=":00"/>
        <TextBlock x:Name="AmPmText" FontSize="16" Margin="8,0,0,12" VerticalAlignment="Bottom" Text="AM"/>
      </StackPanel>
      <TextBlock x:Name="DateText" FontSize="15" Margin="2,0,0,0" Text="Date"/>
    </StackPanel>
  </Border>
</Window>
'@

$window = [Windows.Markup.XamlReader]::Load((New-Object System.Xml.XmlNodeReader $xaml))
$ui = @{}
foreach ($n in 'Card','TimeText','SecText','AmPmText','DateText') { $ui[$n] = $window.FindName($n) }

function Update-Theme {
    Set-ThemeColors
    $ui.Card.Background = $cardBg
    $ui.Card.BorderBrush = $cardBorder
    $ui.Card.Effect = New-CardShadow
    foreach ($n in 'TimeText','SecText') { $ui[$n].Foreground = $fg }
    foreach ($n in 'AmPmText','DateText') { $ui[$n].Foreground = $fgSub }
}
Update-Theme

# --- Clock ---------------------------------------------------------------------
$culture = [Globalization.CultureInfo]::CurrentCulture
$script:lastSecond = -1

function Update-Clock {
    $now = Get-Date
    if ($script:settings.Use24h) {
        $ui.TimeText.Text = $now.ToString('HH:mm')
        $ui.AmPmText.Visibility = 'Collapsed'
    } else {
        $ui.TimeText.Text = $now.ToString('h:mm')
        $ui.AmPmText.Text = $now.ToString('tt', [Globalization.CultureInfo]::InvariantCulture)
        $ui.AmPmText.Visibility = 'Visible'
    }
    $ui.SecText.Text = $now.ToString(':ss')
    $ui.SecText.Visibility = if ($script:settings.ShowSeconds) { 'Visible' } else { 'Collapsed' }
    $ui.DateText.Text = $now.ToString('dddd, MMMM d, yyyy', $culture)
}

# --- Window position, dragging -------------------------------------------------
$work = [System.Windows.SystemParameters]::WorkArea
$vsLeft = [System.Windows.SystemParameters]::VirtualScreenLeft
$vsTop = [System.Windows.SystemParameters]::VirtualScreenTop
$vsRight = $vsLeft + [System.Windows.SystemParameters]::VirtualScreenWidth
$vsBottom = $vsTop + [System.Windows.SystemParameters]::VirtualScreenHeight

function Set-DefaultPosition {
    $window.Left = $work.Right - $window.Width - 10
    $window.Top = $work.Top + 10
}

$L = $script:settings.Left; $T = $script:settings.Top
if ($null -ne $L -and $null -ne $T -and $L -ge ($vsLeft - 100) -and $L -le ($vsRight - 100) -and $T -ge ($vsTop - 20) -and $T -le ($vsBottom - 60)) {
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

# --- Context menu --------------------------------------------------------------
$startupLnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'Clock Widget.lnk'
$launcherVbs = Join-Path $PSScriptRoot 'Start Clock.vbs'

function New-MenuItem([string]$header, [bool]$checkable, [bool]$checked, [scriptblock]$onClick) {
    $mi = New-Object System.Windows.Controls.MenuItem
    $mi.Header = $header
    $mi.IsCheckable = $checkable
    $mi.IsChecked = $checked
    $mi.Add_Click($onClick)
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
[void]$menu.Items.Add((New-MenuItem '24-hour clock' $true ([bool]$script:settings.Use24h) {
    $script:settings.Use24h = $this.IsChecked; Save-Settings; Update-Clock }))
[void]$menu.Items.Add((New-MenuItem 'Show seconds' $true ([bool]$script:settings.ShowSeconds) {
    $script:settings.ShowSeconds = $this.IsChecked; Save-Settings; Update-Clock }))
Add-AppearanceMenus $menu
[void]$menu.Items.Add((New-Object System.Windows.Controls.Separator))
[void]$menu.Items.Add((New-MenuItem 'Always on top' $true ([bool]$script:settings.Topmost) {
    $script:settings.Topmost = $this.IsChecked; $window.Topmost = $this.IsChecked; Save-Settings }))
[void]$menu.Items.Add((New-MenuItem 'Start with Windows' $true (Test-Path $startupLnk) {
    try { Set-Startup $this.IsChecked $startupLnk $launcherVbs }
    catch {
        [System.Windows.MessageBox]::Show("Couldn't update startup setting:`n$($_.Exception.Message)", 'Clock Widget') | Out-Null
        $this.IsChecked = Test-Path $startupLnk
    }
}))
[void]$menu.Items.Add((New-MenuItem 'Reset position' $false $false {
    Set-DefaultPosition
    $script:settings.Left = $window.Left; $script:settings.Top = $window.Top; Save-Settings }))
[void]$menu.Items.Add((New-Object System.Windows.Controls.Separator))
[void]$menu.Items.Add((New-MenuItem 'Exit' $false $false { $window.Close() }))
$ui.Card.ContextMenu = $menu

# --- Timer ---------------------------------------------------------------------
$timer = New-Object System.Windows.Threading.DispatcherTimer
$timer.Interval = [TimeSpan]::FromMilliseconds(200)
$timer.Add_Tick({
    Test-ThemeChanged
    $s = (Get-Date).Second
    if ($s -ne $script:lastSecond) { $script:lastSecond = $s; Update-Clock }
})

$window.Add_Closing({
    $timer.Stop()
    $script:settings.Left = $window.Left; $script:settings.Top = $window.Top
    Save-Settings
})

Update-Clock
$timer.Start()
[void]$window.ShowDialog()
try { $script:mutex.ReleaseMutex() } catch { }
