<#
    Windows 11 style Clock + Calendar desktop widget
    -------------------------------------------------
    - Pure PowerShell + WPF, nothing to install.
    - Follows your Windows light/dark theme and accent color.
    - Drag anywhere to move; position is remembered.
    - Right-click for options (24-hour, seconds, always on top, start with Windows, exit).
    - Scroll over the calendar or use the arrows to change month; click the month title to jump back to today.

    Launch it with "Start Clock Widget.vbs" (no console window), or:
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
$script:mutex = [System.Threading.Mutex]::new($true, 'Local\Win11ClockCalendarWidget', [ref]$createdNew)
if (-not $createdNew) { return }

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase

# --- Settings ------------------------------------------------------------------
$settingsDir  = Join-Path $env:APPDATA 'Win11ClockWidget'
$settingsFile = Join-Path $settingsDir 'settings.json'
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

# --- Theme (light/dark + accent from Windows) ----------------------------------
$isLight = $false
try {
    $isLight = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize' -ErrorAction Stop).AppsUseLightTheme -eq 1
} catch { }

$accent = [System.Windows.Media.Color]::FromRgb(0, 120, 212)   # default Windows blue
try {
    $abgr = [int64](Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\DWM' -ErrorAction Stop).AccentColor
    if ($abgr -lt 0) { $abgr += 4294967296 }
    $r = [byte]($abgr -band 0xFF); $g = [byte](($abgr -shr 8) -band 0xFF); $b = [byte](($abgr -shr 16) -band 0xFF)
    $accent = [System.Windows.Media.Color]::FromRgb($r, $g, $b)
} catch { }

$bc = New-Object System.Windows.Media.BrushConverter
function Brush([string]$hex) { $bc.ConvertFromString($hex) }

if ($isLight) {
    $cardBg = Brush '#E6F3F3F3'; $cardBorder = Brush '#22000000'
    $fg = Brush '#FF1B1B1B'; $fgSub = Brush '#B31B1B1B'; $dim = Brush '#591B1B1B'
    $hover = Brush '#14000000'; $divider = Brush '#1A000000'
} else {
    $cardBg = Brush '#E6202020'; $cardBorder = Brush '#26FFFFFF'
    $fg = Brush '#FFFFFFFF'; $fgSub = Brush '#C8FFFFFF'; $dim = Brush '#5CFFFFFF'
    $hover = Brush '#1AFFFFFF'; $divider = Brush '#1FFFFFFF'
}
$accentBrush = New-Object System.Windows.Media.SolidColorBrush $accent
$lum = (0.299 * $accent.R + 0.587 * $accent.G + 0.114 * $accent.B) / 255
$onAccent = if ($lum -gt 0.6) { Brush '#FF000000' } else { Brush '#FFFFFFFF' }

# --- UI ------------------------------------------------------------------------
[xml]$xaml = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Clock" Width="332" SizeToContent="Height"
        WindowStyle="None" AllowsTransparency="True" Background="Transparent"
        ShowInTaskbar="False" ResizeMode="NoResize"
        FontFamily="Segoe UI Variable Display, Segoe UI" UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="IconBtn" TargetType="Button">
      <Setter Property="Width" Value="30"/>
      <Setter Property="Height" Value="30"/>
      <Setter Property="Background" Value="Transparent"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="FontFamily" Value="Segoe Fluent Icons, Segoe MDL2 Assets"/>
      <Setter Property="FontSize" Value="12"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}" CornerRadius="6">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>

  <Border x:Name="Card" Margin="14" CornerRadius="12" BorderThickness="1" Padding="20,16,20,16">
    <Border.Effect>
      <DropShadowEffect BlurRadius="24" ShadowDepth="4" Direction="270" Opacity="0.35"/>
    </Border.Effect>
    <StackPanel>
      <!-- Clock -->
      <StackPanel Orientation="Horizontal">
        <TextBlock x:Name="TimeText" FontSize="52" FontWeight="Light" Text="00:00"/>
        <TextBlock x:Name="SecText" FontSize="22" FontWeight="Light" Margin="4,0,0,10" VerticalAlignment="Bottom" Text=":00"/>
        <TextBlock x:Name="AmPmText" FontSize="16" Margin="8,0,0,12" VerticalAlignment="Bottom" Text="AM"/>
      </StackPanel>
      <TextBlock x:Name="DateText" FontSize="15" Margin="2,0,0,0" Text="Date"/>

      <Border x:Name="Divider" Height="1" Margin="0,14,0,10"/>

      <!-- Calendar header -->
      <Grid Margin="0,0,0,6">
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width="*"/>
          <ColumnDefinition Width="Auto"/>
          <ColumnDefinition Width="Auto"/>
        </Grid.ColumnDefinitions>
        <Button x:Name="MonthBtn" Grid.Column="0" Style="{StaticResource IconBtn}" Width="Auto"
                HorizontalAlignment="Left" FontFamily="Segoe UI Variable Text, Segoe UI" FontSize="14"
                FontWeight="SemiBold" Padding="0" ToolTip="Go to today">
          <TextBlock x:Name="MonthText" Margin="6,0,6,0" Text="Month"/>
        </Button>
        <Button x:Name="PrevBtn" Grid.Column="1" Style="{StaticResource IconBtn}" Content="&#xE70E;" ToolTip="Previous month"/>
        <Button x:Name="NextBtn" Grid.Column="2" Style="{StaticResource IconBtn}" Content="&#xE70D;" ToolTip="Next month"/>
      </Grid>

      <UniformGrid x:Name="DayNames" Columns="7" Margin="0,0,0,2"/>
      <UniformGrid x:Name="DaysGrid" Columns="7" Rows="6" Background="Transparent"/>
    </StackPanel>
  </Border>
