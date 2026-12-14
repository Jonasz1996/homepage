# homepage: install or update with Docker Desktop in one line (Windows, PowerShell 5.1 or 7).
#
#   irm https://docs.jbogaert.be/homepage/install.ps1 | iex
#
# Running the same command again updates: the existing .env is never overwritten, only compose.yaml and the images
# are refreshed. Options (environment variables): HOMEPAGE_DIR (default %USERPROFILE%\homepage), HTTP_PORT (8080),
# HOMEPAGE_TAAL (en or nl), HOMEPAGE_RAW (base URL of the repository files, for a fork or a mirror).

$ErrorActionPreference = 'Stop'

& {
    $Repo = 'homepage'
    $Raw = if ($env:HOMEPAGE_RAW) { $env:HOMEPAGE_RAW } else { "https://raw.githubusercontent.com/jbogaert-labs/$Repo/main" }
    $Docs = "https://docs.jbogaert.be/$Repo/"
    $Dir = if ($env:HOMEPAGE_DIR) { $env:HOMEPAGE_DIR } else { Join-Path $env:USERPROFILE $Repo }

    # Minimum and recommended requirements: the same values as the table in README.md and docs/install.md.
    $MinRamMB = 1024; $RecRamMB = 2048
    $MinDiskGB = 5; $RecDiskGB = 20

    function Say([string]$m) { Write-Host "==> $m" }
    function Warn([string]$m) { Write-Warning $m }
    function Fail([string]$m) { Write-Host "error: $m" -ForegroundColor Red; throw $m }

    # 1. Memory.
    $ramMB = [int]((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1MB)
    if ($ramMB -lt $MinRamMB) { Fail "$ramMB MB RAM, at least $MinRamMB MB needed." }
    elseif ($ramMB -lt $RecRamMB) { Warn "$ramMB MB RAM; $RecRamMB MB is recommended." }
    Say "RAM: $ramMB MB"

    # 2. Free disk space on the drive of the install directory.
    $drive = (Split-Path -Qualifier $Dir).TrimEnd(':')
    $freeGB = [int]((Get-PSDrive -Name $drive).Free / 1GB)
    if ($freeGB -lt $MinDiskGB) { Fail "$freeGB GB free on ${drive}:, at least $MinDiskGB GB needed." }
    elseif ($freeGB -lt $RecDiskGB) { Warn "$freeGB GB free on ${drive}:; $RecDiskGB GB is recommended." }
    Say "Free disk on ${drive}: $freeGB GB"

    # 3. Docker Desktop.
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Host 'Docker Desktop is not installed.'
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            $a = Read-Host 'Install it now with winget? [y/N]'
            if ($a -match '^(y|yes|j|ja)$') {
                winget install -e --id Docker.DockerDesktop --accept-package-agreements --accept-source-agreements
                Write-Host ''
                Say 'Docker Desktop is installed. Start Docker Desktop (a restart of Windows may be needed), then run this command again:'
                Write-Host "    irm $($Docs)install.ps1 | iex"
                return
            }
        }
        Fail 'Docker Desktop is needed: https://docs.docker.com/desktop/setup/install/windows-install/ (or: winget install -e --id Docker.DockerDesktop)'
    }
    docker info *> $null
    if ($LASTEXITCODE -ne 0) { Fail 'Docker is installed but not running. Start Docker Desktop, wait until it says "running", and run this command again.' }
    docker compose version *> $null
    if ($LASTEXITCODE -ne 0) { Fail 'Docker Compose v2 is missing (docker compose). Update Docker Desktop.' }
    Say (docker compose version | Select-Object -First 1)

    # 4. compose.yaml from the repository (always the newest: that is how the same command updates).
    New-Item -ItemType Directory -Force -Path $Dir | Out-Null
    Set-Location $Dir
    Say "Directory: $Dir"
    Invoke-WebRequest -UseBasicParsing -Uri "$Raw/compose.yaml" -OutFile (Join-Path $Dir 'compose.yaml')

    # 5. .env with random secrets, only when there is none yet: never overwrite an existing one.
    $envFile = Join-Path $Dir '.env'
    if (Test-Path $envFile) {
        Say '.env exists, kept (update)'
    } else {
        $bytes = New-Object byte[] 24
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        $rng.GetBytes($bytes)
        $rng.Dispose()
        $pw = -join ($bytes | ForEach-Object { $_.ToString('x2') })
        $port = if ($env:HTTP_PORT) { $env:HTTP_PORT } else { '8080' }
        $taal = if ($env:HOMEPAGE_TAAL) { $env:HOMEPAGE_TAAL } else { 'en' }
        $lines = @(
            "# Made by install.ps1 on $((Get-Date).ToUniversalTime().ToString('yyyy-MM-dd')). Kept on updates.",
            "POSTGRES_PASSWORD=$pw",
            'HOMEPAGE_VERSION=latest',
            "HOMEPAGE_TAAL=$taal",
            'TZ=UTC',
            "HTTP_PORT=$port",
            'SYSLOG_PORT=514',
            '# IP of your reverse proxy (e.g. Nginx Proxy Manager). Empty = the whole LAN may open the dashboard directly.',
            'HOMEPAGE_NPM_IP='
        )
        # UTF-8 without BOM and LF line ends: what docker compose expects.
        [System.IO.File]::WriteAllText($envFile, ($lines -join "`n") + "`n", (New-Object System.Text.UTF8Encoding $false))
        # Only the current user may read it (the Windows equivalent of chmod 600).
        icacls $envFile /inheritance:r /grant:r "$($env:USERNAME):(R,W)" | Out-Null
        Say 'New .env with random secrets (only readable by you)'
    }

    # 6. Start or update.
    Say 'Pulling images'
    docker compose pull
    if ($LASTEXITCODE -ne 0) { Fail 'docker compose pull failed.' }
    Say 'Starting'
    docker compose up -d --remove-orphans
    if ($LASTEXITCODE -ne 0) { Fail 'docker compose up failed.' }

    $port = ((Get-Content $envFile | Where-Object { $_ -like 'HTTP_PORT=*' } | Select-Object -Last 1) -replace '^HTTP_PORT=', '')
    if (-not $port) { $port = '8080' }
    $url = "http://localhost:$port"
    $code = ''
    for ($i = 0; $i -lt 30 -and -not $code; $i++) {
        $line = docker compose logs api 2>$null | Select-String 'setup code for the first account\): *(.+)$' | Select-Object -Last 1
        if ($line) { $code = $line.Matches[0].Groups[1].Value.Trim() } else { Start-Sleep -Seconds 2 }
    }

    Write-Host ''
    Say "Ready: $url"
    if ($code) { Say "Setup code for the first account: $code" }
    Say "Documentation: $Docs"
    Say 'Update later: run the same command again.'
    Start-Process $url
}
