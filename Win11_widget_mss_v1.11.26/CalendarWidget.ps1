<#
    Windows 11 style Calendar desktop widget with events
    ----------------------------------------------------
    - Pure PowerShell + WPF, nothing to install.
    - Shows a month calendar; days with events get a dot. Click a day to see its events.
    - Event sources (right-click > Calendar sources):
        * Classic Outlook desktop app (reads every account signed in to Outlook,
          including a Microsoft 365 school/work account). No admin approval needed.
        * Calendar links (.ics), e.g. a calendar published from Outlook on the web.
    - Follows your Windows light/dark theme and accent color.
    - Drag anywhere to move; position is remembered.

    Launch it with "Start Calendar.vbs" (no console window), or:
        powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File CalendarWidget.ps1
#>

# --- Re-launch in STA mode if needed (WPF requires it) -------------------------
if ([Threading.Thread]::CurrentThread.GetApartmentState() -ne 'STA') {
    Start-Process powershell.exe -WindowStyle Hidden -ArgumentList @(
        '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
    return
}

# --- Single instance -----------------------------------------------------------
$createdNew = $false
$script:mutex = [System.Threading.Mutex]::new($true, 'Local\Win11ClockWidget_Calendar', [ref]$createdNew)
if (-not $createdNew) { return }

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase

$WidgetVersion = '1.5'
$DOT = [string][char]0x00B7      # middle dot
$DASH = [string][char]0x2013     # en dash
$ELLIPSIS = [string][char]0x2026

# --- Settings ------------------------------------------------------------------
$settingsDir  = Join-Path $env:APPDATA 'Win11ClockWidget'
$settingsFile = Join-Path $settingsDir 'calendar.json'
$script:settings = [ordered]@{
    Left = $null; Top = $null; Topmost = $false; Use24h = $false
    UseOutlook = $true; IcsUrls = @(); RefreshMinutes = 10; BgOpacity = 90; Theme = 'System'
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
function Get-IcsUrls { @($script:settings.IcsUrls | Where-Object { $_ -and "$_".Trim() }) }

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
$transparent = [System.Windows.Media.Brushes]::Transparent

# Colors for event sources (first one uses the Windows accent color)
$script:sourcePalette = @($accentBrush, (Brush '#FF00B294'), (Brush '#FFE74856'), (Brush '#FFFFB900'), (Brush '#FF8764B8'))
$script:sourceColors = @{}
function Get-SourceBrush([string]$name) {
    if (-not $script:sourceColors.ContainsKey($name)) {
        $script:sourceColors[$name] = $script:sourcePalette[$script:sourceColors.Count % $script:sourcePalette.Count]
    }
    $script:sourceColors[$name]
}

# =============================================================================
#  Background event fetcher (runs in its own runspace so the UI never freezes)
# =============================================================================
$fetchScript = {
    param([datetime]$RangeStart, [datetime]$RangeEnd, [bool]$UseOutlook, [string[]]$IcsUrls)

    $events  = New-Object System.Collections.Generic.List[object]
    $errors  = New-Object System.Collections.Generic.List[string]
    $sources = New-Object System.Collections.Generic.List[string]
    $notes   = @{}
    $inv = [Globalization.CultureInfo]::InvariantCulture
    $localTz = [TimeZoneInfo]::Local

    function Add-Event($title, [datetime]$start, [datetime]$end, [bool]$allDay, $location, $source) {
        if ($end -lt $start) { $end = $start }
        if ($start -lt $RangeEnd -and ($end -gt $RangeStart -or $start -ge $RangeStart)) {
            $events.Add([pscustomobject]@{
                Title = "$title"; Start = $start; End = $end; AllDay = $allDay; Location = "$location"; Source = "$source"
            })
        }
    }

    # ---------------- Classic Outlook (COM) ----------------
    if ($UseOutlook) {
        try {
            $ol = $null
            try { $ol = [Runtime.InteropServices.Marshal]::GetActiveObject('Outlook.Application') } catch { }
            if (-not $ol) {
                if (-not [Type]::GetTypeFromProgID('Outlook.Application')) {
                    throw "Classic Outlook isn't installed. The new Outlook app can't share events with other programs, so use a calendar link instead."
                }
                $ol = New-Object -ComObject Outlook.Application
            }
            $ns = $ol.GetNamespace('MAPI')

            $folders = New-Object System.Collections.Generic.List[object]
            foreach ($store in $ns.Stores) {
                try {
                    $f = $store.GetDefaultFolder(9)   # olFolderCalendar
                    if ($f) { $folders.Add([pscustomobject]@{ Folder = $f; Name = $store.DisplayName }) }
                } catch { }
            }
            if ($folders.Count -eq 0) { $folders.Add([pscustomobject]@{ Folder = $ns.GetDefaultFolder(9); Name = 'Outlook' }) }

            $seen = @{}
            function Add-OutlookItem($it, [datetime]$st, [datetime]$en, [string]$srcName) {
                if ($st -lt $RangeEnd -and $en -ge $RangeStart) {
                    $key = "$($it.Subject)|$($st.Ticks)"
                    if (-not $seen.ContainsKey($key)) {
                        $seen[$key] = $true
                        Add-Event $it.Subject $st $en ([bool]$it.AllDayEvent) $it.Location $srcName
                        return 1
                    }
                }
                return 0
            }

            foreach ($fo in $folders) {
                try {
                    $added = 0
                    $total = 0
                    try { $total = [int]$fo.Folder.Items.Count } catch { }

                    # Method 1: Outlook's own date filter (fast, expands recurring events)
                    $filters = @(
                        "[Start] < '$($RangeEnd.ToString('g'))' AND [End] > '$($RangeStart.ToString('g'))'",
                        "[Start] < '$($RangeEnd.ToString('MM/dd/yyyy hh:mm tt', $inv))' AND [End] > '$($RangeStart.ToString('MM/dd/yyyy hh:mm tt', $inv))'"
                    )
                    foreach ($filter in $filters) {
                        if ($added -gt 0) { break }
                        try {
                            $items = $fo.Folder.Items
                            $items.Sort('[Start]')
                            $items.IncludeRecurrences = $true
                            $restricted = $items.Restrict($filter)
                            $n = 0
                            $it = $restricted.GetFirst()
                            while ($null -ne $it -and $n -lt 1500) {
                                $n++
                                try {
                                    $ms = $it.MeetingStatus
                                    if ($ms -ne 5 -and $ms -ne 7) {   # skip cancelled meetings
                                        $added += Add-OutlookItem $it ([datetime]$it.Start) ([datetime]$it.End) $fo.Name
                                    }
                                } catch { }
                                $it = $restricted.GetNext()
                            }
                        } catch { }
                    }

                    # Method 2: go through every item ourselves (slower, but doesn't depend on date formats)
                    if ($added -eq 0 -and $total -gt 0) {
                        $items = $fo.Folder.Items
                        $n = 0
                        foreach ($it in $items) {
                            $n++
                            if ($n -gt 5000) { break }
                            try {
                                if ($it.Class -ne 26) { continue }   # 26 = appointment
                                $ms = $it.MeetingStatus
                                if ($ms -eq 5 -or $ms -eq 7) { continue }
                                if (-not $it.IsRecurring) {
                                    $added += Add-OutlookItem $it ([datetime]$it.Start) ([datetime]$it.End) $fo.Name
                                    continue
                                }
                                $pat = $it.GetRecurrencePattern()
                                if ([datetime]$pat.PatternStartDate -ge $RangeEnd) { continue }
                                if (-not $pat.NoEndDate -and [datetime]$pat.PatternEndDate -lt $RangeStart.Date) { continue }
                                $tod = ([datetime]$it.Start).TimeOfDay
                                for ($d = $RangeStart.Date; $d -lt $RangeEnd; $d = $d.AddDays(1)) {
                                    try {
                                        $occ = $pat.GetOccurrence($d + $tod)
                                        if ($occ) { $added += Add-OutlookItem $occ ([datetime]$occ.Start) ([datetime]$occ.End) $fo.Name }
                                    } catch { }   # no occurrence on this day
                                }
                            } catch { }
                        }
                    }

                    if (-not $sources.Contains($fo.Name)) { $sources.Add($fo.Name) }
                    if ($total -eq 0) {
                        $notes[$fo.Name] = "this Outlook calendar is empty. Open Outlook and check that it shows your events."
                    } else {
                        $notes[$fo.Name] = "$total item$(if ($total -ne 1) { 's' }) in this Outlook calendar"
                    }
                } catch {
                    $errors.Add("Outlook ($($fo.Name)): $($_.Exception.Message)")
                }
            }
            if ($sources.Count -eq 0) { $sources.Add('Outlook') }
        } catch {
            $errors.Add("Outlook: $($_.Exception.Message)")
        }
    }

    # ---------------- Calendar links (.ics) ----------------
    $tzCache = @{}
    $ianaMap = @{
        'Asia/Dhaka' = 'Bangladesh Standard Time'; 'Asia/Kolkata' = 'India Standard Time'; 'Asia/Calcutta' = 'India Standard Time'
        'America/New_York' = 'Eastern Standard Time'; 'America/Chicago' = 'Central Standard Time'
        'America/Denver' = 'Mountain Standard Time'; 'America/Phoenix' = 'US Mountain Standard Time'
        'America/Los_Angeles' = 'Pacific Standard Time'; 'America/Toronto' = 'Eastern Standard Time'
        'Europe/London' = 'GMT Standard Time'; 'Europe/Dublin' = 'GMT Standard Time'
        'Europe/Berlin' = 'W. Europe Standard Time'; 'Europe/Amsterdam' = 'W. Europe Standard Time'
        'Europe/Paris' = 'Romance Standard Time'; 'Europe/Madrid' = 'Romance Standard Time'
        'Asia/Tokyo' = 'Tokyo Standard Time'; 'Asia/Singapore' = 'Singapore Standard Time'
        'Asia/Dubai' = 'Arabian Standard Time'; 'Australia/Sydney' = 'AUS Eastern Standard Time'
        'Etc/UTC' = 'UTC'; 'UTC' = 'UTC'; 'Etc/GMT' = 'UTC'; 'GMT' = 'UTC'
    }

    function Get-Tz([string]$tzid) {
        if (-not $tzid) { return $null }
        $tzid = $tzid.Trim('"').Trim()
        if ($tzCache.ContainsKey($tzid)) { return $tzCache[$tzid] }
        $tz = $null
        try { $tz = [TimeZoneInfo]::FindSystemTimeZoneById($tzid) } catch { }
        if (-not $tz -and $ianaMap.ContainsKey($tzid)) { try { $tz = [TimeZoneInfo]::FindSystemTimeZoneById($ianaMap[$tzid]) } catch { } }
        if (-not $tz) {
            $tz = [TimeZoneInfo]::GetSystemTimeZones() | Where-Object { $_.DisplayName -eq $tzid -or $_.StandardName -eq $tzid } | Select-Object -First 1
        }
        $tzCache[$tzid] = $tz
        return $tz
    }

    function ConvertFrom-IcsDate([string]$value, $params) {
        $value = "$value".Trim()
        if ($value -match '^\d{8}$') {
            return @{ Wall = [datetime]::ParseExact($value, 'yyyyMMdd', $inv); Tz = $null; AllDay = $true }
        }
        if ($value -match '^(\d{8}T\d{4}(?:\d{2})?)(Z?)$') {
            $core = $matches[1]; $isUtc = $matches[2] -eq 'Z'
            if ($core.Length -eq 13) { $core += '00' }
            $dt = [datetime]::ParseExact($core, "yyyyMMdd'T'HHmmss", $inv)
            if ($isUtc) { return @{ Wall = $dt; Tz = [TimeZoneInfo]::Utc; AllDay = $false } }
            $tzid = $null; if ($params) { $tzid = $params['TZID'] }
            return @{ Wall = $dt; Tz = (Get-Tz $tzid); AllDay = $false }
        }
        return $null
    }

    function Convert-Wall([datetime]$wall, $fromTz, $toTz) {
        if (-not $fromTz -or -not $toTz) { return $wall }
        try { return [TimeZoneInfo]::ConvertTime([datetime]::SpecifyKind($wall, 'Unspecified'), $fromTz, $toTz) } catch { return $wall }
    }

    function Get-LocalStart($d) {
        if ($d.AllDay) { return $d.Wall }
        return (Convert-Wall $d.Wall $d.Tz $localTz)
    }

    function ConvertFrom-IcsDuration([string]$v) {
        if ($v -match '^([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$') {
            $ts = [TimeSpan]::new(([int]$matches[3] + 7 * [int]$matches[2]), [int]$matches[4], [int]$matches[5], [int]$matches[6])
            if ($matches[1] -eq '-') { $ts = $ts.Negate() }
            return $ts
        }
        return [TimeSpan]::Zero
    }

    function Get-IcsText([string]$s) {
        if (-not $s) { return '' }
        return ($s -replace '\\[nN]', ' ' -replace '\\([,;:"\\])', '$1').Trim()
    }

    function Get-MonthDays([datetime]$ms, $byDay, $byMonthDay, [int]$defaultDay) {
        $dim = [DateTime]::DaysInMonth($ms.Year, $ms.Month)
        $res = New-Object System.Collections.Generic.List[datetime]
        if (@($byDay).Count -gt 0) {
            foreach ($b in $byDay) {
                $first = $ms.AddDays(($b.D - [int]$ms.DayOfWeek + 7) % 7)
                $all = @()
                for ($x = $first; $x.Month -eq $ms.Month; $x = $x.AddDays(7)) { $all += $x }
                if ($b.N -gt 0) { if ($b.N -le $all.Count) { $res.Add($all[$b.N - 1]) } }
                elseif ($b.N -lt 0) { if (-$b.N -le $all.Count) { $res.Add($all[$all.Count + $b.N]) } }
                else { foreach ($x in $all) { $res.Add($x) } }
            }
        } elseif (@($byMonthDay).Count -gt 0) {
            foreach ($md in $byMonthDay) {
                $dd = if ($md -lt 0) { $dim + $md + 1 } else { $md }
                if ($dd -ge 1 -and $dd -le $dim) { $res.Add($ms.AddDays($dd - 1)) }
            }
        } elseif ($defaultDay -le $dim) {
            $res.Add($ms.AddDays($defaultDay - 1))
        }
        return , $res
    }

    function Expand-Rrule($ds, [string]$rule, $ex, $ov, [string]$uid, [TimeSpan]$dur, $title, $loc, $src) {
        $r = @{}
        foreach ($kv in $rule.Split(';')) {
            $a = $kv.Split('=', 2)
            if ($a.Count -eq 2) { $r[$a[0].Trim().ToUpperInvariant()] = $a[1].Trim().ToUpperInvariant() }
        }
        $freq = $r['FREQ']
        $startLocal = Get-LocalStart $ds
        if ($freq -notin @('DAILY', 'WEEKLY', 'MONTHLY', 'YEARLY')) {
            Add-Event $title $startLocal ($startLocal + $dur) $ds.AllDay $loc $src
            return
        }
        $interval = 1; if ($r['INTERVAL']) { $interval = [Math]::Max(1, [int]$r['INTERVAL']) }
        $count = [int]::MaxValue; if ($r['COUNT']) { $count = [int]$r['COUNT'] }

        $base = $ds.Wall; $tod = $base.TimeOfDay; $baseDate = $base.Date
        $srcTz = if ($ds.AllDay) { $null } else { $ds.Tz }
        $wallTz = if ($srcTz) { $srcTz } else { $localTz }

        $until = [datetime]::MaxValue
        if ($r['UNTIL']) {
            $u = ConvertFrom-IcsDate $r['UNTIL'] $null
            if ($u) {
                if ($u.AllDay) { $until = $u.Wall.AddDays(1).AddTicks(-1) }
                elseif ($u.Tz) { $until = Convert-Wall $u.Wall $u.Tz $wallTz }
                else { $until = $u.Wall }
            }
        }

        $dowMap = @{ SU = 0; MO = 1; TU = 2; WE = 3; TH = 4; FR = 5; SA = 6 }
        $byDay = @()
        if ($r['BYDAY']) {
            foreach ($t in $r['BYDAY'].Split(',')) {
                if ($t.Trim() -match '^([+-]?\d+)?(SU|MO|TU|WE|TH|FR|SA)$') {
                    $nth = 0; if ($matches[1]) { $nth = [int]$matches[1] }
                    $byDay += [pscustomobject]@{ N = $nth; D = $dowMap[$matches[2]] }
                }
            }
        }
        $byMonthDay = @(); if ($r['BYMONTHDAY']) { $byMonthDay = @($r['BYMONTHDAY'].Split(',') | ForEach-Object { [int]$_ }) }
        $byMonth = @(); if ($r['BYMONTH']) { $byMonth = @($r['BYMONTH'].Split(',') | ForEach-Object { [int]$_ }) }
        $wkst = 1; if ($r['WKST'] -and $dowMap.ContainsKey($r['WKST'])) { $wkst = $dowMap[$r['WKST']] }

        $rsWall = Convert-Wall $RangeStart $localTz $wallTz
        $reWall = (Convert-Wall $RangeEnd $localTz $wallTz).AddDays(31)

        # Skip ahead to near the visible range (only safe when COUNT isn't used)
        $k0 = 0
        if ($count -eq [int]::MaxValue) {
            $gap = ($rsWall - $baseDate).TotalDays
            if ($gap -gt 0) {
                $months = ($rsWall.Year - $baseDate.Year) * 12 + $rsWall.Month - $baseDate.Month
                if ($freq -eq 'DAILY')   { $k0 = [Math]::Floor(($gap - 1) / $interval) }
                if ($freq -eq 'WEEKLY')  { $k0 = [Math]::Floor(($gap - 8) / (7 * $interval)) }
                if ($freq -eq 'MONTHLY') { $k0 = [Math]::Floor(($months - 1) / $interval) }
                if ($freq -eq 'YEARLY')  { $k0 = [Math]::Floor(($rsWall.Year - $baseDate.Year - 1) / $interval) }
                if ($k0 -lt 0) { $k0 = 0 }
            }
        }
        $k0 = [int]$k0

        $weekStart0 = $baseDate.AddDays(-(([int]$baseDate.DayOfWeek - $wkst + 7) % 7))
        $monthStart0 = New-Object DateTime $baseDate.Year, $baseDate.Month, 1
        $emitted = 0

        for ($k = $k0; $k -lt $k0 + 3000; $k++) {
            $cands = New-Object System.Collections.Generic.List[datetime]
            $periodStart = $null
            if ($freq -eq 'DAILY') {
                $d = $baseDate.AddDays($k * $interval); $periodStart = $d
                if ($byDay.Count -eq 0 -or @($byDay | Where-Object { $_.D -eq [int]$d.DayOfWeek }).Count -gt 0) { $cands.Add($d) }
            } elseif ($freq -eq 'WEEKLY') {
                $ws = $weekStart0.AddDays(7 * $k * $interval); $periodStart = $ws
                $days = if ($byDay.Count -gt 0) { @($byDay | ForEach-Object { $_.D }) } else { @([int]$baseDate.DayOfWeek) }
                foreach ($dw in $days) { $cands.Add($ws.AddDays(($dw - $wkst + 7) % 7)) }
            } elseif ($freq -eq 'MONTHLY') {
                $mstart = $monthStart0.AddMonths($k * $interval); $periodStart = $mstart
                foreach ($d in (Get-MonthDays $mstart $byDay $byMonthDay $baseDate.Day)) { $cands.Add($d) }
            } else {
                $y = $baseDate.Year + $k * $interval
                if ($y -gt 9000) { break }
                $periodStart = New-Object DateTime $y, 1, 1
                $monthsList = if ($byMonth.Count -gt 0) { $byMonth } else { @($baseDate.Month) }
                foreach ($mo in $monthsList) {
                    $mstart = New-Object DateTime $y, $mo, 1
                    foreach ($d in (Get-MonthDays $mstart $byDay $byMonthDay $baseDate.Day)) { $cands.Add($d) }
                }
            }
            if ($periodStart -gt $reWall) { break }
            if ($byMonth.Count -gt 0 -and $freq -ne 'YEARLY') {
                $filtered = New-Object System.Collections.Generic.List[datetime]
                foreach ($c in $cands) { if ($byMonth -contains $c.Month) { $filtered.Add($c) } }
                $cands = $filtered
            }
            $cands.Sort()

            $stop = $false
            foreach ($cd in $cands) {
                $occ = $cd + $tod
                if ($occ -lt $base) { continue }
                if ($occ -gt $until) { $stop = $true; break }
                $emitted++
                if ($emitted -gt $count) { $stop = $true; break }
                $local = if ($srcTz) { Convert-Wall $occ $srcTz $localTz } else { $occ }
                if ($local -ge $RangeEnd) { $stop = $true; break }
                $key = $local.ToString('yyyyMMddHHmm')
                if ($ex.ContainsKey($key) -or $ov.ContainsKey("$uid|$key")) { continue }
                Add-Event $title $local ($local + $dur) $ds.AllDay $loc $src
            }
            if ($stop) { break }
        }
    }

    $reLine  = [regex]'^([A-Za-z0-9-]+)((?:;[A-Za-z0-9-]+=(?:"[^"]*"|[^;:"]*)(?:,(?:"[^"]*"|[^;:"]*))*)*):(.*)$'
    $reParam = [regex]';([A-Za-z0-9-]+)=((?:"[^"]*"|[^;:"]*)(?:,(?:"[^"]*"|[^;:"]*))*)'

    function Read-Ics([string]$text, [string]$srcName) {
        $text = $text -replace "\r?\n[ \t]", ''
        $vevents = New-Object System.Collections.Generic.List[object]
        $cur = $null; $skip = 0
        foreach ($rawLine in ($text -split "\r?\n")) {
            $line = $rawLine.TrimEnd()
            if ($line -eq 'BEGIN:VEVENT') { $cur = @{ EXDATE = New-Object System.Collections.Generic.List[object] }; $skip = 0; continue }
            if ($null -eq $cur) { continue }
            if ($line -eq 'END:VEVENT') { $vevents.Add($cur); $cur = $null; continue }
            if ($line -like 'BEGIN:*') { $skip++; continue }
            if ($line -like 'END:*') { if ($skip -gt 0) { $skip-- }; continue }
            if ($skip -gt 0) { continue }
            $m = $reLine.Match($line)
            if (-not $m.Success) { continue }
            $name = $m.Groups[1].Value.ToUpperInvariant()
            $params = @{}
            foreach ($pm in $reParam.Matches($m.Groups[2].Value)) {
                $params[$pm.Groups[1].Value.ToUpperInvariant()] = $pm.Groups[2].Value.Trim('"')
            }
            $entry = @{ V = $m.Groups[3].Value; P = $params }
            if ($name -eq 'EXDATE') { $cur.EXDATE.Add($entry) } else { $cur[$name] = $entry }
        }

        # Single-instance overrides of recurring events (RECURRENCE-ID)
        $ov = @{}
        foreach ($ev in $vevents) {
            if ($ev['RECURRENCE-ID']) {
                $rid = ConvertFrom-IcsDate $ev['RECURRENCE-ID'].V $ev['RECURRENCE-ID'].P
                if ($rid) { $ov["$($ev['UID'].V)|$((Get-LocalStart $rid).ToString('yyyyMMddHHmm'))"] = $true }
            }
        }

        foreach ($ev in $vevents) {
            try {
                $dsE = $ev['DTSTART']; if (-not $dsE) { continue }
                $ds = ConvertFrom-IcsDate $dsE.V $dsE.P; if (-not $ds) { continue }
                if ("$($ev['STATUS'].V)".Trim() -eq 'CANCELLED') { continue }
                $title = Get-IcsText "$($ev['SUMMARY'].V)"; if (-not $title) { $title = '(No title)' }
                $loc = Get-IcsText "$($ev['LOCATION'].V)"
                $startLocal = Get-LocalStart $ds

                $dur = [TimeSpan]::Zero
                if ($ev['DTEND']) {
                    $de = ConvertFrom-IcsDate $ev['DTEND'].V $ev['DTEND'].P
                    if ($de) { $dur = (Get-LocalStart $de) - $startLocal }
                } elseif ($ev['DURATION']) {
                    $dur = ConvertFrom-IcsDuration $ev['DURATION'].V.Trim()
                } elseif ($ds.AllDay) {
                    $dur = [TimeSpan]::FromDays(1)
                }
                if ($dur -lt [TimeSpan]::Zero) { $dur = [TimeSpan]::Zero }

                if ($ev['RRULE'] -and -not $ev['RECURRENCE-ID']) {
                    $ex = @{}
                    foreach ($x in $ev.EXDATE) {
                        foreach ($v in $x.V.Split(',')) {
                            $xd = ConvertFrom-IcsDate $v $x.P
                            if ($xd) { $ex[(Get-LocalStart $xd).ToString('yyyyMMddHHmm')] = $true }
                        }
                    }
                    Expand-Rrule $ds $ev['RRULE'].V $ex $ov "$($ev['UID'].V)" $dur $title $loc $srcName
                } else {
                    Add-Event $title $startLocal ($startLocal + $dur) $ds.AllDay $loc $srcName
                }
            } catch { }
        }
    }

    try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }
    try { [Net.ServicePointManager]::Expect100Continue = $false } catch { }

    # Some servers and school/office network proxies reject PowerShell's default web
    # request (for example with "417 Expectation Failed"), so try several ways.
    function Get-UrlText([string]$u) {
        $fails = New-Object System.Collections.Generic.List[string]
        $browserUA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 Edg/124.0'
        $attempts = @(
            @{ UA = $browserUA; Proxy = $true },
            @{ UA = $browserUA; Proxy = $false },
            @{ UA = $null; Proxy = $true }
        )
        foreach ($a in $attempts) {
            try {
                $req = [System.Net.HttpWebRequest]([System.Net.WebRequest]::Create($u))
                $req.Method = 'GET'
                $req.ServicePoint.Expect100Continue = $false
                $req.AllowAutoRedirect = $true
                $req.Accept = 'text/calendar, text/plain, */*'
                $req.AutomaticDecompression = [System.Net.DecompressionMethods]::GZip -bor [System.Net.DecompressionMethods]::Deflate
                $req.Timeout = 30000
                if ($a.UA) { $req.UserAgent = $a.UA }
                if (-not $a.Proxy) { $req.Proxy = $null }
                $resp = $req.GetResponse()
                try {
                    $sr = New-Object System.IO.StreamReader($resp.GetResponseStream(), [System.Text.Encoding]::UTF8)
                    return $sr.ReadToEnd()
                } finally { $resp.Close() }
            } catch {
                $ex = $_.Exception
                while ($ex.InnerException) { $ex = $ex.InnerException }
                if (-not $fails.Contains($ex.Message)) { $fails.Add($ex.Message) }
            }
        }
        # Last resort: curl.exe, which ships with Windows 10 and 11
        $curl = Join-Path $env:WINDIR 'System32\curl.exe'
        if (Test-Path $curl) {
            $tmp = [System.IO.Path]::GetTempFileName()
            try {
                $out = & $curl --silent --show-error --location --fail --max-time 30 --user-agent $browserUA --output $tmp $u 2>&1
                if ($LASTEXITCODE -eq 0) { return [System.IO.File]::ReadAllText($tmp, [System.Text.Encoding]::UTF8) }
                $fails.Add("curl: $(($out | Out-String).Trim())")
            } finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
        }
        throw ($fails -join ' / ')
    }

    $i = 0
    foreach ($url in @($IcsUrls)) {
        $i++
        if (-not $url) { continue }
        try {
            $u = $url.Trim() -replace '^webcal://', 'https://'
            # Outlook gives an HTML link and an ICS link; the HTML one only works in a browser
            $u = $u -replace '/calendar\.html(\?|$)', '/calendar.ics$1' -replace '/reachcalendar\.html(\?|$)', '/reachcalendar.ics$1'
            $text = Get-UrlText $u
            if ($text -notmatch 'BEGIN:VCALENDAR') {
                if ($text -match '<html') { throw "the link opens a web page, not a calendar file. Use the ICS link (ends in .ics), not the HTML link." }
                throw "the link didn't return a calendar (.ics) file."
            }
            $calName = "Calendar $i"
            if ($text -match '(?m)^X-WR-CALNAME:(.+?)\r?$') { $calName = (Get-IcsText $matches[1]) }
            Read-Ics $text $calName
            $sources.Add($calName)
        } catch {
            $errors.Add("Calendar link $i couldn't be downloaded: $($_.Exception.Message)")
        }
    }

    # Report how many events each source gave, so it's easy to see which account was read
    $summary = New-Object System.Collections.Generic.List[string]
    foreach ($src in $sources) {
        $cnt = @($events | Where-Object { $_.Source -eq $src }).Count
        $line = "$src`: $cnt event$(if ($cnt -ne 1) { 's' }) this view"
        if ($notes.ContainsKey($src)) { $line += " ($($notes[$src]))" }
        $summary.Add($line)
    }
    $sources = $summary

    [pscustomobject]@{ Events = $events.ToArray(); Errors = $errors.ToArray(); Sources = $sources.ToArray() }
}

# =============================================================================
#  UI
# =============================================================================
[xml]$xaml = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Calendar" Width="332" SizeToContent="Height"
        WindowStyle="None" AllowsTransparency="True" Background="Transparent"
        ShowInTaskbar="False" ResizeMode="NoResize"
        FontFamily="Segoe UI Variable Text, Segoe UI" UseLayoutRounding="True">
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
            <Border Background="{TemplateBinding Background}" CornerRadius="6">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>

  <Border x:Name="Card" Margin="14" CornerRadius="12" BorderThickness="1" Padding="20,14,20,14">
    <Border.Effect>
      <DropShadowEffect BlurRadius="24" ShadowDepth="4" Direction="270" Opacity="0.35"/>
    </Border.Effect>
    <StackPanel>
      <Grid Margin="0,0,0,6">
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width="*"/>
          <ColumnDefinition Width="Auto"/>
          <ColumnDefinition Width="Auto"/>
        </Grid.ColumnDefinitions>
        <Button x:Name="MonthBtn" Grid.Column="0" Style="{StaticResource IconBtn}" Width="Auto"
                HorizontalAlignment="Left" FontFamily="Segoe UI Variable Text, Segoe UI" FontSize="14"
                FontWeight="SemiBold" ToolTip="Go to today">
          <TextBlock x:Name="MonthText" Margin="6,0,6,0" Text="Month"/>
        </Button>
        <Button x:Name="PrevBtn" Grid.Column="1" Style="{StaticResource IconBtn}" Content="&#xE70E;" ToolTip="Previous month"/>
        <Button x:Name="NextBtn" Grid.Column="2" Style="{StaticResource IconBtn}" Content="&#xE70D;" ToolTip="Next month"/>
      </Grid>

      <UniformGrid x:Name="DayNames" Columns="7" Margin="0,0,0,2"/>
      <UniformGrid x:Name="DaysGrid" Columns="7" Rows="6" Background="Transparent"/>

      <Border x:Name="Divider" Height="1" Margin="0,10,0,10"/>

      <TextBlock x:Name="AgendaHeader" FontSize="14" FontWeight="SemiBold" Margin="2,0,0,6" Text="Today"/>
      <ScrollViewer x:Name="AgendaScroll" MaxHeight="216" VerticalScrollBarVisibility="Hidden" HorizontalScrollBarVisibility="Disabled">
        <StackPanel x:Name="AgendaList"/>
      </ScrollViewer>

      <TextBlock x:Name="StatusText" FontSize="11" Margin="2,10,0,0" TextWrapping="Wrap" Text=""/>
    </StackPanel>
  </Border>
</Window>
'@

$window = [Windows.Markup.XamlReader]::Load((New-Object System.Xml.XmlNodeReader $xaml))
$ui = @{}
foreach ($n in 'Card','MonthBtn','MonthText','PrevBtn','NextBtn','DayNames','DaysGrid','Divider','AgendaHeader','AgendaScroll','AgendaList','StatusText') {
    $ui[$n] = $window.FindName($n)
}

function Set-StaticColors {
    $ui.Card.Background = $cardBg
    $ui.Card.BorderBrush = $cardBorder
    $ui.Card.Effect = New-CardShadow
    $ui.Divider.Background = $divider
    $ui.MonthText.Foreground = $fg
    $ui.AgendaHeader.Foreground = $fg
    $ui.StatusText.Foreground = $dim
    foreach ($btn in $ui.PrevBtn, $ui.NextBtn, $ui.MonthBtn) { $btn.Foreground = $fg }
    foreach ($t in $ui.DayNames.Children) { $t.Foreground = $fgSub }
}
Set-StaticColors
foreach ($btn in $ui.PrevBtn, $ui.NextBtn, $ui.MonthBtn) {
    $btn.Add_MouseEnter({ $this.Background = $hover })
    $btn.Add_MouseLeave({ $this.Background = $transparent })
}

# --- State ---------------------------------------------------------------------
$culture = [Globalization.CultureInfo]::CurrentCulture
$firstDow = [int]$culture.DateTimeFormat.FirstDayOfWeek
$script:viewMonth = New-Object DateTime ([DateTime]::Today.Year), ([DateTime]::Today.Month), 1
$script:selected = [DateTime]::Today
$script:lastDate = [DateTime]::Today
$script:lastMinute = -1
$script:eventsByDay = @{}
$script:fetchedMonths = @{}
$script:fetch = $null
$script:fetchPending = $false
$script:nextRefresh = (Get-Date).AddMinutes([Math]::Max(1, [int]$script:settings.RefreshMinutes))

function Get-GridStart([datetime]$month) {
    $off = (([int]$month.DayOfWeek - $firstDow) + 7) % 7
    $month.AddDays(-$off)
}
function Get-DayKey([datetime]$d) { $d.ToString('yyyy-MM-dd') }
function Format-Time([datetime]$t) {
    if ($script:settings.Use24h) { $t.ToString('HH:mm') } else { $t.ToString('h:mm tt', $culture) }
}
function Get-DayEvents([datetime]$day) {
    $list = $script:eventsByDay[(Get-DayKey $day)]
    if (-not $list) { return @() }
    @($list | Sort-Object @{ Expression = { if ($_.AllDay) { 0 } else { 1 } } }, Start, Title)
}

# --- Calendar grid -------------------------------------------------------------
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

function Render-Calendar {
    $ui.DaysGrid.Children.Clear()
    $first = $script:viewMonth
    $start = Get-GridStart $first
    $today = [DateTime]::Today

    for ($i = 0; $i -lt 42; $i++) {
        $d = $start.AddDays($i)
        $isToday = ($d -eq $today)
        $isSelected = ($d -eq $script:selected)
        $hasEvents = @(Get-DayEvents $d).Count -gt 0

        $tb = New-Object System.Windows.Controls.TextBlock
        $tb.Text = "$($d.Day)"
        $tb.FontSize = 13
        $tb.HorizontalAlignment = 'Center'
        $tb.VerticalAlignment = 'Center'

        $dotEl = New-Object System.Windows.Shapes.Ellipse
        $dotEl.Width = 4; $dotEl.Height = 4
        $dotEl.HorizontalAlignment = 'Center'
        $dotEl.VerticalAlignment = 'Bottom'
        $dotEl.Margin = New-Object System.Windows.Thickness 0, 0, 0, 4
        $dotEl.Visibility = if ($hasEvents) { 'Visible' } else { 'Hidden' }

        $g = New-Object System.Windows.Controls.Grid
        [void]$g.Children.Add($tb)
        [void]$g.Children.Add($dotEl)

        $cell = New-Object System.Windows.Controls.Border
        $cell.Width = 34; $cell.Height = 34
        $cell.CornerRadius = New-Object System.Windows.CornerRadius 17
        $cell.Margin = New-Object System.Windows.Thickness 1
        $cell.Background = $transparent
        $cell.Cursor = [System.Windows.Input.Cursors]::Hand
        $cell.Tag = $d
        $cell.Child = $g

        if ($isToday) {
            $cell.Background = $accentBrush
            $tb.Foreground = $onAccent
            $tb.FontWeight = [System.Windows.FontWeights]::SemiBold
            $dotEl.Fill = $onAccent
        } else {
            $tb.Foreground = if ($d.Month -eq $first.Month) { $fg } else { $dim }
            $dotEl.Fill = $accentBrush
            if ($isSelected) {
                $cell.BorderBrush = $accentBrush
                $cell.BorderThickness = New-Object System.Windows.Thickness 1.5
            }
            $cell.Add_MouseEnter({ $this.Background = $hover })
            $cell.Add_MouseLeave({ $this.Background = $transparent })
        }

        $cell.Add_MouseLeftButtonDown({
            param($s, $e)
            $script:selected = [datetime]$this.Tag
            if ($script:selected.Month -ne $script:viewMonth.Month -or $script:selected.Year -ne $script:viewMonth.Year) {
                $script:viewMonth = New-Object DateTime $script:selected.Year, $script:selected.Month, 1
                Ensure-Fetched
            }
            Render-Calendar
            Render-Agenda
            $e.Handled = $true
        })
        [void]$ui.DaysGrid.Children.Add($cell)
    }
    $ui.MonthText.Text = $first.ToString('MMMM yyyy', $culture)
}

# --- Agenda --------------------------------------------------------------------
function New-Text([string]$text, [double]$size, $brush, [bool]$bold) {
    $t = New-Object System.Windows.Controls.TextBlock
    $t.Text = $text
    $t.FontSize = $size
    $t.Foreground = $brush
    $t.TextTrimming = 'CharacterEllipsis'
    if ($bold) { $t.FontWeight = [System.Windows.FontWeights]::SemiBold }
    return $t
}

function Render-Agenda {
    $ui.AgendaList.Children.Clear()
    $day = $script:selected
    $today = [DateTime]::Today
    if ($day -eq $today) { $hdr = 'Today ' + $DOT + ' ' + $day.ToString('MMMM d', $culture) }
    elseif ($day -eq $today.AddDays(1)) { $hdr = 'Tomorrow ' + $DOT + ' ' + $day.ToString('MMMM d', $culture) }
    else { $hdr = $day.ToString('dddd, MMMM d', $culture) }
    $ui.AgendaHeader.Text = $hdr

    $evs = @(Get-DayEvents $day)
    if ($evs.Count -eq 0) {
        $monthKey = $day.ToString('yyyy-MM')
        $msg = if ($script:fetch -and -not $script:fetchedMonths.ContainsKey($monthKey)) { 'Loading' + $ELLIPSIS } else { 'No events' }
        $t = New-Text $msg 13 $dim $false
        $t.Margin = New-Object System.Windows.Thickness 2, 2, 0, 4
        [void]$ui.AgendaList.Children.Add($t)
        return
    }

    $now = Get-Date
    $dayEnd = $day.AddDays(1)
    foreach ($ev in $evs) {
        if ($ev.AllDay) {
            $when = 'All day'
        } else {
            $startsToday = $ev.Start -ge $day
            $endsToday = $ev.End -le $dayEnd
            if ($startsToday -and $endsToday) {
                $when = if ($ev.End -gt $ev.Start) { (Format-Time $ev.Start) + ' ' + $DASH + ' ' + (Format-Time $ev.End) } else { Format-Time $ev.Start }
            } elseif ($startsToday) { $when = 'From ' + (Format-Time $ev.Start) }
            elseif ($endsToday) { $when = 'Until ' + (Format-Time $ev.End) }
            else { $when = 'All day' }
        }
        $sub = $when
        if ($ev.Location) { $sub = $sub + '  ' + $DOT + '  ' + $ev.Location }

        $row = New-Object System.Windows.Controls.Grid
        $row.Margin = New-Object System.Windows.Thickness 0, 3, 0, 3
        $c0 = New-Object System.Windows.Controls.ColumnDefinition; $c0.Width = [System.Windows.GridLength]::Auto
        $c1 = New-Object System.Windows.Controls.ColumnDefinition
        [void]$row.ColumnDefinitions.Add($c0); [void]$row.ColumnDefinitions.Add($c1)

        $bar = New-Object System.Windows.Controls.Border
        $bar.Width = 3
        $bar.CornerRadius = New-Object System.Windows.CornerRadius 1.5
        $bar.Background = Get-SourceBrush $ev.Source
        $bar.Margin = New-Object System.Windows.Thickness 0, 2, 10, 2

        $sp = New-Object System.Windows.Controls.StackPanel
        [System.Windows.Controls.Grid]::SetColumn($sp, 1)
        [void]$sp.Children.Add((New-Text $ev.Title 13 $fg $true))
        [void]$sp.Children.Add((New-Text $sub 12 $fgSub $false))

        [void]$row.Children.Add($bar)
        [void]$row.Children.Add($sp)
        $row.ToolTip = $ev.Title + "`n" + $sub + "`n" + $ev.Source
        if (-not $ev.AllDay -and $ev.End -lt $now -and $ev.End -gt $ev.Start) { $row.Opacity = 0.5 }
        [void]$ui.AgendaList.Children.Add($row)
    }
}

# --- Fetching ------------------------------------------------------------------
function Set-Status([string]$text, [string]$tip) {
    $ui.StatusText.Text = $text
    $ui.StatusText.ToolTip = if ($tip) { $tip } else { $null }
}

function Start-Fetch {
    $urls = Get-IcsUrls
    if (-not $script:settings.UseOutlook -and $urls.Count -eq 0) {
        Set-Status ('No calendar connected ' + $DOT + ' right-click to set up') $null
        return
    }
    if ($script:fetch) { $script:fetchPending = $true; return }

    $rs = Get-GridStart $script:viewMonth
    $re = $rs.AddDays(42)
    $rsp = [System.Management.Automation.Runspaces.RunspaceFactory]::CreateRunspace()
    $rsp.ApartmentState = 'STA'
    $rsp.Open()
    $ps = [PowerShell]::Create()
    $ps.Runspace = $rsp
    [void]$ps.AddScript($fetchScript.ToString()).AddArgument($rs).AddArgument($re).AddArgument([bool]$script:settings.UseOutlook).AddArgument([string[]]$urls)
    $script:fetch = @{ PS = $ps; Handle = $ps.BeginInvoke(); Start = $rs; End = $re; Month = $script:viewMonth }
    if (-not $script:lastSync) { Set-Status ('Syncing' + $ELLIPSIS + '  v' + $WidgetVersion) $null }
}

function Ensure-Fetched {
    if (-not $script:fetchedMonths.ContainsKey($script:viewMonth.ToString('yyyy-MM'))) { Start-Fetch }
}

function Complete-Fetch {
    $f = $script:fetch
    $script:fetch = $null
    $res = $null; $failMsg = $null
    try {
        $out = $f.PS.EndInvoke($f.Handle)
        $res = $out | Select-Object -Last 1
        if (-not $res -and $f.PS.Streams.Error.Count -gt 0) { $failMsg = $f.PS.Streams.Error[0].ToString() }
    } catch { $failMsg = $_.Exception.Message }
    try { $f.PS.Runspace.Dispose(); $f.PS.Dispose() } catch { }

    if (-not $res) {
        Set-Status ('Sync failed: ' + $failMsg) $failMsg
    } else {
        # Replace events in the fetched range with the new results
        for ($d = $f.Start; $d -lt $f.End; $d = $d.AddDays(1)) { $script:eventsByDay.Remove((Get-DayKey $d)) }
        foreach ($ev in @($res.Events)) {
            $d = $ev.Start.Date
            $last = if ($ev.End -gt $ev.Start) { $ev.End.AddTicks(-1).Date } else { $ev.Start.Date }
            $n = 0
            while ($d -le $last -and $n -lt 62) {
                $k = Get-DayKey $d
                if (-not $script:eventsByDay.ContainsKey($k)) { $script:eventsByDay[$k] = New-Object System.Collections.Generic.List[object] }
                $list = $script:eventsByDay[$k]
                $dupe = $false
                foreach ($x in $list) { if ($x.Title -eq $ev.Title -and $x.Start -eq $ev.Start) { $dupe = $true; break } }
                if (-not $dupe) { $list.Add($ev) }
                $d = $d.AddDays(1); $n++
            }
        }
        $script:fetchedMonths[$f.Month.ToString('yyyy-MM')] = $true
        $script:lastSync = Get-Date

        $errs = @($res.Errors)
        $srcs = @($res.Sources)
        $lines = @('Updated ' + (Format-Time $script:lastSync) + '  ' + $DOT + '  v' + $WidgetVersion) + $srcs + $errs
        Set-Status ($lines -join "`n") ($lines -join "`n")
    }
    Render-Calendar
    Render-Agenda
    if ($script:fetchPending) { $script:fetchPending = $false; Start-Fetch }
}

function Update-All {
    $script:fetchedMonths = @{}
    $script:nextRefresh = (Get-Date).AddMinutes([Math]::Max(1, [int]$script:settings.RefreshMinutes))
    Start-Fetch
}

# --- Navigation ----------------------------------------------------------------
function Move-Month([int]$delta) {
    $script:viewMonth = $script:viewMonth.AddMonths($delta)
    Render-Calendar
    Ensure-Fetched
}
$ui.PrevBtn.Add_Click({ Move-Month -1 })
$ui.NextBtn.Add_Click({ Move-Month 1 })
$ui.MonthBtn.Add_Click({
    $script:viewMonth = New-Object DateTime ([DateTime]::Today.Year), ([DateTime]::Today.Month), 1
    $script:selected = [DateTime]::Today
    Render-Calendar
    Render-Agenda
    Ensure-Fetched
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
    # Sits just below the default spot of the Clock widget
    $window.Left = $work.Right - $window.Width - 10
    $window.Top = $work.Top + 160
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

function Update-Theme {
    Set-ThemeColors
    $script:sourcePalette[0] = $accentBrush
    $script:sourceColors = @{}
    Set-StaticColors
    Render-Calendar
    Render-Agenda
}

# --- Context menu --------------------------------------------------------------
$startupLnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'Calendar Widget.lnk'
$launcherVbs = Join-Path $PSScriptRoot 'Start Calendar.vbs'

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

$icsHelp = @"
To show events from your school (Microsoft 365) account with a calendar link:

1. Go to outlook.office.com and sign in with your school account.
2. Open Settings (gear icon) > Calendar > Shared calendars.
3. Under "Publish a calendar", pick your Calendar and "Can view all details", then click Publish.
4. Copy the ICS link, then right-click this widget > Calendar sources > Add calendar link.

If there is no "Publish a calendar" section, your school has turned publishing off.
In that case use the classic Outlook desktop app signed in to your school account,
and keep "Read events from classic Outlook" turned on.
"@

$menu = New-Object System.Windows.Controls.ContextMenu

$srcMenu = New-MenuItem 'Calendar sources' $false $false $null
[void]$srcMenu.Items.Add((New-MenuItem 'Read events from classic Outlook' $true ([bool]$script:settings.UseOutlook) {
    $script:settings.UseOutlook = $this.IsChecked; Save-Settings; Update-All }))
[void]$srcMenu.Items.Add((New-MenuItem ('Add calendar link (ICS)' + $ELLIPSIS) $false $false {
    Add-Type -AssemblyName Microsoft.VisualBasic
    $url = [Microsoft.VisualBasic.Interaction]::InputBox(
        "Paste a calendar link (ends in .ics, or starts with webcal://).`n`nRight-click > Calendar sources > How to get a link, if you need help.",
        'Calendar Widget', '')
    if ($url) {
        $url = $url.Trim()
        if ($url -notmatch '^(https?|webcal)://') {
            [System.Windows.MessageBox]::Show("That doesn't look like a link. It should start with https:// or webcal://", 'Calendar Widget') | Out-Null
            return
        }
        $script:settings.IcsUrls = @(Get-IcsUrls) + $url
        Save-Settings
        Update-All
    }
}))
[void]$srcMenu.Items.Add((New-MenuItem 'Remove all calendar links' $false $false {
    if ((Get-IcsUrls).Count -eq 0) { return }
    $ans = [System.Windows.MessageBox]::Show("Remove these calendar links?`n`n" + ((Get-IcsUrls) -join "`n"), 'Calendar Widget', 'YesNo')
    if ($ans -eq 'Yes') {
        $script:settings.IcsUrls = @()
        Save-Settings
        $script:eventsByDay = @{}
        Update-All
    }
}))
[void]$srcMenu.Items.Add((New-Object System.Windows.Controls.Separator))
[void]$srcMenu.Items.Add((New-MenuItem 'How to get a link from my school account' $false $false {
    [System.Windows.MessageBox]::Show($icsHelp, 'Calendar Widget') | Out-Null }))
[void]$menu.Items.Add($srcMenu)

[void]$menu.Items.Add((New-MenuItem 'Refresh now' $false $false { Update-All }))
[void]$menu.Items.Add((New-Object System.Windows.Controls.Separator))
Add-AppearanceMenus $menu
[void]$menu.Items.Add((New-MenuItem '24-hour times' $true ([bool]$script:settings.Use24h) {
    $script:settings.Use24h = $this.IsChecked; Save-Settings; Render-Agenda }))
[void]$menu.Items.Add((New-MenuItem 'Always on top' $true ([bool]$script:settings.Topmost) {
    $script:settings.Topmost = $this.IsChecked; $window.Topmost = $this.IsChecked; Save-Settings }))
[void]$menu.Items.Add((New-MenuItem 'Start with Windows' $true (Test-Path $startupLnk) {
    try { Set-Startup $this.IsChecked $startupLnk $launcherVbs }
    catch {
        [System.Windows.MessageBox]::Show("Couldn't update startup setting:`n$($_.Exception.Message)", 'Calendar Widget') | Out-Null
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
$timer.Interval = [TimeSpan]::FromMilliseconds(500)
$timer.Add_Tick({
    Test-ThemeChanged
    if ($script:fetch -and $script:fetch.Handle.IsCompleted) { Complete-Fetch }

    $now = Get-Date
    if ($now.Date -ne $script:lastDate) {
        # Midnight: move "today" along
        if ($script:selected -eq $script:lastDate) { $script:selected = $now.Date }
        if ($script:viewMonth.Year -eq $script:lastDate.Year -and $script:viewMonth.Month -eq $script:lastDate.Month) {
            $script:viewMonth = New-Object DateTime $now.Year, $now.Month, 1
        }
        $script:lastDate = $now.Date
        Render-Calendar
        Render-Agenda
        Update-All
    } elseif ($now.Minute -ne $script:lastMinute) {
        $script:lastMinute = $now.Minute
        Render-Agenda   # dims events that have finished
    }
    if ($now -ge $script:nextRefresh) { Update-All }
})

$window.Add_Closing({
    $timer.Stop()
    $script:settings.Left = $window.Left; $script:settings.Top = $window.Top
    Save-Settings
    if ($script:fetch) { try { [void]$script:fetch.PS.BeginStop($null, $null) } catch { } }
})

Render-Calendar
Render-Agenda
Start-Fetch
$timer.Start()
[void]$window.ShowDialog()
try { $script:mutex.ReleaseMutex() } catch { }
