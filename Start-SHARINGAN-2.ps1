[CmdletBinding()]
param([switch]$ExampleHand)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$server = Join-Path $root 'source\target\release\sharingan-serve.exe'
$blueprint = Join-Path $root 'weights\sharingan-2.plcp'
$buckets = Join-Path $root 'buckets-200'
$logs = Join-Path $root 'logs'
$expectedBytes = 169906172488
$port = 8092
$baseUrl = "http://127.0.0.1:$port"

if ((Get-Item -LiteralPath $blueprint -ErrorAction SilentlyContinue).Length -ne $expectedBytes) {
    throw "The full SHARINGAN-2 strategy file is missing or incomplete at $blueprint."
}
foreach ($path in @($server, (Join-Path $buckets 'flop.u16'), (Join-Path $buckets 'turn.u16'), (Join-Path $buckets 'river.u16'))) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Missing SHARINGAN-2 file at $path."
    }
}

$listeners = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
if ($listeners.Count -gt 0) {
    foreach ($listener in $listeners) {
        $owner = Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue
        if ($listener.LocalAddress -ne '127.0.0.1' -or $owner.Path -ne $server) {
            throw "Port $port is already in use. SHARINGAN-2 left the existing listener running."
        }
    }
} else {
    $serverArgs = @(
        '--blueprint', ('"{0}"' -f $blueprint),
        '--buckets', ('"{0}"' -f $buckets),
        '--sizing', 'medium',
        '--model-id', 'sharingan-2',
        '--bind', "127.0.0.1:$port",
        '--no-auth'
    )
    $serverProcess = Start-Process -FilePath $server -ArgumentList $serverArgs -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logs 'server.out.log') -RedirectStandardError (Join-Path $logs 'server.err.log')
}

$info = $null
$deadline = [DateTime]::UtcNow.AddSeconds(40)
do {
    try {
        $info = Invoke-RestMethod -Uri "$baseUrl/v1/info" -TimeoutSec 2 -ErrorAction Stop
    } catch {
        if ($serverProcess -and $serverProcess.HasExited) {
            throw "SHARINGAN-2 exited during startup. See $(Join-Path $logs 'server.err.log')."
        }
        Start-Sleep -Milliseconds 250
    }
} while (-not $info -and [DateTime]::UtcNow -lt $deadline)

if (-not $info) {
    throw "SHARINGAN-2 did not respond at $baseUrl. See $(Join-Path $logs 'server.err.log')."
}
if ($info.model_id -ne 'sharingan-2' -or $info.blueprint.file_bytes -ne $expectedBytes -or $info.blueprint.path -ne $blueprint) {
    throw "The local server reports a different strategy file."
}

Write-Host "SHARINGAN-2 is running at $baseUrl"
Write-Host "Status  $baseUrl/v1/info"
Write-Host "Decide  POST $baseUrl/v1/act"
if ($ExampleHand) {
    $examplePath = Join-Path $root 'example-hand.json'
    Invoke-RestMethod -Uri "$baseUrl/v1/act" -Method Post -ContentType 'application/json' -InFile $examplePath -TimeoutSec 15 |
        ConvertTo-Json -Depth 10
}
