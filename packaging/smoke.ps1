# Установка setup.exe, анализ тестовой папки установленной программой, запуск окна, удаление.
$ErrorActionPreference = "Stop"
trap { Write-Host "::error title=Проверка setup.exe::$($_.Exception.Message -replace "`r?`n", '%0A')"; exit 1 }

$dir = Join-Path $env:RUNNER_TEMP "Программа"
$p = Start-Process dist\setup.exe -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$dir`"" -Wait -PassThru
if ($p.ExitCode) { throw "setup.exe завершился с кодом $($p.ExitCode)" }
$exe = Join-Path $dir "ReestrDogovorov.exe"
if (!(Test-Path $exe)) { throw "Программа не установлена" }

$docs = Join-Path $env:RUNNER_TEMP "Тестовые договоры"
$env:PYTHONPATH = "tests;."
python packaging/make_samples.py $docs
if ($LASTEXITCODE) { throw "Не созданы тестовые договоры" }
$out = Join-Path $env:RUNNER_TEMP "result.json"
$errlog = Join-Path $env:APPDATA "ReestrDogovorov\error.log"
$p = Start-Process $exe -ArgumentList "--selftest `"$docs`" `"$out`"" -PassThru
if (!$p.WaitForExit(120000)) { $p.Kill(); throw "Самопроверка зависла" }
if (!(Test-Path $out)) { throw "Самопроверка не прошла: $(Get-Content $errlog -Raw -ErrorAction SilentlyContinue)" }
$r = Get-Content $out -Raw -Encoding utf8 | ConvertFrom-Json -DateKind String
$c = @($r.registry.contracts)
if ("$($r.build)" -ne $env:BUILD) { throw "Номер сборки в программе: $($r.build)" }
if ($c.Count -ne 1 -or $c[0].end -ne "2027-12-31" -or @($c[0].amendments).Count -ne 1) { throw "Неверный реестр: $($c | ConvertTo-Json -Depth 6 -Compress)" }

$p = Start-Process $exe -ArgumentList "--folder `"$docs`"" -PassThru
$title = ""
foreach ($i in 1..40) {
  Start-Sleep 1
  if ($p.HasExited) { throw "Окно закрылось: $(Get-Content $errlog -Raw -ErrorAction SilentlyContinue)" }
  $p.Refresh(); $title = $p.MainWindowTitle
  if ($title) { break }
}
if ($r.webview2 -and $title -ne "Реестр договоров") { throw "Окно программы не появилось (заголовок: '$title')" }
# Интерфейс загрузился, если страница сама запросила анализ: программа сохраняет папку в настройках
$port = (Get-NetTCPConnection -OwningProcess $p.Id -State Listen | Select-Object -First 1).LocalPort
$html = (Invoke-WebRequest "http://127.0.0.1:$port/").Content
if ($html -notmatch "Реестр договоров") { throw "Интерфейс не отвечает" }
Start-Sleep 3
$net = @(Get-NetTCPConnection -RemotePort $port -ErrorAction SilentlyContinue).Count
Write-Host "::notice title=Проверка setup.exe::Окно: '$title', WebView2: $($r.webview2), соединений интерфейса: $net"
Stop-Process -Id $p.Id -Force

$un = Start-Process (Join-Path $dir "unins000.exe") -ArgumentList "/VERYSILENT /NORESTART" -Wait -PassThru
if ($un.ExitCode) { throw "Удаление завершилось с кодом $($un.ExitCode)" }
