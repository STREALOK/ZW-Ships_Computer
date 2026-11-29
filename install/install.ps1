<#
ZW Ship's Computer installer. Double-click INSTALL.bat; it runs this script with the execution policy relaxed for
this one run. Everything lands inside this folder (runtime\ and models\), except two small things:
  - the Observatory plugin, copied into Elite Observatory's plugins folder (Windows asks for admin once), and
  - %LOCALAPPDATA%\ZW-ShipsComputer\home.txt, which tells the plugin where this folder is.
Every download is checked against the sha256 in install\manifest.json; a file that does not match is refused.
Options (after INSTALL.bat, e.g.  INSTALL.bat -Brain github):
  -Mode auto|gpu|cpu        auto: Chatterbox voices on an NVIDIA GPU (compute 7.0 or newer, 5.5 GB or more), else Kokoro on the CPU
  -Brain local|github|none  the chat brain: on this PC (default), on GitHub Models (your token), or no chat
  -ModelSource <folder>     take the model files from a folder instead of downloading them
  -NoPlugin                 leave Elite Observatory alone
  -NoStart                  do not start the ship's computer at the end
  -NoHome                   leave %LOCALAPPDATA%\ZW-ShipsComputer alone (for test installs)
  -DryRun                   show the plan and the space it needs, change nothing
  -VoicePlay ask|yes|no     her voice-play library, an opt-in (ask: the installer asks, No by default)
  -SeedStash ask|yes|no     the Seed Stash, an opt-in, once it ships in the kit (ask: as above)
  -GuestVoices ask|yes|no   guest voices in play, an opt-in (ask: as above)
