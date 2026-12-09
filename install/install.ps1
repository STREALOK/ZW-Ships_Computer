<#
ZW Ship's Computer installer. Double-click INSTALL.bat; it runs this script with the execution policy relaxed for
this one run. Everything lands inside this folder (runtime\ and models\), except two small things:
  - the Observatory plugin, copied into Elite Observatory's plugins folder (Windows asks for admin once), and
  - %LOCALAPPDATA%\ZW-ShipsComputer\home.txt, which tells the plugin where this folder is.
Every download is checked against the sha256 in install\manifest.json; a file that does not match is refused.
Options (after INSTALL.bat, e.g.  INSTALL.bat -Brain github):
  -Mode auto|gpu|cpu|cpu-full|amd  auto: Chatterbox voices on an NVIDIA GPU (compute 7.0 or newer, 5.5 GB or more), else the processor:
                            cpu is Kokoro's Nicole (small, quick); cpu-full is the ship's acted Chatterbox voice on the processor (slower);
                            amd is the ship's acted voice on an AMD Radeon RX 6800 or 6900 series card (RDNA2), EXPERIMENTAL: untested
                            on a real AMD card, and it falls back to cpu-full when the card does not answer (AMD-TESTING.md)
  -Voice acted|plain|amd    on a PC without that card: acted (cpu-full), plain (cpu) or amd (offered only when an RDNA2 card
                            is found); asked when left out and the run is interactive, the earlier choice kept on a re-run,
                            plain when nobody can be asked
  -Brain local|github|none  the chat brain: on this PC (default), on GitHub Models (your token), or no chat
  -ModelSource <folder>     take the model files from a folder instead of downloading them
  -NoPlugin                 leave Elite Observatory alone
  -NoStart                  do not start the ship's computer at the end
  -NoHome                   leave %LOCALAPPDATA%\ZW-ShipsComputer alone (for test installs)
  -CalloutsFrom <path>|x    copy this callouts file in as its own (x: the exobiology set), the old one backed up first;
                            without it the installer asks, and an existing file stays in use (Enter keeps it)
  -CriteriaFile <path>      Observatory Explorer's custom criteria file to back up, when Observatory's settings name none
  -DryRun                   show the plan and the space it needs, change nothing
  -VoicePlay ask|yes|no     the ship's voice-play library, an opt-in (ask: the installer asks, No by default)
  -SeedStash ask|yes|no     the Seed Stash, an opt-in, once it ships in the kit (ask: as above)
  -GuestVoices ask|yes|no   guest voices in play, an opt-in (ask: as above)
