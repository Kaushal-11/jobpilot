# Reports which tools JobPilot needs are installed. Read-only: installs nothing.
# Usage: .\scripts\check_env.ps1

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$missing = 0

function Write-Check {
    param([string]$Name, [bool]$Ok, [string]$Detail, [string]$Needed)
    $mark = if ($Ok) { '[ok]  ' } else { '[miss]' }
    $color = if ($Ok) { 'Green' } else { 'Yellow' }
    Write-Host ("{0} {1,-10} {2}" -f $mark, $Name, $Detail) -ForegroundColor $color
    if (-not $Ok -and $Needed) { Write-Host ("        needed for: {0}" -f $Needed) -ForegroundColor DarkGray }
}

function Find-Tool {
    param([string[]]$Names, [string[]]$ExtraPaths = @())
    foreach ($n in $Names) {
        $cmd = Get-Command $n -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
    }
    foreach ($p in $ExtraPaths) { if (Test-Path $p) { return $p } }
    return $null
}

function Get-FirstLine {
    param([string]$Exe, [string[]]$ToolArgs)
    try { return ((& $Exe @ToolArgs 2>&1) | Select-Object -First 1).ToString().Trim() } catch { return '' }
}

# Python venv
$venvPy = Join-Path $root 'jp_env\Scripts\python.exe'
$ok = Test-Path $venvPy
$detail = if ($ok) { Get-FirstLine $venvPy @('--version') } else { 'no jp_env (run: py -3.11 -m venv jp_env)' }
Write-Check 'venv' $ok $detail 'backend'
if (-not $ok) { $missing++ }

# Node >= 20.19
$node = Find-Tool @('node')
if ($node) {
    $v = (Get-FirstLine $node @('--version')).TrimStart('v')
    $ver = [version]($v -replace '[^0-9.]', '')
    $ok = $ver -ge [version]'20.19.0'
    $detail = if ($ok) { "v$v" } else { "v$v (need 20.19+ or 22 LTS)" }
} else { $ok = $false; $detail = 'not found' }
Write-Check 'node' $ok $detail 'frontend (Vite 7), n8n'
if (-not $ok) { $missing++ }

# LaTeX toolchain
$mik = @("$env:LOCALAPPDATA\Programs\MiKTeX\miktex\bin\x64", "$env:ProgramFiles\MiKTeX\miktex\bin\x64")
foreach ($t in @('latexmk', 'pdflatex', 'xelatex')) {
    $exe = Find-Tool @($t) ($mik | ForEach-Object { Join-Path $_ "$t.exe" })
    $detail = if ($exe) { Get-FirstLine $exe @('--version') } else { 'not found (install MiKTeX)' }
    Write-Check $t ([bool]$exe) $detail 'Phase 2 (CV compile)'
    if (-not $exe) { $missing++ }
}

$perl = Find-Tool @('perl') @('C:\Strawberry\perl\bin\perl.exe')
$detail = if ($perl) { $perl } else { 'not found (install Strawberry Perl; latexmk needs it)' }
Write-Check 'perl' ([bool]$perl) $detail 'Phase 2 (latexmk)'
if (-not $perl) { $missing++ }

# Claude Code CLI
$claude = Find-Tool @('claude') @("$env:USERPROFILE\.local\bin\claude.exe")
if ($claude) {
    $onPath = [bool](Get-Command claude -ErrorAction SilentlyContinue)
    $detail = (Get-FirstLine $claude @('--version')) + $(if ($onPath) { '' } else { "  (not on PATH: $claude)" })
} else { $detail = 'not found' }
Write-Check 'claude' ([bool]$claude) $detail 'Phase 3 (claude -p)'
if (-not $claude) { $missing++ }

# n8n
$n8n = Find-Tool @('n8n')
$detail = if ($n8n) { $n8n } else { 'not found (npm i -g n8n)' }
Write-Check 'n8n' ([bool]$n8n) $detail 'Phase 8'
if (-not $n8n) { $missing++ }

Write-Host ''
if ($missing -eq 0) { Write-Host 'All tools found.' -ForegroundColor Green }
else { Write-Host "$missing item(s) missing. See 'needed for' to know when each matters." -ForegroundColor Yellow }
