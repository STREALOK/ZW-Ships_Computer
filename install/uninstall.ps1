# uninstall.ps1 - removes the ship's computer, asking about each part first. Your own things are kept unless you say otherwise.
# Started by UNINSTALL.bat, which runs a copy of this file from Windows' temporary folder.
# As the program it removes only the files the kit shipped and you have not changed (install\shipped-files.txt holds
# each file's fingerprint) and the exact downloads its installer made (install\manifest.json). A kit file you changed
# counts as yours and is kept. It never removes a whole folder that could also hold your own files.
#   -DryRun     list what would be removed and kept; remove nothing
# For tests only: -Answers "program=y,plugin=n,clips=n,voices=n,memory=n,settings=n,cachelogs=n,home=n,token=n,go=yes,obs=skip",
#   -HomeDir (must end in ZW-ShipsComputer), -ObservatoryDir, -NoAdmin (never asks Windows for permission).
# Exit codes: 0 done, 1 you stopped it (or no answer could be read), 2 refused (not its folder), 3 done, some items left.
[CmdletBinding(PositionalBinding = $false)]
param(
    [string]$Kit = (Split-Path -Parent $PSScriptRoot),
    [string]$HomeDir = (Join-Path $env:LOCALAPPDATA 'ZW-ShipsComputer'),
    [string]$ObservatoryDir = '',
    [string]$Answers = '',
    [switch]$DryRun,
    [switch]$NoAdmin
)
$ErrorActionPreference = 'Continue'
function Say($t) { Write-Host $t }
function Refuse($why) { Say "Refused: $why"; Say 'Nothing was changed.'; exit 2 }