Made by Rook and Claudia, 2026. MIT licence.
#>
param(
  [ValidateSet('auto', 'gpu', 'cpu', 'cpu-full', 'amd')][string]$Mode = 'auto',
  [ValidateSet('', 'acted', 'plain', 'amd')][string]$Voice = '',
  [string]$AmdPnp = '',   # for testing only: a stand-in PCI device id, e.g. «PCI\VEN_1002&DEV_73BF&SUBSYS_...&REV_C0»
  [string]$AmdReading = '',   # for testing only: a stand-in AMD card reading, «name|bytes»
  [ValidateSet('local', 'github', 'none')][string]$Brain = 'local',
  [ValidateSet('ask', 'yes', 'no')][string]$VoicePlay = 'ask',
  [ValidateSet('ask', 'yes', 'no')][string]$SeedStash = 'ask',
  [ValidateSet('ask', 'yes', 'no')][string]$GuestVoices = 'ask',
  [string]$ModelSource = '',
  [switch]$NoPlugin,
  [switch]$NoStart,
  [switch]$NoHome,
  [string]$CalloutsFrom = '',
  [string]$CriteriaFile = '',
  [string]$HomeDir = '',       # for testing only: a stand-in for %LOCALAPPDATA%\ZW-ShipsComputer
  [string]$ObsSettings = '',   # for testing only: a stand-in for Observatory's user.config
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
# 1a. no NVIDIA card for its brain: an AMD card can carry it, through llama.cpp's Vulkan build
$BrainBuild = 'cpu'
if ($BrainGpu) { $BrainBuild = 'cuda' }
if (-not $BrainGpu -and $Brain -eq 'local') {
  $amd = $null
  if ($AmdReading) { $p = $AmdReading.Split('|'); $amd = @{ name = $p[0]; bytes = [double]$p[1] } }
  else {   # the card's name and memory from the display driver's registry keys: AdapterRAM stops at 4 GB
    try {
      Get-ChildItem 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}' -ErrorAction Stop | Where-Object { $_.PSChildName -match '^\d{4}$' } | ForEach-Object {
        $k = Get-ItemProperty -LiteralPath $_.PSPath -ErrorAction SilentlyContinue
        $v = $null; if ($k) { $v = $k.'HardwareInformation.qwMemorySize' }
        if ($k -and $v -and ("$($k.ProviderName) $($k.DriverDesc)" -match 'Advanced Micro Devices|AMD|Radeon')) {
          if ($v -is [byte[]]) { $b = [double][BitConverter]::ToUInt64($v, 0) } else { $b = [double]$v }
          if (-not $amd -or $b -gt $amd.bytes) { $amd = @{ name = $k.DriverDesc; bytes = $b } }
        }
      }
    } catch {}
  }
  if ($amd) {
    $gb = [math]::Round($amd.bytes / 1GB, 1)
    if ($amd.bytes -ge 4GB) { Say ("AMD card: {0}, {1} GB. Its brain goes on it through llama.cpp's Vulkan build: meant for AMD cards, and tested by the maker only on an NVIDIA card." -f $amd.name, $gb); $BrainGpu = $true; $BrainBuild = 'vulkan' }
    else { Say ("AMD graphics: {0}, {1} GB: too little for its brain (most likely a built-in chip); its brain stays on the processor." -f $amd.name, $gb) }
  }
}
# 1b. an AMD RDNA2 card (Radeon RX 6800 or 6900 series, gfx1030) can try the ship's acted voice through AMD's ROCm PyTorch: experimental
$Rdna2 = $null
if ($Mode -eq 'cpu' -or $Mode -eq 'amd') {
  $cards = @()
  if ($AmdPnp) { $cards = @(@{ Name = 'a stand-in reading'; PNPDeviceID = $AmdPnp }) }
  else { try { $cards = @(Get-CimInstance Win32_VideoController -ErrorAction Stop) } catch {} }
  foreach ($c in $cards) { if ("$($c.PNPDeviceID)" -match 'VEN_1002&DEV_(73AF|73BF)') { $Rdna2 = '{0} ({1})' -f $c.Name, $Matches[0]; break } }
  if ($Rdna2) { Say "RDNA2 card: $Rdna2. The ship's acted voice can try it through AMD's ROCm build of PyTorch: experimental, and untested on a real AMD card." }
}
# 1c. a PC without that card: the ship's acted voice on the processor, the ship's plain voice, or (with an RDNA2 card) the AMD card
$autoCpu = ($Mode -eq 'cpu' -and -not $PSBoundParameters.ContainsKey('Mode'))
if ($Mode -eq 'cpu' -and ($autoCpu -or $Voice)) {
  if (-not $Voice) {   # a re-run keeps the earlier choice
    try { $prev = (Get-Content -LiteralPath (Join-Path $Kit 'config\install.json') -Raw | ConvertFrom-Json).mode } catch { $prev = $null }
    if ($prev -eq 'cpu-full') { $Voice = 'acted' } elseif ($prev -eq 'cpu') { $Voice = 'plain' } elseif ($prev -eq 'amd' -and $Rdna2) { $Voice = 'amd' }
  }
  if (-not $Voice -and [Environment]::UserInteractive -and -not $DryRun) {
    Say 'No NVIDIA graphics card for the ship''s acted voice. Two ways to run it on the processor:'
    Say '  acted: its full acted voice (Chatterbox) on the processor: about 3 GB more to download, about 3 GB of memory, several seconds a sentence'
    Say '  plain: Kokoro''s Nicole: small and quick, without the acting (you can reinstall with -Voice acted later)'
    if ($Rdna2) {
      Say '  amd: the ship''s acted voice on the AMD card: EXPERIMENTAL, untested on a real AMD card; about 1 GB more to download, and it falls back to the processor if the card does not answer'
      $a = Read-Host 'Which: [a]md card, [y] acted on the processor, or [N] plain?'
      if ($a -match '^(a|amd)$') { $Voice = 'amd' } elseif ($a -match '^(y|yes)$') { $Voice = 'acted' } else { $Voice = 'plain' }
    } else {
      $a = Read-Host 'The ship''s acted voice on the processor? [y/N]'
      if ($a -match '^(y|yes)$') { $Voice = 'acted' } else { $Voice = 'plain' }
    }
  }
  if ($Voice -eq 'amd' -and -not $Rdna2) { Say 'No RDNA2 card found (PCI VEN_1002 with DEV_73AF or DEV_73BF), so the ship''s acted voice goes on the processor instead.'; $Voice = 'acted' }
  if ($Voice -eq 'amd') { $Mode = 'amd' }
  if ($Voice -eq 'acted') { $Mode = 'cpu-full' }
}
if ($Mode -eq 'amd' -and -not $Rdna2) { Say 'WARNING: no RDNA2 card found (PCI VEN_1002 with DEV_73AF or DEV_73BF); -Mode amd tries it anyway, as asked, and falls back to the processor if PyTorch cannot see a card.' }
if ($Mode -eq 'cpu-full') {
  $ramGB = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
  if ($ramGB -lt 12) { Say ("WARNING: this PC has about {0} GB of memory. The ship's acted voice on the processor needs about 3 GB of it, and its brain more; under 12 GB other programs may slow down. -Voice plain is the lighter choice." -f $ramGB) }
}
Say "Voices: $Mode (gpu = Chatterbox acting Nicole on the card; cpu-full = the same on the processor; amd = the same on an AMD RDNA2 card, experimental; cpu = Kokoro's Nicole). Brain: $Brain$(if ($Brain -eq 'local') { if ($BrainGpu) { ' on the GPU' } else { ' on the CPU' } })"

