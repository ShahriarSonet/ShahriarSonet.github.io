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
$script:settings = [ordered]@{ Left = $null; Top = $null; Use24h = $false; ShowSeconds = $true; Topmost = $false }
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

# --- Theme ---------------------------------------------------------------------
$isLight = $false
try {
    $isLight = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize' -ErrorAction Stop).AppsUseLightTheme -eq 1
} catch { }

$bc = New-Object System.Windows.Media.BrushConverter
function Brush([string]$hex) { $bc.ConvertFromString($hex) }

if ($isLight) {
    $cardBg = Brush '#E6F3F3F3'; $cardBorder = Brush '#22000000'
    $fg = Brush '#FF1B1B1B'; $fgSub = Brush '#B31B1B1B'
} else {
    $cardBg = Brush '#E6202020'; $cardBorder = Brush '#26FFFFFF'
    $fg = Brush '#FFFFFFFF'; $fgSub = Brush '#C8FFFFFF'
}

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

$ui.Card.Background = $cardBg
$ui.Card.BorderBrush = $cardBorder
foreach ($n in 'TimeText','SecText') { $ui[$n].Foreground = $fg }
foreach ($n in 'AmPmText','DateText') { $ui[$n].Foreground = $fgSub }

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