# 0. only ever the ship's computer's own folder, on this PC
if ($Kit.StartsWith('\\')) { Refuse 'the folder is on a network path; run it on the PC that holds the folder.' }
$Kit = (Resolve-Path -LiteralPath $Kit -ErrorAction SilentlyContinue).ProviderPath
if ($Kit) { $Kit = $Kit.TrimEnd('\') }
$shellFolders = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('MyDocuments'), $env:USERPROFILE,
                  (Join-Path $env:USERPROFILE 'Downloads'), $env:OneDrive) | Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') }
if (-not $Kit -or $Kit.StartsWith('\\') -or $Kit.Length -le 3 -or ($shellFolders -contains $Kit)) { Refuse "this is not a folder it can uninstall from: $Kit (not a drive, your Desktop, Documents, Downloads or OneDrive)." }
$shipList = Join-Path $Kit 'install\shipped-files.txt'
if (-not (Test-Path -LiteralPath (Join-Path $Kit 'INSTALL.bat')) -or -not (Test-Path -LiteralPath (Join-Path $Kit 'app\ships_computer.py')) -or -not (Test-Path -LiteralPath $shipList)) {
    Refuse "this does not look like the ship's computer's own folder: $Kit (it must hold INSTALL.bat, app\ships_computer.py and install\shipped-files.txt)."
}
$HomeDir = $HomeDir.TrimEnd('\')
if ((Split-Path -Leaf $HomeDir) -ne 'ZW-ShipsComputer') { Refuse "its folder in your user files must be called ZW-ShipsComputer, not $HomeDir." }

$given = @{}
foreach ($kv in ($Answers -split ',')) { if ($kv -match '^\s*(\w+)\s*=\s*(\S+)\s*$') { $given[$Matches[1]] = $Matches[2].ToLower() } }
function Ask($key, $question, $defaultYes) {
    if ($given.ContainsKey($key)) { return ($given[$key] -in @('y', 'yes')) }
    $hint = if ($defaultYes) { '[Y/n, Enter = yes]' } else { '[y/N, Enter = no]' }
    $a = Read-Host "$question $hint"
    if ($null -eq $a) { Say 'No answer could be read (is it running without a window to type in?). Stopped; nothing was removed.'; exit 1 }
    if ([string]::IsNullOrWhiteSpace($a)) { return $defaultYes }
    return ($a.Trim().ToLower() -in @('y', 'yes'))
}
function Nice($bytes) { if ($bytes -ge 1GB) { '{0:N1} GB' -f ($bytes / 1GB) } else { '{0:N0} MB' -f ($bytes / 1MB) } }
function Size-Of($paths) {
    $sum = [double]0
    foreach ($p in $paths) {
        if ($p -and (Test-Path -LiteralPath $p)) {
            $i = Get-Item -LiteralPath $p -Force
            if ($i.PSIsContainer) { $sum += (Get-ChildItem -LiteralPath $p -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum } else { $sum += $i.Length }
        }
    }
    return $sum
}
function Fingerprint($p) {
    # the same rule as the list's maker: text files are read with CRLF as LF, so line endings never matter
    $b = [IO.File]::ReadAllBytes($p)
    $head = if ($b.Length -gt 8192) { $b[0..8191] } else { $b }
    if (-not ($head -contains [byte]0)) {
        $ms = New-Object IO.MemoryStream
        for ($i = 0; $i -lt $b.Length; $i++) { if ($b[$i] -eq 13 -and $i + 1 -lt $b.Length -and $b[$i + 1] -eq 10) { continue }; $ms.WriteByte($b[$i]) }
        $b = $ms.ToArray()
    }
    return ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($b)) -replace '-', '').ToLower()
}
function Is-Link($item) { return ($item.LinkType -in @('Junction', 'SymbolicLink')) }
function Base-Of($p) {
    $full = [System.IO.Path]::GetFullPath($p).TrimEnd('\')
    if ($full.StartsWith($Kit + '\', [StringComparison]::OrdinalIgnoreCase)) { return $Kit }
    if ($full.StartsWith($HomeDir + '\', [StringComparison]::OrdinalIgnoreCase)) { return $HomeDir }
    return $null   # outside both, or the kit folder or its own folder itself: never a target
}
function Linked-Ancestor($p, $base) {
    $d = Split-Path -Parent $p
    while ($d -and $d.Length -gt $base.Length) {
        $i = Get-Item -LiteralPath $d -Force -ErrorAction SilentlyContinue
        if ($i -and (Is-Link $i)) { return $true }
        $d = Split-Path -Parent $d
    }
    return $false
}
$failed = New-Object System.Collections.ArrayList
$removedCount = 0
$emptied = @{}
function Remove-One($p) {
    # one file or one installer-made folder; a link is removed as a link; never outside the kit or its own folder; never through a link
    if (-not $p -or -not (Test-Path -LiteralPath $p)) { return }
    $base = Base-Of $p
    if (-not $base) { [void]$failed.Add("$p (skipped: outside the kit)"); return }
    if (Linked-Ancestor $p $base) { [void]$failed.Add("$p (skipped: it lies behind a link)"); return }
    try {
        $item = Get-Item -LiteralPath $p -Force -ErrorAction Stop
        if (Is-Link $item) { $item.Delete() }
        elseif ($item.PSIsContainer) {
            foreach ($child in (Get-ChildItem -LiteralPath $p -Force -ErrorAction Stop)) { Remove-One $child.FullName }
            if (-not (Get-ChildItem -LiteralPath $p -Force -ErrorAction Stop)) { Remove-Item -LiteralPath $p -Force -ErrorAction Stop }
        }
        else { Remove-Item -LiteralPath $p -Force -ErrorAction Stop; $script:removedCount++ }
        $script:emptied[(Split-Path -Parent $p).ToLower()] = Split-Path -Parent $p
    } catch { [void]$failed.Add("$p (in use or locked: $($_.Exception.Message))") }
}

Say ''
Say "The ship's computer: uninstall"
Say "Folder: $Kit"
Say 'It asks about each part first, and removes nothing until you type YES.'
Say 'Your own things (saved clips, voices you added, its memory, your settings, and any of its files you changed) are kept unless you say otherwise.'
if ($DryRun) { Say '(Dry run: it only shows what it would do; nothing will be removed.)' }
Say ''

# 1. what belongs to whom
$prog = @(); $changed = @()
foreach ($line in (Get-Content -LiteralPath $shipList -Encoding UTF8)) {
    if (-not $line -or $line.StartsWith('#') -or $line -notmatch '^(\S+)\s\s(.+)$') { continue }
    $want = $Matches[1]; $rel = $Matches[2]
    if ($rel -match '(^|[\\/])\.\.([\\/]|$)' -or $rel -match '^[\\/]' -or $rel -match ':') { continue }   # never a path that climbs out
    $p = Join-Path $Kit ($rel -replace '/', '\')
    if ($rel -ieq 'UNINSTALL.bat' -or -not (Test-Path -LiteralPath $p -PathType Leaf)) { continue }   # UNINSTALL.bat removes itself at the end
    if ($want -eq '-' -or (Fingerprint $p) -eq $want) { $prog += $p } else { $changed += $p }
}
foreach ($r in @('uv', 'python', 'uv-cache', 'venv', 'venv-rocm', 'llama', 'llama-cuda', 'llama-vulkan', 'llama-cpu', 'downloads', 'brain.pid')) { $prog += (Join-Path $Kit "runtime\$r") }
try {
    $m = Get-Content -LiteralPath (Join-Path $Kit 'install\manifest.json') -Raw -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json
    foreach ($f in $m.files) { if ($f.to -and $f.to -notmatch '\.\.' -and $f.to -match '^(models|runtime)/[^/].*[^/]$') { $t = Join-Path $Kit ($f.to -replace '/', '\'); $prog += $t; $prog += "$t.part" } }
} catch { }
foreach ($d in @('app\__pycache__', 'tools\__pycache__', 'install\__pycache__')) { $prog += (Join-Path $Kit $d) }
$prog = @($prog | Where-Object { $_ } | Select-Object -Unique)
$progSet = @{}; foreach ($p in $prog) { $progSet[$p.ToLower()] = $true }
$userVoices = @(Get-ChildItem -LiteralPath (Join-Path $Kit 'voices') -Filter '*-ref.wav' -File -ErrorAction SilentlyContinue | Where-Object { -not $progSet.ContainsKey($_.FullName.ToLower()) -and -not ($changed -contains $_.FullName) })
$userShelf = @(Get-ChildItem -LiteralPath (Join-Path $Kit 'nicole\shelf') -File -ErrorAction SilentlyContinue | Where-Object { -not $progSet.ContainsKey($_.FullName.ToLower()) })
$memory = @(@('nicole\MEMORY.md', 'nicole\reminders.json', 'nicole\prompt-costs.json', 'nicole\seed-stash', 'lab\chat-runs') | ForEach-Object { Join-Path $Kit $_ }) + @($userShelf | ForEach-Object { $_.FullName })
function Marked($folder, $mark) { return (Test-Path -LiteralPath $folder) -and @(Get-ChildItem -LiteralPath $folder -Filter $mark -Force -ErrorAction SilentlyContinue).Count -gt 0 }
$od = $ObservatoryDir
if (-not $od) {
    $od = 'C:\Program Files\Elite Observatory'
    if (-not (Test-Path -LiteralPath $od)) {
        $k = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue |
             Where-Object { $_.DisplayName -like 'Elite Observatory*' -and $_.InstallLocation } | Select-Object -First 1
        if ($k) { $od = $k.InstallLocation.Trim('"') }
    }
}
$plugin = Join-Path $od 'plugins\ObservatoryNicole.eop'
if (-not (Test-Path -LiteralPath $plugin)) { $plugin = '' }

# 2. the questions
$remove = @(); $keep = @()
if (Ask 'program' "Remove the program, with the parts it downloaded to run (voice models, Python and its libraries: $(Nice (Size-Of $prog)))?" $true) { $remove += $prog; $remove += (Join-Path $HomeDir 'home.txt') } else { $keep += 'the program' }
if ($changed.Count) { $keep += "$($changed.Count) of its files you changed (kept as yours): $(($changed | ForEach-Object { $_.Substring($Kit.Length + 1) }) -join ', ')" }
$doPlugin = $false
if ($plugin) { $doPlugin = Ask 'plugin' "Remove its Elite Observatory plugin ($plugin)? Windows will ask your permission once." $true; if (-not $doPlugin) { $keep += "the Elite Observatory plugin ($plugin)" } }
$clips = Join-Path $Kit 'clips-generated'
if (Marked $clips 'index.jsonl') { if (Ask 'clips' "Remove your saved clips (every line it has spoken, $(Nice (Size-Of @($clips))))?" $false) { $remove += $clips } else { $keep += "your saved clips ($clips)" } }
if ($userVoices.Count) {
    if (Ask 'voices' "Remove the voices you added ($(($userVoices | ForEach-Object { $_.BaseName -replace '-ref$', '' }) -join ', '))?" $false) { $remove += @($userVoices | ForEach-Object { $_.FullName }) } else { $keep += "the voices you added ($(Join-Path $Kit 'voices'))" }
}
if (Ask 'memory' 'Remove what it remembers and your notes for it (its memory, reminders, your own note files and its chat test runs)?' $false) { $remove += $memory } else { $keep += "what it remembers and your notes ($(Join-Path $Kit 'nicole'))" }
$cfg = Join-Path $Kit 'config'
if (Marked $cfg 'computer.json') { if (Ask 'settings' 'Remove your settings?' $false) { $remove += $cfg } else { $keep += "your settings ($cfg)" } }
$cl = @(); if (Marked (Join-Path $Kit 'cache') '*.wav') { $cl += (Join-Path $Kit 'cache') }; if ((Marked (Join-Path $Kit 'logs') 'start.log') -or (Marked (Join-Path $Kit 'logs') 'spoken-*.jsonl')) { $cl += (Join-Path $Kit 'logs') }
if ($cl.Count) { if (Ask 'cachelogs' "Remove its saved copies of spoken lines and its logs ($(Nice (Size-Of $cl)); it makes them again when needed)?" $false) { $remove += $cl } else { $keep += 'its saved copies of spoken lines and its logs' } }
$tok = Join-Path $HomeDir 'github-token.dpapi'
if (Test-Path -LiteralPath $HomeDir) {
    if (Ask 'home' "Remove its folder in your user files ($HomeDir)? It holds your Elite Observatory callouts list, which may be your own file, and backups of your Observatory files." $false) {
        $remove += @(Get-ChildItem -LiteralPath $HomeDir -Force -ErrorAction SilentlyContinue | Where-Object { $_.FullName -ne $tok } | ForEach-Object { $_.FullName })
    } else { $keep += "its folder in your user files ($HomeDir)" }
    if (Test-Path -LiteralPath $tok) { if (Ask 'token' 'Forget the saved GitHub token? (It is stored encrypted, readable only by your Windows account.)' $false) { $remove += $tok } else { $keep += 'the saved GitHub token' } }
}

# 3. the summary, and YES
$remove = @($remove | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -Unique)
Say ''
Say "Will remove ($($remove.Count) item(s)):"
if ($remove.Count) { $remove | Select-Object -First 40 | ForEach-Object { Say "  $_" }; if ($remove.Count -gt 40) { Say "  ... and $($remove.Count - 40) more" } } else { Say '  nothing' }
if ($doPlugin) { Say "  $plugin (Windows will ask your permission)" }
Say 'Will keep:'
if ($keep.Count) { $keep | ForEach-Object { Say "  $_" } } else { Say '  nothing' }
if (-not $plugin) { Say '(No Elite Observatory plugin was found, so there is nothing to remove there.)' }
if ($DryRun) { Say ''; Say 'Dry run: nothing was removed.'; exit 0 }
if (-not $remove.Count -and -not $doPlugin) { Say ''; Say 'Nothing to remove.'; exit 0 }
$go = if ($given.ContainsKey('go')) { $given['go'] } else { Read-Host 'Type YES to go ahead (anything else stops here, with nothing removed)' }
if ($null -eq $go -or $go.Trim().ToLower() -ne 'yes') { Say 'Stopped. Nothing was removed.'; exit 1 }

# 4. stop it (only now, after your YES)
if (-not $given.ContainsKey('obs')) {
    while (Get-Process -Name 'ObservatoryCore' -ErrorAction SilentlyContinue) {
        $r = Read-Host 'Elite Observatory is running, and it starts the ship''s computer by itself. Close it, then press Enter (or type SKIP to go on anyway)'
        if ($null -eq $r -or $r.Trim().ToLower() -eq 'skip') { break }
    }
}
try { Invoke-WebRequest -Method Post -Uri 'http://127.0.0.1:8765/quit' -TimeoutSec 3 -UseBasicParsing | Out-Null } catch { }
Start-Sleep -Seconds 2
$pidFile = Join-Path $Kit 'runtime\brain.pid'
foreach ($round in 1..2) {
    $ids = @()
    if (Test-Path -LiteralPath $pidFile) { $ids += @(Get-Content -LiteralPath $pidFile -ErrorAction SilentlyContinue | Where-Object { $_ -match '^\d+$' }) }
    $ids += @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($Kit + '\runtime\', [StringComparison]::OrdinalIgnoreCase) } | ForEach-Object { $_.ProcessId })
    foreach ($id in ($ids | Select-Object -Unique)) {
        $now = Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue   # checked again right before stopping it
        if ($now -and $now.ExecutablePath -and $now.ExecutablePath.StartsWith($Kit + '\runtime\', [StringComparison]::OrdinalIgnoreCase)) {
            try { Stop-Process -Id $id -Force -ErrorAction Stop } catch { }
        }
    }
    Start-Sleep -Seconds 1
}

# 5. remove; the program's own starters last, and kept when anything else failed, so it can be run again
$starters = @((Join-Path $Kit 'app\ships_computer.py'), (Join-Path $Kit 'INSTALL.bat'), (Join-Path $Kit 'install\shipped-files.txt'), (Join-Path $Kit 'install\uninstall.ps1'), (Join-Path $Kit 'install\manifest.json'))
$startSet = @{}; foreach ($p in $starters) { $startSet[$p.ToLower()] = $true }
foreach ($p in $remove) {
    if ($startSet.ContainsKey($p.ToLower())) { continue }
    if ((Get-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue).PSIsContainer) { Say "Removing $($p.Substring([Math]::Min($p.Length, $Kit.Length + 1)))..." }
    Remove-One $p
}
$keptStarters = $false
if ($failed.Count) { $keptStarters = $true } else { foreach ($p in $remove) { if ($startSet.ContainsKey($p.ToLower())) { Remove-One $p } } }
# folders left empty by what was removed here (never one that still holds anything, never through a link)
foreach ($d in ($emptied.Values | Sort-Object { $_.Length } -Descending)) {
    $x = $d
    while ($x -and (Base-Of $x) -and -not (Linked-Ancestor $x (Base-Of $x))) {
        $kids = Get-ChildItem -LiteralPath $x -Force -ErrorAction SilentlyContinue
        if (-not (Test-Path -LiteralPath $x) -or $kids) { break }
        $i = Get-Item -LiteralPath $x -Force -ErrorAction SilentlyContinue
        if (-not $i -or (Is-Link $i)) { break }
        Remove-Item -LiteralPath $x -Force -ErrorAction SilentlyContinue
        $x = Split-Path -Parent $x
    }
}
if ((Test-Path -LiteralPath $HomeDir) -and -not (Get-ChildItem -LiteralPath $HomeDir -Force -ErrorAction SilentlyContinue)) { Remove-Item -LiteralPath $HomeDir -Force -ErrorAction SilentlyContinue }
if ($doPlugin) {
    if ($NoAdmin) { Say "The Elite Observatory plugin was left in place (no permission asked, as set): $plugin" }
    else {
        try {
            $cmd = "Remove-Item -LiteralPath '" + ($plugin -replace "'", "''") + "' -Force"
            Start-Process powershell -Verb RunAs -Wait -ArgumentList ('-NoProfile -Command "' + $cmd + '"')
            if (Test-Path -LiteralPath $plugin) { Say "The Elite Observatory plugin is still there: $plugin" } else { Say 'Removed the Elite Observatory plugin.' }
        } catch { Say "The Elite Observatory plugin was not removed (permission was not given): $plugin" }
    }
}
Say ''
Say "Done: $removedCount file(s) removed."
if ($keep.Count) { Say 'Kept, where they are:'; $keep | ForEach-Object { Say "  $_" } }
if ($failed.Count) {
    Say "Left in place: $($failed.Count) item(s), because they were in use, locked, or behind a link:"
    $failed | Select-Object -First 20 | ForEach-Object { Say "  $_" }
    if ($keptStarters) { Say 'The program''s own starter files were kept too, so you can close other programs and run UNINSTALL.bat again.' }
    exit 3
}
Say 'Its own self-test may have left a small folder among Windows'' temporary files; Windows cleans those up over time.'
exit 0