</Window>
'@

$window = [Windows.Markup.XamlReader]::Load((New-Object System.Xml.XmlNodeReader $xaml))
$ui = @{}
foreach ($n in 'Card','TimeText','SecText','AmPmText','DateText','Divider','MonthBtn','MonthText','PrevBtn','NextBtn','DayNames','DaysGrid') {
    $ui[$n] = $window.FindName($n)
}

# Apply theme colors
$ui.Card.Background = $cardBg
$ui.Card.BorderBrush = $cardBorder
$ui.Divider.Background = $divider
foreach ($n in 'TimeText','SecText','MonthText') { $ui[$n].Foreground = $fg }
foreach ($n in 'AmPmText','DateText') { $ui[$n].Foreground = $fgSub }
foreach ($btn in $ui.PrevBtn, $ui.NextBtn, $ui.MonthBtn) {
    $btn.Foreground = $fg
    $btn.Add_MouseEnter({ $this.Background = $hover })
    $btn.Add_MouseLeave({ $this.Background = [System.Windows.Media.Brushes]::Transparent })
}

# --- Clock ---------------------------------------------------------------------
$culture = [Globalization.CultureInfo]::CurrentCulture
$script:lastSecond = -1
$script:lastDate = [DateTime]::Today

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

# --- Calendar ------------------------------------------------------------------
$firstDow = [int]$culture.DateTimeFormat.FirstDayOfWeek
$shortNames = $culture.DateTimeFormat.ShortestDayNames
for ($i = 0; $i -lt 7; $i++) {
    $t = New-Object System.Windows.Controls.TextBlock
    $t.Text = $shortNames[($firstDow + $i) % 7]
    $t.HorizontalAlignment = 'Center'
    $t.FontSize = 12
    $t.FontWeight = [System.Windows.FontWeights]::SemiBold
    $t.Foreground = $fgSub
    $t.Margin = New-Object System.Windows.Thickness 0, 4, 0, 4
    [void]$ui.DayNames.Children.Add($t)
}

$script:viewMonth = New-Object DateTime ([DateTime]::Today.Year), ([DateTime]::Today.Month), 1

function Render-Calendar {
    $ui.DaysGrid.Children.Clear()
    $first = $script:viewMonth
    $offset = (([int]$first.DayOfWeek - $firstDow) + 7) % 7
    $start = $first.AddDays(-$offset)
    $today = [DateTime]::Today

    for ($i = 0; $i -lt 42; $i++) {
        $d = $start.AddDays($i)
        $tb = New-Object System.Windows.Controls.TextBlock
        $tb.Text = "$($d.Day)"
        $tb.FontSize = 13
        $tb.HorizontalAlignment = 'Center'
        $tb.VerticalAlignment = 'Center'

        $cell = New-Object System.Windows.Controls.Border
        $cell.Width = 34; $cell.Height = 34
        $cell.CornerRadius = New-Object System.Windows.CornerRadius 17
        $cell.Margin = New-Object System.Windows.Thickness 1
        $cell.Background = [System.Windows.Media.Brushes]::Transparent
        $cell.Child = $tb
        $cell.ToolTip = $d.ToString('D', $culture)

        if ($d -eq $today) {
            $cell.Background = $accentBrush
            $tb.Foreground = $onAccent
            $tb.FontWeight = [System.Windows.FontWeights]::SemiBold
        } else {
            $tb.Foreground = if ($d.Month -eq $first.Month) { $fg } else { $dim }
            $cell.Add_MouseEnter({ $this.Background = $hover })
            $cell.Add_MouseLeave({ $this.Background = [System.Windows.Media.Brushes]::Transparent })
        }
        [void]$ui.DaysGrid.Children.Add($cell)
    }
    $ui.MonthText.Text = $first.ToString('MMMM yyyy', $culture)
}

