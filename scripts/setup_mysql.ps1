# Configure a freshly-installed MySQL Server 8.4 for the Face Scanner app.
#
# Run from an *elevated* PowerShell window (right-click -> Run as administrator):
#
#     cd "C:\Users\Rovin\OneDrive\Documents\React Projects\Face Scanner"
#     powershell -ExecutionPolicy Bypass -File .\scripts\setup_mysql.ps1
#
# Idempotent: re-running is safe; it skips work already done.

param(
    [string]$MysqlBaseDir   = "C:\Program Files\MySQL\MySQL Server 8.4",
    [string]$MysqlDataDir   = "C:\ProgramData\MySQL\MySQL Server 8.4\Data",
    [string]$ServiceName    = "MySQL84",
    [string]$RootPassword   = "Root@FaceScanner2026",
    [string]$AppDatabase    = "facescanner",
    [string]$AppUser        = "facescanner",
    [string]$AppPassword    = "Scanner@FaceScanner2026",
    [string]$ProjectDir     = "C:\Users\Rovin\OneDrive\Documents\React Projects\Face Scanner"
)

$ErrorActionPreference = "Stop"

function Require-Admin {
    $current = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal $current
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        Write-Host "This script must be run as Administrator." -ForegroundColor Red
        Write-Host "Right-click PowerShell -> Run as administrator, then re-run this script." -ForegroundColor Yellow
        exit 1
    }
}

function Write-Step($msg) { Write-Host "`n>>> $msg" -ForegroundColor Cyan }
function Write-OK($msg)   { Write-Host "    OK: $msg" -ForegroundColor Green }

Require-Admin

$mysqld     = Join-Path $MysqlBaseDir "bin\mysqld.exe"
$mysql      = Join-Path $MysqlBaseDir "bin\mysql.exe"
$mysqladmin = Join-Path $MysqlBaseDir "bin\mysqladmin.exe"

if (-not (Test-Path $mysqld)) {
    Write-Host "mysqld.exe not found at $mysqld" -ForegroundColor Red
    Write-Host "Make sure MySQL 8.4 is installed (winget install Oracle.MySQL)." -ForegroundColor Yellow
    exit 1
}

# ---------------------------------------------------------------------------
# 1. Create my.ini  (only if missing - keeps any custom edits)
# ---------------------------------------------------------------------------
$dataParent = Split-Path $MysqlDataDir -Parent
$myIni      = Join-Path $dataParent "my.ini"

Write-Step "Ensuring config dir $dataParent"
New-Item -ItemType Directory -Path $dataParent -Force | Out-Null
Write-OK $dataParent

if (-not (Test-Path $myIni)) {
    Write-Step "Writing $myIni"
    $iniContent = @"
[mysqld]
basedir="$MysqlBaseDir"
datadir="$MysqlDataDir"
port=3306
default-storage-engine=INNODB
character-set-server=utf8mb4
collation-server=utf8mb4_unicode_ci

[client]
port=3306
default-character-set=utf8mb4

[mysql]
default-character-set=utf8mb4
"@
    Set-Content -Path $myIni -Value $iniContent -Encoding ASCII
    Write-OK "my.ini written"
} else {
    Write-OK "my.ini already exists - leaving it alone"
}

# ---------------------------------------------------------------------------
# 2. Initialize the data directory if missing
# ---------------------------------------------------------------------------
$dataInitialized = (Test-Path (Join-Path $MysqlDataDir "mysql"))
if (-not $dataInitialized) {
    Write-Step "Initializing data directory at $MysqlDataDir"
    if (Test-Path $MysqlDataDir) {
        # Empty leftover folder - remove so mysqld can create it fresh.
        Remove-Item $MysqlDataDir -Recurse -Force
    }
    & $mysqld --defaults-file="$myIni" --initialize-insecure --console
    if ($LASTEXITCODE -ne 0) {
        Write-Host "mysqld --initialize failed (exit $LASTEXITCODE)" -ForegroundColor Red
        exit 1
    }
    Write-OK "Data directory initialized (root has empty password for now)"
} else {
    Write-OK "Data directory already initialized"
}