# 2. the plan
$want = @('voices')
if ($Mode -eq 'gpu' -or $Mode -eq 'cpu-full' -or $Mode -eq 'amd') { $want += 'gpu' }   # the models for the ship's acted voice
if ($Brain -eq 'local') { $want += 'brain'; if ($BrainBuild -eq 'cuda') { $want += 'brain-gpu' } elseif ($BrainBuild -eq 'vulkan') { $want += 'brain-vulkan' } else { $want += 'brain-cpu' } }
$files = @($M.files | Where-Object { $want -contains $_.for })
$dl = ($files | Measure-Object -Property bytes -Sum).Sum + $M.uv.bytes
$needGB = [math]::Ceiling($dl / 1GB * 1.3 + 1)
if ($Mode -eq 'gpu') { $needGB += 8 } elseif ($Mode -eq 'cpu-full') { $needGB += 3 } elseif ($Mode -eq 'amd') { $needGB += 9 } else { $needGB += 1 }   # Python packages: PyTorch and friends are big; amd: the processor set, plus AMD's ROCm PyTorch and a second copy of the voice packages in runtime\venv-rocm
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
function UvTry { $rc = Native $uvExe @args | Select-Object -Last 1; if ([int]$rc -ne 0) { Say ('uv ' + ($args -join ' ') + " stopped (exit $rc)") }; return ([int]$rc -eq 0) }   # a step that may fail: the caller falls back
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
} elseif ($Mode -eq 'cpu-full' -or $Mode -eq 'amd') {   # amd: the processor set first, so a failed card step leaves a working voice
  Say 'PyTorch for the processor (about 0.3 GB)'
  Uv pip install --python $py @($M.torch_cpu.packages) --index-url $M.torch_cpu.index
  Say 'the voice packages'
  Uv pip install --python $py -r (Join-Path $PSScriptRoot 'requirements-gpu.txt')
  Uv pip install --python $py $M.chatterbox --no-deps
  Uv pip install --python $py -r (Join-Path $PSScriptRoot 'requirements-cpu.txt')   # Kokoro too: its quick voice for alarms
} else {
  Say 'the voice packages (CPU)'
  Uv pip install --python $py -r (Join-Path $PSScriptRoot 'requirements-cpu.txt')
}
if ($Mode -eq 'amd') {   # the ship's acted voice on the AMD card: AMD's ROCm PyTorch in its own venv, so runtime\venv stays whole
  $pyr = Join-Path $Rt 'venv-rocm\Scripts\python.exe'
  Say 'the ship''s acted voice on the AMD card (experimental): AMD''s ROCm build of PyTorch for gfx1030 (about 1 GB to download), in runtime\venv-rocm'
  # two steps on purpose: AMD's index alone for PyTorch, then the pinned set from PyPI (one joint resolve stops on uv's first-index rule)
  $ok = (UvTry venv (Join-Path $Rt 'venv-rocm') --python $M.python --allow-existing --no-python-downloads) -and
        (UvTry pip install --python $pyr @($M.torch_rocm.packages) --index-url $M.torch_rocm.index) -and
        (UvTry pip install --python $pyr -r (Join-Path $PSScriptRoot 'requirements-gpu.txt')) -and
        (UvTry pip install --python $pyr $M.chatterbox --no-deps) -and
        (UvTry pip install --python $pyr -r (Join-Path $PSScriptRoot 'requirements-cpu.txt'))
  if ($ok) {
    $e = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $seen = "$(& $pyr -c "import torch; a = torch.cuda.is_available(); print(a, torch.version.hip, torch.cuda.get_device_name(0) if a else 'no card', sep='|')" 2>$null | Select-Object -Last 1)" } finally { $ErrorActionPreference = $e }
    $p = $seen.Split('|')
    if ($p[0] -eq 'True') { Say ('the AMD card answers PyTorch: {0} (HIP {1}); the ship''s acted voice will run on it, experimentally' -f $p[2], $p[1]) }
    else { $ok = $false; Say "PyTorch in runtime\venv-rocm does not see the AMD card (torch.cuda.is_available() gave: $($p[0]))" }
  }
  if ($ok) { $rc = Native $pyr (Join-Path $Kit 'app\ships_computer.py') --selftest | Select-Object -Last 1; if ([int]$rc -ne 0) { $ok = $false; Say 'the selftest in runtime\venv-rocm failed' } }
  if (-not $ok) {
    Say 'The ship''s acted voice falls back to the processor (cpu-full), which is installed and works. runtime\venv-rocm stays for a later try (INSTALL.bat -Voice amd); delete that folder to free its space.'
    $Mode = 'cpu-full'
  }
}

