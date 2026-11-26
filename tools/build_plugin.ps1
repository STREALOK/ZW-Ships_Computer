<#
Builds the Observatory plugin and packs it as observatory\ObservatoryNicole.eop (a zip of the plugin DLL and its
deps.json, the form Elite Observatory loads from its plugins folder).
Needs the .NET 8 SDK and an Elite Observatory install (for ObservatoryFramework.dll).
  powershell -ExecutionPolicy Bypass -File tools\build_plugin.ps1 [-Dotnet <path to dotnet.exe>]
Made by Rook and Claudia, 2026. MIT licence.
#>
param([string]$Dotnet = 'dotnet')
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$proj = Join-Path $repo 'observatory\ObservatoryNicole.csproj'
$out = Join-Path $repo 'observatory\bin\out'
& $Dotnet build $proj -c Release -o $out --nologo -v q
if ($LASTEXITCODE -ne 0) { Write-Host 'FAILED: build'; exit 1 }
$eop = Join-Path $repo 'observatory\ObservatoryNicole.eop'
if (Test-Path $eop) { Remove-Item $eop -Force }
Compress-Archive -Path (Join-Path $out 'ObservatoryNicole.dll'), (Join-Path $out 'ObservatoryNicole.deps.json') -DestinationPath ($eop + '.zip')
Move-Item ($eop + '.zip') $eop
Write-Host ('built {0} ({1} bytes, sha256 {2})' -f $eop, (Get-Item $eop).Length, (Get-FileHash $eop -Algorithm SHA256).Hash.ToLower())