# ---------------------------------------------------------------------------
# 3. Install + start the Windows service
# ---------------------------------------------------------------------------
$svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if (-not $svc) {
    Write-Step "Installing Windows service '$ServiceName'"
    & $mysqld --install $ServiceName --defaults-file="$myIni"
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Service install failed." -ForegroundColor Red
        exit 1
    }
    Write-OK "Service registered"
} else {
    Write-OK "Service '$ServiceName' already installed"
}

Write-Step "Starting service '$ServiceName'"
Start-Service -Name $ServiceName
$timeout = 30
while (((Get-Service $ServiceName).Status -ne "Running") -and ($timeout -gt 0)) {
    Start-Sleep -Seconds 1
    $timeout--
}
if ((Get-Service $ServiceName).Status -ne "Running") {
    Write-Host "Service did not reach Running state." -ForegroundColor Red
    exit 1
}
Write-OK "Service is running"

# ---------------------------------------------------------------------------
# 4. Set root password (idempotent: try empty first, then with password)
# ---------------------------------------------------------------------------
Write-Step "Setting root password"
$alreadyHasPw = $false
try {
    $null = & $mysql --user=root --password=$RootPassword --execute="SELECT 1;" 2>$null
    if ($LASTEXITCODE -eq 0) { $alreadyHasPw = $true }
} catch { }

if ($alreadyHasPw) {
    Write-OK "Root password is already set to the expected value"
} else {
    & $mysqladmin --user=root password $RootPassword 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Could not set root password. Maybe a different password is already set?" -ForegroundColor Red
        Write-Host "Open MySQL Workbench, connect as root, and run:" -ForegroundColor Yellow
        Write-Host "  ALTER USER 'root'@'localhost' IDENTIFIED BY '$RootPassword';" -ForegroundColor Yellow
        exit 1
    }
    Write-OK "Root password set"
}

# ---------------------------------------------------------------------------
# 5. Create app database + user
# ---------------------------------------------------------------------------
Write-Step "Creating database '$AppDatabase' and user '$AppUser'"
$sql = @"
CREATE DATABASE IF NOT EXISTS \`$AppDatabase\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '$AppUser'@'localhost' IDENTIFIED BY '$AppPassword';
ALTER USER '$AppUser'@'localhost' IDENTIFIED BY '$AppPassword';
GRANT ALL PRIVILEGES ON \`$AppDatabase\`.* TO '$AppUser'@'localhost';
FLUSH PRIVILEGES;
"@
$sql | & $mysql --user=root --password=$RootPassword
if ($LASTEXITCODE -ne 0) {
    Write-Host "Failed to create database/user." -ForegroundColor Red
    exit 1
}
Write-OK "Database '$AppDatabase' and user '$AppUser' ready"

# ---------------------------------------------------------------------------
# 6. Write .env in the project root
# ---------------------------------------------------------------------------
$envPath = Join-Path $ProjectDir ".env"
Write-Step "Writing $envPath"
$envContent = @"
# Auto-generated by scripts/setup_mysql.ps1 on $(Get-Date)
MYSQL_HOST=localhost
MYSQL_PORT=3306
MYSQL_USER=$AppUser
MYSQL_PASSWORD=$AppPassword
MYSQL_DATABASE=$AppDatabase
"@
# Write WITHOUT a BOM - PowerShell's "Set-Content -Encoding UTF8" prepends
# EF BB BF which python-dotenv treats as part of the first variable name.
[System.IO.File]::WriteAllText($envPath, $envContent, [System.Text.UTF8Encoding]::new($false))
Write-OK ".env written"

Write-Host "`n=========================================================" -ForegroundColor Green
Write-Host " MySQL is configured and running." -ForegroundColor Green
Write-Host "=========================================================" -ForegroundColor Green
Write-Host " Service        : $ServiceName (auto-start with Windows)"
Write-Host " Host / Port    : localhost : 3306"
Write-Host " Root password  : $RootPassword"
Write-Host " App database   : $AppDatabase"
Write-Host " App user       : $AppUser"
Write-Host " App password   : $AppPassword"
Write-Host "---------------------------------------------------------"
Write-Host " Open MySQL Workbench and add a connection with the root"
Write-Host " credentials above to inspect tables visually."
Write-Host "---------------------------------------------------------"
Write-Host " Then in the Face Scanner app:"
Write-Host "   Sync  ->  Test Connection  ->  Sync Now"
Write-Host "=========================================================`n" -ForegroundColor Green