# 5. the models and the brain's engine
foreach ($f in $files) {
  $p = Get-Verified $f
  if ($f.unzip) { Expand-Archive -LiteralPath $p -DestinationPath (Join-Path $Kit ($f.unzip -replace '/', '\')) -Force }
}
if ($Brain -eq 'local' -and -not (Test-Path -LiteralPath (Join-Path $Rt "llama-$BrainBuild\llama-server.exe"))) { Fail 'llama-server.exe is not in the llama.cpp zip' }
$brainGpuWord = 'no'; if ($BrainGpu) { $brainGpuWord = 'yes' }
& $py (Join-Path $Kit 'app\setbrain.py') $Brain --mode $Mode --brain-gpu $brainGpuWord --brain-build $BrainBuild
if ($LASTEXITCODE -ne 0) { Fail 'writing config\install.json' }
& $py (Join-Path $Kit 'app\ships_computer.py') --selftest
if ($LASTEXITCODE -ne 0) { Fail 'the selftest' }

# 5b. the opt-ins: each off unless chosen (its page's Opt-ins card and OPT-INS.bat change them later)
function Ask-OptIn([string]$what, [string]$given) {
  if ($given -eq 'yes') { return $true }
  if ($given -eq 'no') { return $false }
  Say "Opt-in: $what. It is off unless you choose it; we recommend trying it plain first, then adding one at a time."
  $a = Read-Host 'Turn it on now? [y/N]'
  return ($a -match '^(y|yes)$')
}
$on = 'off'; if (Ask-OptIn 'the ship''s voice-play library (the sound palette, the performer and the Sound lab)' $VoicePlay) { $on = 'on' }
& $py (Join-Path $Kit 'app\optin.py') voice_play $on
if (Test-Path -LiteralPath (Join-Path $Kit 'nicole\seed-stash\START.md')) {
  $on = 'off'; if (Ask-OptIn 'the Seed Stash (a starter for small local models)' $SeedStash) { $on = 'on' }
  & $py (Join-Path $Kit 'app\optin.py') seed_stash $on
} else { Say 'The Seed Stash opt-in comes in a later version of the kit (then: OPT-INS.bat).' }
$on = 'off'; if (Ask-OptIn 'guest voices in play (another voice may say a play line, then names itself; you approve or block each)' $GuestVoices) { $on = 'on' }
& $py (Join-Path $Kit 'app\optin.py') guest_voices $on

# 6. GitHub brain: the token, stored for this Windows user only (DPAPI)
$home2 = Join-Path $env:LOCALAPPDATA 'ZW-ShipsComputer'
if ($HomeDir) { $home2 = $HomeDir }   # a stand-in, for testing only
New-Item -ItemType Directory -Force $home2 | Out-Null
if ($Brain -eq 'github' -and -not (Test-Path (Join-Path $home2 'github-token.dpapi'))) {
  Say 'Paste a GitHub fine-grained token with the "Models: read" permission (github.com > Settings > Developer settings).'
  $t = Read-Host 'GitHub token' -AsSecureString
  ConvertFrom-SecureString $t | Set-Content -Encoding Ascii (Join-Path $home2 'github-token.dpapi')
}

# 7. Elite Observatory: the plugin, and where to find this folder
function Get-ObsPaths {   # Z's callouts file and Explorer's custom criteria file, from Observatory's newest user.config
  $r = @{ callouts = $null; criteria = $null }
  try {
    $cfg = $ObsSettings
    if (-not $cfg) {
      $cfg = Get-ChildItem -LiteralPath (Join-Path $env:LOCALAPPDATA 'ObservatoryCore') -Recurse -Filter user.config -ErrorAction Stop |
        Sort-Object { $v = [version]'0.0'; [void][version]::TryParse($_.Directory.Name, [ref]$v); $v } | Select-Object -Last 1 -ExpandProperty FullName
    }
    if ($cfg) {
      [xml]$x = Get-Content -Raw -LiteralPath $cfg
      $node = $x.SelectNodes('//setting') | Where-Object { $_.name -eq 'PluginSettings' } | Select-Object -First 1
      $j = $node.value | ConvertFrom-Json
      foreach ($p in $j.PSObject.Properties) {
        $o = $p.Value
        if ($o -and ($o.PSObject.Properties.Name -contains 'CalloutsFile') -and $o.CalloutsFile) { $r.callouts = [Environment]::ExpandEnvironmentVariables($o.CalloutsFile) }
        if ($o -and ($o.PSObject.Properties.Name -contains 'CustomCriteriaFile') -and $o.CustomCriteriaFile) { $r.criteria = [Environment]::ExpandEnvironmentVariables($o.CustomCriteriaFile) }
      }
    }
  } catch {}
  return $r
}
function Backup-File([string]$p) {   # a timestamped copy in backups\, checked by sha256; never over an earlier copy
  $bk = Join-Path $home2 'backups'
  New-Item -ItemType Directory -Force $bk | Out-Null
  $stem = [IO.Path]::GetFileNameWithoutExtension($p) + '.' + (Get-Date -Format 'yyyyMMdd-HHmmss'); $ext = [IO.Path]::GetExtension($p)
  $dest = Join-Path $bk ($stem + $ext); $n = 1
  while (Test-Path -LiteralPath $dest) { $dest = Join-Path $bk ('{0}-{1}{2}' -f $stem, $n, $ext); $n++ }
  Copy-Item -LiteralPath $p -Destination $dest
  if ((Sha $p) -ne (Sha $dest)) { Fail "the backup of $p did not match its original" }
  Say "backed up: $p -> $dest"
}
function Test-Callouts([string]$p) { try { $null = Get-Content -Raw -LiteralPath $p | ConvertFrom-Json; return $true } catch { return $false } }
if (-not $NoHome) {
  Set-Content -LiteralPath (Join-Path $home2 'home.txt') -Value $Kit -Encoding UTF8
  # 7a. the callouts files (his word, 1 Dec 2026): Z's callouts file and Observatory Explorer's custom criteria file,
  #     both found from Observatory's own settings; an existing one stays in use and is backed up first; a missing one can
  #     be given by path; neither app's settings are changed
  $obsp = Get-ObsPaths
  $coDefault = Join-Path (Join-Path $env:LOCALAPPDATA 'ZW-ShipsComputer') 'callouts.json'
  $co = Join-Path $home2 'callouts.json'
  if ($obsp.callouts -and ($obsp.callouts -ne $coDefault)) { $co = $obsp.callouts }   # the plugin's setting points elsewhere: that file is its own
  $ask = [Environment]::UserInteractive
  $typed = $CalloutsFrom
  $had = Test-Path -LiteralPath $co -PathType Leaf; $copied = $false
  if ($had) {
    Backup-File $co
    Say "Z's callouts file found: $co"
    if (-not $typed -and $ask) { $typed = "$(Read-Host 'Press Enter to keep it, or type the path of another callouts file to copy in')".Trim().Trim('"') }
  } else {
    Say "No callouts file yet at $co."
    if (-not $typed -and $ask) { $typed = "$(Read-Host 'Type the path of your own callouts file to copy in, x for the exobiology set, or press Enter for the starter file')".Trim().Trim('"') }
  }
  $from = $null
  if ($typed -eq 'x') { $from = Join-Path $Kit 'observatory\callouts.exobiology.json' } elseif ($typed) { $from = $typed }
  if ($from) {
    if (-not (Test-Path -LiteralPath $from -PathType Leaf)) { Say "No file at $from; Z's callouts file is left as it was." }
    elseif (-not (Test-Callouts $from)) { Say "$from is not a callouts file it can read (not JSON); Z's callouts file is left as it was." }
    elseif ((Test-Path -LiteralPath $co) -and ((Resolve-Path -LiteralPath $from).Path -eq (Resolve-Path -LiteralPath $co).Path)) { Say "That is the file already in use: $co" }
    else { New-Item -ItemType Directory -Force (Split-Path -Parent $co) | Out-Null; Copy-Item -LiteralPath $from -Destination $co -Force; $copied = $true; Say "copied in: $from -> $co" }
  }
  if ($had -and -not $copied) { Say "Z's callouts file stays in use: $co" }
  if (-not (Test-Path -LiteralPath $co)) { New-Item -ItemType Directory -Force (Split-Path -Parent $co) | Out-Null; Copy-Item -LiteralPath (Join-Path $Kit 'observatory\callouts.example.json') -Destination $co; Say "A starter callouts file: $co" }
  $cr = $obsp.criteria
  if ($CriteriaFile) { $cr = $CriteriaFile }
  if ($cr -and (Test-Path -LiteralPath $cr -PathType Leaf)) { Backup-File $cr; Say "Observatory's custom criteria file stays in use, untouched: $cr" }
  else {
    if ($cr) { Say "Observatory's custom criteria file was not found at $cr." } else { Say 'No Observatory custom criteria file was found in its settings.' }
    if ($ask -and -not $CriteriaFile) {
      $t = "$(Read-Host 'If you use one, type its path to back it up, or press Enter to skip')".Trim().Trim('"')
      if ($t -and (Test-Path -LiteralPath $t -PathType Leaf)) { Backup-File $t } elseif ($t) { Say "No file at $t; nothing backed up." }
    }
  }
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
  Say 'Starting the ship''s computer: it greets you in about a minute. Its page: http://127.0.0.1:8765/'
}
Say 'From now on Observatory starts and stops it by itself. Without Observatory: START.bat and STOP.bat.'
