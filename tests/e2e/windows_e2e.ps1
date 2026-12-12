<#
 Layer-2 end-to-end test for the Windows build. Runs on the self-hosted runner (real WSL2, LAN access
 to the local RustFS/license server). Everything is silent / headless: no clicking.

 Required env:
   E2E_INSTALLER        path to the (ORARAKSHA_ENV=local) NSIS installer
   E2E_API              license API base, e.g. http://10.10.6.80/oraraksha/api
   E2E_ADMIN_USER/PASS  admin credentials used to create throw-away test keys
 Optional: E2E_INSTALL_ROOT (default D:\OraRakshaE2E), E2E_OUT (artifact dir, default .\e2e-out)
#>
$ErrorActionPreference = 'Stop'
$Out = if ($env:E2E_OUT) { $env:E2E_OUT } else { '.\e2e-out' }
$Root = if ($env:E2E_INSTALL_ROOT) { $env:E2E_INSTALL_ROOT } else { 'D:\OraRakshaE2E' }
$Api = $env:E2E_API
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$script:failures = @()
function Check([string]$name, [bool]$ok, [string]$detail = '') {
  if ($ok) { Write-Host "PASS  $name" } else { Write-Host "FAIL  $name $detail"; $script:failures += $name }
}
function Wsl([string]$cmd) { (& wsl.exe -d OraRaksha -u root -- bash -lc $cmd 2>&1 | Out-String).Trim() }