function Move-Month([int]$delta) {
    $script:viewMonth = $script:viewMonth.AddMonths($delta)
    Render-Calendar
}

$ui.PrevBtn.Add_Click({ Move-Month -1 })
$ui.NextBtn.Add_Click({ Move-Month 1 })
$ui.MonthBtn.Add_Click({
    $script:viewMonth = New-Object DateTime ([DateTime]::Today.Year), ([DateTime]::Today.Month), 1
    Render-Calendar
})
$ui.DaysGrid.Add_MouseWheel({
    param($s, $e)
    if ($e.Delta -gt 0) { Move-Month -1 } else { Move-Month 1 }
    $e.Handled = $true
})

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

# --- Context menu --------------------------------------------------------------
$startupLnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'Clock Widget.lnk'
$launcherVbs = Join-Path $PSScriptRoot 'Start Clock Widget.vbs'

function New-MenuItem([string]$header, [bool]$checkable, [bool]$checked, [scriptblock]$onClick) {
    $mi = New-Object System.Windows.Controls.MenuItem
    $mi.Header = $header
    $mi.IsCheckable = $checkable
    $mi.IsChecked = $checked
    $mi.Add_Click($onClick)
    return $mi
}

$menu = New-Object System.Windows.Controls.ContextMenu
[void]$menu.Items.Add((New-MenuItem '24-hour clock' $true ([bool]$script:settings.Use24h) {
    $script:settings.Use24h = $this.IsChecked; Save-Settings; Update-Clock }))
[void]$menu.Items.Add((New-MenuItem 'Show seconds' $true ([bool]$script:settings.ShowSeconds) {
    $script:settings.ShowSeconds = $this.IsChecked; Save-Settings; Update-Clock }))
[void]$menu.Items.Add((New-MenuItem 'Always on top' $true ([bool]$script:settings.Topmost) {
    $script:settings.Topmost = $this.IsChecked; $window.Topmost = $this.IsChecked; Save-Settings }))
[void]$menu.Items.Add((New-MenuItem 'Start with Windows' $true (Test-Path $startupLnk) {
    try {
        if ($this.IsChecked) {
            $sh = New-Object -ComObject WScript.Shell
            $lnk = $sh.CreateShortcut($startupLnk)
            if (Test-Path $launcherVbs) {
                $lnk.TargetPath = Join-Path $env:WINDIR 'System32\wscript.exe'
                $lnk.Arguments = "`"$launcherVbs`""
            } else {
                $lnk.TargetPath = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
                $lnk.Arguments = "-NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSCommandPath`""
            }
            $lnk.WorkingDirectory = $PSScriptRoot
            $lnk.Save()
        } elseif (Test-Path $startupLnk) {
            Remove-Item $startupLnk -Force
        }
    } catch {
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
    $now = Get-Date
    if ($now.Second -ne $script:lastSecond) {
        $script:lastSecond = $now.Second
        Update-Clock
        if ($now.Date -ne $script:lastDate) {
            # Midnight rollover: follow along if we were showing the current month
            if ($script:viewMonth.Year -eq $script:lastDate.Year -and $script:viewMonth.Month -eq $script:lastDate.Month) {
                $script:viewMonth = New-Object DateTime $now.Year, $now.Month, 1
            }
            $script:lastDate = $now.Date
            Render-Calendar
        }
    }
})

$window.Add_Closing({
    $timer.Stop()
    $script:settings.Left = $window.Left; $script:settings.Top = $window.Top
    Save-Settings
})

Update-Clock
Render-Calendar
$timer.Start()
[void]$window.ShowDialog()
try { $script:mutex.ReleaseMutex() } catch { }