Made by Rook and Claudia, 2026. MIT licence.
#>
param(
  [ValidateSet('auto', 'gpu', 'cpu')][string]$Mode = 'auto',
  [ValidateSet('local', 'github', 'none')][string]$Brain = 'local',
  [ValidateSet('ask', 'yes', 'no')][string]$VoicePlay = 'ask',
  [ValidateSet('ask', 'yes', 'no')][string]$SeedStash = 'ask',
  [ValidateSet('ask', 'yes', 'no')][string]$GuestVoices = 'ask',
  [string]$ModelSource = '',
  [switch]$NoPlugin,
  [switch]$NoStart,
  [switch]$NoHome,
  [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Kit = Split-Path -Parent $PSScriptRoot
$Rt = Join-Path $Kit 'runtime'
$M = Get-Content (Join-Path $PSScriptRoot 'manifest.json') -Raw | ConvertFrom-Json
function Say([string]$t) { Write-Host ('[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), $t) }
function Fail([string]$t) { Write-Host "FAILED: $t" -ForegroundColor Red; exit 1 }
function Sha([string]$p) { (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLower() }
function Native([string]$exe) {
  # Windows PowerShell 5.1 can turn a tool's progress lines on stderr into a stop; run tools with that off
  $e = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try { & $exe @args } finally { $ErrorActionPreference = $e }
  return $LASTEXITCODE
}

Say "ZW Ship's Computer installer, in $Kit"
if ($Kit -match "['`"]") { Fail 'the folder path holds a quote mark; move this folder somewhere plainer (e.g. C:\ShipsComputer)' }
Get-ChildItem -LiteralPath $Kit -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue

# 1. the GPU decides the voices
$BrainGpu = $false
if ($Mode -eq 'auto') {
  $Mode = 'cpu'
  try {
    $q = cmd /c "nvidia-smi --query-gpu=name,compute_cap,memory.total --format=csv,noheader,nounits 2>nul" | Select-Object -First 1
    if ($q) {
      $p = $q.Split(',')
      $cap = [double]::Parse($p[1].Trim(), [Globalization.CultureInfo]::InvariantCulture)
      $mem = [int]$p[2].Trim()
      Say ('GPU: {0}, compute {1}, {2} MiB' -f $p[0].Trim(), $cap, $mem)
      if ($cap -ge 7.0 -and $mem -ge 5500) { $Mode = 'gpu' } else { Say 'This GPU is too old or too small for the Chatterbox voices; using the CPU voices.' }
      if ($Mode -eq 'gpu' -and $mem -ge 7500) { $BrainGpu = $true }
    }
  } catch { Say 'No NVIDIA GPU found; using the CPU voices.' }
} elseif ($Mode -eq 'gpu') { $BrainGpu = $true }
Say "Voices: $Mode (gpu = Chatterbox acting Nicole; cpu = Kokoro's Nicole). Brain: $Brain$(if ($Brain -eq 'local') { if ($BrainGpu) { ' on the GPU' } else { ' on the CPU' } })"

# 2. the plan
$want = @('voices')
if ($Mode -eq 'gpu') { $want += 'gpu' }
if ($Brain -eq 'local') { $want += 'brain'; if ($BrainGpu) { $want += 'brain-gpu' } else { $want += 'brain-cpu' } }
$files = @($M.files | Where-Object { $want -contains $_.for })
$dl = ($files | Measure-Object -Property bytes -Sum).Sum + $M.uv.bytes
$needGB = [math]::Ceiling($dl / 1GB * 1.3 + 1)
if ($Mode -eq 'gpu') { $needGB += 8 } else { $needGB += 1 }   # Python packages: PyTorch and friends are big
$free = [math]::Floor((Get-PSDrive -Name (Split-Path -Qualifier $Kit).TrimEnd(':')).Free / 1GB)
Say ('Downloads: {0} files, {1:N1} GB. Space needed: about {2} GB; free here: {3} GB.' -f ($files.Count + 1), ($dl / 1GB), $needGB, $free)
if ($free -lt $needGB) { Fail "not enough free space on this drive (needs about $needGB GB)" }
if ($DryRun) {
  $files | ForEach-Object { Say ('  would fetch {0} ({1:N0} MB) for {2}' -f $_.name, ($_.bytes / 1MB), $_.for) }
  Say 'Dry run: nothing changed.'; exit 0
}

# 3. verified downloads: this repo's release first, then the maker's own address
function Get-Verified($f) {
  $dest = Join-Path $Kit ($f.to -replace '/', '\')
  if ((Test-Path -LiteralPath $dest) -and ((Sha $dest) -eq $f.sha256)) { Say "ok, already here: $($f.name)"; return $dest }
  New-Item -ItemType Directory -Force (Split-Path -Parent $dest) | Out-Null
  if ($ModelSource) {
    $src = Join-Path $ModelSource $f.name
    if (Test-Path -LiteralPath $src) {
      if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Force }
      try { New-Item -ItemType HardLink -Path $dest -Target $src -ErrorAction Stop | Out-Null } catch { Copy-Item -LiteralPath $src -Destination $dest -Force }
      if ((Sha $dest) -eq $f.sha256) { Say "verified, from the model folder: $($f.name)"; return $dest }
      Remove-Item -LiteralPath $dest -Force; Say "the model folder's $($f.name) did not match; downloading it instead"
    }
  }
  $urls = @()
  if ($f.mirror -ne $false) { $urls += ($M.release + $f.name) }
  $urls += $f.upstream
  foreach ($u in $urls) {
    $hostName = ([Uri]$u).Host
    Say ('downloading {0} ({1:N0} MB) from {2}' -f $f.name, ($f.bytes / 1MB), $hostName)
    $tmp = "$dest.part"
    $rc = Native curl.exe -L --fail --silent --show-error --retry 3 -C - -o $tmp $u
    if ($rc -eq 0 -and (Test-Path -LiteralPath $tmp)) {
      if ((Sha $tmp) -eq $f.sha256) { Move-Item -LiteralPath $tmp -Destination $dest -Force; Say "verified: $($f.name)"; return $dest }
      Say "the file from $hostName did not match its checksum; trying the next source"
    } else { Say "no file from $hostName (curl exit $rc)" }
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force }
  }
  Fail "$($f.name): no source gave the right file"
}

# 4. uv (Astral's Python manager), then Python and its packages, all inside runtime\
$uvExe = Join-Path $Rt 'uv\uv.exe'
if (-not (Test-Path -LiteralPath $uvExe)) {
  $z = Get-Verified $M.uv
  Expand-Archive -LiteralPath $z -DestinationPath (Join-Path $Rt 'uv') -Force
  if (-not (Test-Path -LiteralPath $uvExe)) { $found = Get-ChildItem (Join-Path $Rt 'uv') -Recurse -Filter uv.exe | Select-Object -First 1; if ($found) { $uvExe = $found.FullName } else { Fail 'uv.exe not in its zip' } }
}
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Rt 'python'
$env:UV_CACHE_DIR = Join-Path $Rt 'uv-cache'
$env:UV_LINK_MODE = 'copy'
$env:UV_NO_PROGRESS = '1'
$py = Join-Path $Rt 'venv\Scripts\python.exe'
function Uv { $rc = Native $uvExe @args; if ($rc -ne 0) { Fail ('uv ' + ($args -join ' ')) } }
Say "Python $($M.python)"
# --no-bin and --no-registry keep Python inside this folder: no python3.12.exe in the user's .local\bin, no registry key
Uv python install $M.python --no-bin --no-registry
# made fresh, or re-made in place: uv's launchers carry Python's absolute path, so a moved folder needs this; packages stay
Uv venv (Join-Path $Rt 'venv') --python $M.python --allow-existing --no-python-downloads
if ($Mode -eq 'gpu') {
  Say 'PyTorch with CUDA (about 2.5 GB; the slowest step)'
  Uv pip install --python $py @($M.torch.packages) --index-url $M.torch.index
  Say 'the voice packages'
  Uv pip install --python $py -r (Join-Path $PSScriptRoot 'requirements-gpu.txt')
  Uv pip install --python $py $M.chatterbox --no-deps
} else {
  Say 'the voice packages (CPU)'
  Uv pip install --python $py -r (Join-Path $PSScriptRoot 'requirements-cpu.txt')
}

# 5. the models and the brain's engine
foreach ($f in $files) {
  $p = Get-Verified $f
  if ($f.unzip) { Expand-Archive -LiteralPath $p -DestinationPath (Join-Path $Kit ($f.unzip -replace '/', '\')) -Force }
}
if ($Brain -eq 'local' -and -not (Test-Path -LiteralPath (Join-Path $Rt 'llama\llama-server.exe'))) { Fail 'llama-server.exe is not in the llama.cpp zip' }
$brainGpuWord = 'no'; if ($BrainGpu) { $brainGpuWord = 'yes' }
& $py (Join-Path $Kit 'app\setbrain.py') $Brain --mode $Mode --brain-gpu $brainGpuWord
if ($LASTEXITCODE -ne 0) { Fail 'writing config\install.json' }
& $py (Join-Path $Kit 'app\ships_computer.py') --selftest
if ($LASTEXITCODE -ne 0) { Fail 'the selftest' }

# 5b. the opt-ins: each off unless chosen (her page's Opt-ins card and OPT-INS.bat change them later)
function Ask-OptIn([string]$what, [string]$given) {
  if ($given -eq 'yes') { return $true }
  if ($given -eq 'no') { return $false }
  Say "Opt-in: $what. It is off unless you choose it; we recommend trying her plain first, then adding one at a time."
  $a = Read-Host 'Turn it on now? [y/N]'
  return ($a -match '^(y|yes)$')
}
$on = 'off'; if (Ask-OptIn 'her voice-play library (the sound palette, the performer and the Sound lab)' $VoicePlay) { $on = 'on' }
& $py (Join-Path $Kit 'app\optin.py') voice_play $on
if (Test-Path -LiteralPath (Join-Path $Kit 'nicole\seed-stash\START.md')) {
  $on = 'off'; if (Ask-OptIn 'the Seed Stash (a starter for small local models)' $SeedStash) { $on = 'on' }
  & $py (Join-Path $Kit 'app\optin.py') seed_stash $on
} else { Say 'The Seed Stash opt-in comes in a later version of the kit (then: OPT-INS.bat).' }
$on = 'off'; if (Ask-OptIn 'guest voices in play (another voice may say a play line, then names itself; you approve or block each)' $GuestVoices) { $on = 'on' }
& $py (Join-Path $Kit 'app\optin.py') guest_voices $on

# 6. GitHub brain: the token, stored for this Windows user only (DPAPI)
$home2 = Join-Path $env:LOCALAPPDATA 'ZW-ShipsComputer'
New-Item -ItemType Directory -Force $home2 | Out-Null
if ($Brain -eq 'github' -and -not (Test-Path (Join-Path $home2 'github-token.dpapi'))) {
  Say 'Paste a GitHub fine-grained token with the "Models: read" permission (github.com > Settings > Developer settings).'
  $t = Read-Host 'GitHub token' -AsSecureString
  ConvertFrom-SecureString $t | Set-Content -Encoding Ascii (Join-Path $home2 'github-token.dpapi')
}

# 7. Elite Observatory: the plugin, and where to find this folder
if (-not $NoHome) {
  Set-Content -LiteralPath (Join-Path $home2 'home.txt') -Value $Kit -Encoding UTF8
  $co = Join-Path $home2 'callouts.json'
  if (-not (Test-Path -LiteralPath $co)) { Copy-Item -LiteralPath (Join-Path $Kit 'observatory\callouts.example.json') -Destination $co; Say "A starter callouts file: $co" }
}
if (-not $NoPlugin) {
  $obs = 'C:\Program Files\Elite Observatory'
  if (-not (Test-Path -LiteralPath $obs)) {
    $reg = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue |
      Where-Object { $_.DisplayName -like 'Elite Observatory*' -and $_.InstallLocation } | Select-Object -First 1
    if ($reg) { $obs = $reg.InstallLocation.TrimEnd('\') }
  }
  $src = Join-Path $Kit 'observatory\ObservatoryNicole.eop'
  $dst = Join-Path $obs 'plugins\ObservatoryNicole.eop'
  if ((Test-Path -LiteralPath $dst) -and ((Sha $dst) -eq (Sha $src))) { Say "Observatory plugin already current: $dst" }
  elseif (Test-Path -LiteralPath (Join-Path $obs 'plugins')) {
    try { Copy-Item -LiteralPath $src -Destination $dst -Force -ErrorAction Stop }
    catch {
      Say 'Windows will ask for admin rights once, to copy the plugin into Program Files.'
      Start-Process powershell -Verb RunAs -Wait -ArgumentList @('-NoProfile', '-Command', "Copy-Item -LiteralPath '$src' -Destination '$dst' -Force")
    }
    if ((Test-Path -LiteralPath $dst) -and ((Sha $dst) -eq (Sha $src))) { Say "Observatory plugin installed: $dst (restart Observatory to load it)" }
    else { Say "The plugin was not copied. Copy $src into $obs\plugins by hand." }
  } else { Say 'Elite Observatory was not found, so the plugin was skipped (see README: Observatory).' }
}

# 8. tidy up, then start it
$null = Native $uvExe cache clean
Get-ChildItem -LiteralPath (Join-Path $Rt 'downloads') -Filter *.zip -ErrorAction SilentlyContinue | Remove-Item -Force
Say 'Installed.'
if (-not $NoStart) {
  Start-Process -FilePath (Join-Path $Rt 'venv\Scripts\pythonw.exe') -ArgumentList ('"' + (Join-Path $Kit 'app\start.py') + '"') -WorkingDirectory $Kit
  Say 'Starting the ship''s computer: she greets you in about a minute. Her page: http://127.0.0.1:8765/'
}
Say 'From now on Observatory starts and stops her by itself. Without Observatory: START.bat and STOP.bat.'