# ---------- admin helpers: throw-away keys ----------
$login = Invoke-RestMethod -Method Post -Uri "$Api/auth/login" -ContentType 'application/json' `
  -Body (@{ username = $env:E2E_ADMIN_USER; password = $env:E2E_ADMIN_PASS } | ConvertTo-Json)
$H = @{ Authorization = "Bearer $($login.access_token)" }
function New-Key($body) { Invoke-RestMethod -Method Post -Uri "$Api/admin/keys" -Headers $H -ContentType 'application/json' -Body ($body | ConvertTo-Json) }
$good = New-Key @{ label = 'e2e-good'; days = 1; max_analyses = 2 }
$revoked = New-Key @{ label = 'e2e-revoked'; days = 1; max_analyses = 2 }
Invoke-RestMethod -Method Post -Uri "$Api/admin/keys/$($revoked.id)/revoke" -Headers $H | Out-Null

# ---------- reset to a clean machine ----------
Write-Host '== reset =='
Get-Process -Name 'OraRaksha*','oraraksha*' -ErrorAction SilentlyContinue | Stop-Process -Force
wsl.exe --shutdown 2>$null
wsl.exe --unregister OraRaksha 2>$null | Out-Null
if (Test-Path $Root) { Remove-Item -Recurse -Force $Root }
Remove-Item -Recurse -Force "$env:APPDATA\org.nibmg.oraraksha" -ErrorAction SilentlyContinue

# ---------- silent install ----------
Write-Host '== silent install =='
$drivesBefore = (Get-PSDrive -PSProvider FileSystem).Name + (Get-Volume | ForEach-Object { "$($_.DriveLetter)" })
$p = Start-Process -FilePath $env:E2E_INSTALLER -ArgumentList '/S' -Wait -PassThru
Check 'installer exits 0' ($p.ExitCode -eq 0) "exit=$($p.ExitCode)"
$exe = Get-ChildItem -Path "$env:LOCALAPPDATA","$env:ProgramFiles" -Recurse -Filter '*.exe' -ErrorAction SilentlyContinue |
  Where-Object { $_.Name -match '^(OraRaksha|oraraksha-desktop)\.exe$' } | Select-Object -First 1
Check 'app binary installed' ($null -ne $exe)
$res = Get-ChildItem -Path $exe.DirectoryName -Recurse -Filter 'oraraksha-wsl-rootfs.tar.gz' -ErrorAction SilentlyContinue | Select-Object -First 1
Check 'rootfs bundled in installer (no download)' ($null -ne $res)

function Run-Headless([string]$key, [int]$timeoutSec) {
  Remove-Item "$env:APPDATA\org.nibmg.oraraksha\headless-result.json" -ErrorAction SilentlyContinue
  $env:ORARAKSHA_ACCESS_KEY = $key
  $env:ORARAKSHA_ENV = 'local'
  $env:ORARAKSHA_INSTALL_ROOT = $Root
  $proc = Start-Process -FilePath $exe.FullName -ArgumentList '--headless' -PassThru
  $deadline = (Get-Date).AddSeconds($timeoutSec)
  $result = $null
  while ((Get-Date) -lt $deadline -and -not $result) {
    Start-Sleep -Seconds 5
    $f = "$env:APPDATA\org.nibmg.oraraksha\headless-result.json"
    if (Test-Path $f) { $result = Get-Content $f -Raw | ConvertFrom-Json }
  }
  return @{ proc = $proc; result = $result }
}
function Status() {
  $f = Join-Path $Out 'status.json'
  & $exe.FullName --status-file $f
  Start-Sleep -Seconds 2
  Get-Content $f -Raw | ConvertFrom-Json
}

# ---------- negative: wrong key, revoked key ----------
Write-Host '== wrong key =='
$r = Run-Headless 'ORK-AAAAA-BBBBB-CCCCC-DDDDD' 120
Check 'wrong key rejected' ($r.result -and -not $r.result.ok -and $r.result.error -match 'invalid_key') ($r.result | ConvertTo-Json -Compress)
Stop-Process -Id $r.proc.Id -Force -ErrorAction SilentlyContinue
Write-Host '== revoked key =='
$r = Run-Headless $revoked.key 120
Check 'revoked key rejected' ($r.result -and -not $r.result.ok -and $r.result.error -match 'revoked') ($r.result | ConvertTo-Json -Compress)
Stop-Process -Id $r.proc.Id -Force -ErrorAction SilentlyContinue
Check 'no WSL distro created by rejected keys' (-not ((wsl.exe -l -q | Out-String) -match 'OraRaksha'))

# ---------- positive: good key, full bootstrap ----------
Write-Host '== good key: full bootstrap (WSL import, pixi, mount) =='
$r = Run-Headless $good.key 3600
Check 'bootstrap succeeded' ($r.result -and $r.result.ok) ($r.result | ConvertTo-Json -Compress)
$st = Status
$st | ConvertTo-Json -Depth 6 | Set-Content (Join-Path $Out 'status-after-bootstrap.json')
Check 'license valid'              ($st.license.state -eq 'valid')
Check 'remaining = 2'              ($st.license.remaining -eq 2)
Check 'WSL distro present'         ($st.wsl_distro_present)
Check 'bucket mounted'             ($st.bucket_mounted)
Check 'services up'                ($st.services_up)

# ---------- invisible mount: no new drive ----------
$drivesAfter = (Get-PSDrive -PSProvider FileSystem).Name + (Get-Volume | ForEach-Object { "$($_.DriveLetter)" })
$new = Compare-Object $drivesBefore $drivesAfter | Where-Object { $_.SideIndicator -eq '=>' }
Check 'no new Windows drive appeared' (-not $new) ($new | Out-String)

# ---------- references readable + read-only, exec bit ----------
Check 'reference genome readable via mount' ((Wsl 'test -s /app/resources/hg38/GRCh38.p14.genome.fa && echo yes') -eq 'yes')
Check 'mount is read-only'                  ((Wsl 'touch /app/resources/__w 2>&1; test ! -e /app/resources/__w && echo ro') -match 'ro$')
Check 'mapinsights tools executable'        ((Wsl 'ls /app/resources/mapinsights | head -1 | xargs -I{} test -x /app/resources/mapinsights/{} && echo ok') -match 'ok')
Check 'credentials not in app files'        (-not (Select-String -Path "$Root\data\.tmp\license.json" -Pattern 'SecretAccessKey|session_token' -Quiet))
Check 'credentials only in tmpfs'           ((Wsl 'df --output=fstype /run/oraraksha | tail -1') -match 'tmpfs')

# ---------- quota enforced by the real backend gate inside the distro ----------
Write-Host '== quota gate (inside distro) =='
$gate = 'cd /app/backend && LICENSE_ENFORCE=true LICENSE_FILE=/app/data/.tmp/license.json /app/workflow/.pixi/envs/default/bin/python -c "import sys; from app.services.license_gate import enforce; enforce(sys.argv[1]); print(\"allowed\")" '
Check 'analysis 1 allowed'   ((Wsl ($gate + 'e2e-1')) -match 'allowed')
Check 'analysis 1 idempotent'((Wsl ($gate + 'e2e-1')) -match 'allowed')
Check 'analysis 2 allowed'   ((Wsl ($gate + 'e2e-2')) -match 'allowed')
Check 'analysis 3 blocked (quota)' ((Wsl ($gate + 'e2e-3')) -match 'quota_exhausted')
$keys = Invoke-RestMethod -Uri "$Api/admin/keys" -Headers $H
Check 'server counted exactly 2' ((($keys | Where-Object { $_.id -eq $good.id }).used_analyses) -eq 2)

# ---------- offline lease ----------
Write-Host '== admin extend =='
Invoke-RestMethod -Method Post -Uri "$Api/admin/keys/$($good.id)/extend" -Headers $H -ContentType 'application/json' -Body (@{ add_analyses = 5 } | ConvertTo-Json) | Out-Null
$off = (Wsl ($gate + 'e2e-4'))
Check 'extended quota allows analysis' ($off -match 'allowed')

# ---------- revocation propagates ----------
Write-Host '== revoke while installed =='
Invoke-RestMethod -Method Post -Uri "$Api/admin/keys/$($good.id)/revoke" -Headers $H | Out-Null
Check 'revoked key blocks new analysis' ((Wsl ($gate + 'e2e-5')) -match 'revoked')

# ---------- teardown + artifacts ----------
Stop-Process -Id $r.proc.Id -Force -ErrorAction SilentlyContinue
Copy-Item "$env:APPDATA\org.nibmg.oraraksha\*.json" $Out -ErrorAction SilentlyContinue
Copy-Item "$Root\data\.tmp\*.log" $Out -ErrorAction SilentlyContinue
wsl.exe --shutdown 2>$null
if ($script:failures.Count -gt 0) { Write-Host "`nFAILED: $($script:failures -join ', ')"; exit 1 }
Write-Host "`nALL E2E CHECKS PASSED"
