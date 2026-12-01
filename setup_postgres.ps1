param([Parameter(Mandatory)][string]$Archive)

$ErrorActionPreference = 'Stop'
$admin = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this script from an elevated local PowerShell console.'
}

$install = 'C:/Program Files/PostgreSQL/17'
$data = 'C:/ProgramData/PostgreSQL/retail-orders-17'
$service = 'postgresql-retail-17'
if ((Test-Path -LiteralPath $install) -or (Test-Path -LiteralPath $data) -or
    (Get-Service -Name $service -ErrorAction SilentlyContinue)) {
    throw 'An installation path or service already exists. Inspect it before resuming.'
}
if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() |
    Where-Object Port -eq 5432) {
    throw 'Port 5432 is occupied.'
}
$expected = '520c8c6f19abb3b31fa83ec5e486e2f769eedd7593d94e60a7cda8a5bfb4df91'
if ((Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash -ne $expected) {
    throw 'The archive differs from the published EDB checksum.'
}

function Invoke-Checked($Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program exited with status $LASTEXITCODE." }
}

$extract = Join-Path ([IO.Path]::GetTempPath()) ('pgsql-' + [guid]::NewGuid())
Expand-Archive -LiteralPath $Archive -DestinationPath $extract
$package = Join-Path $extract 'pgsql'
$postgres = Join-Path $package 'bin/postgres.exe'
Get-AuthenticodeSignature -LiteralPath $postgres | Select-Object Status
$version = & $postgres --version
if ($LASTEXITCODE -ne 0 -or $version -notmatch '^postgres \(PostgreSQL\) 17\.12$') {
    throw "Unexpected postgres version: $version"
}
$version
New-Item -ItemType Directory -Path (Split-Path -Parent $install) -Force | Out-Null
Move-Item -LiteralPath $package -Destination $install
$bin = Join-Path $install 'bin'
New-Item -ItemType Directory -Path $data | Out-Null
Invoke-Checked icacls.exe @($data, '/inheritance:r', '/grant:r',
    '*S-1-5-32-544:(OI)(CI)F', '*S-1-5-18:(OI)(CI)F', '*S-1-5-19:(OI)(CI)M')

Write-Host 'Enter the PostgreSQL postgres password privately at the initdb prompts.'
Invoke-Checked (Join-Path $bin 'initdb.exe') @('-D', $data, '-U', 'postgres',
    '--encoding=UTF8', '--locale=C', '--auth=scram-sha-256', '--pwprompt')
Add-Content -Encoding ASCII -LiteralPath (Join-Path $data 'postgresql.conf') -Value @(
    "listen_addresses = '127.0.0.1,::1'", 'port = 5432', "password_encryption = 'scram-sha-256'"
)
Set-Content -Encoding ASCII -LiteralPath (Join-Path $data 'pg_hba.conf') -Value @(
    'host all postgres 127.0.0.1/32 scram-sha-256',
    'host all postgres ::1/128 scram-sha-256',
    'host retail_orders,retail_orders_rollback retail_loader 127.0.0.1/32 scram-sha-256',
    'host retail_orders,retail_orders_rollback retail_loader ::1/128 scram-sha-256'
)
Invoke-Checked (Join-Path $bin 'pg_ctl.exe') @('register', '-D', $data, '-N', $service, '-S', 'demand')
Invoke-Checked sc.exe @('config', $service, 'obj=', 'NT AUTHORITY\LocalService')
Start-Service -Name $service
$bindings = @([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() |
    Where-Object Port -eq 5432)
if (!$bindings -or ($bindings | Where-Object { ![Net.IPAddress]::IsLoopback($_.Address) })) {
    Stop-Service -Name $service
    throw 'PostgreSQL listener verification failed.'
}
$bindings | Format-Table
$psql = Join-Path $bin 'psql.exe'
Invoke-Checked $psql @('-X', '-h', '127.0.0.1', '-p', '5432', '-U', 'postgres',
    '-d', 'postgres', '-W', '-v', 'ON_ERROR_STOP=1',
    '-c', 'SELECT version(), inet_server_addr(), inet_server_port();',
    '-f', (Join-Path $PSScriptRoot 'setup_database.sql'))
