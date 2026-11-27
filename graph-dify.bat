@ECHO OFF
rem Project 'dify' - entry point for this product's own graph database instance.
rem
rem engine = self-built Rust graph DB (source: D:\app\Graph)
rem binary = D:\app\Graph\target\release\graphctl.exe
rem data   = D:\app\dify\platform\data\graphstore
rem port   = http://127.0.0.1:7710  (the user's own instance usually runs on 7700)
rem
rem usage  = <this file> [status|serve|stop|query "<cypher>"]
rem          default: status
rem
rem The product service (platform\serve.py) starts this instance automatically when
rem 7710 is not reachable; set GRAPH_AUTOSTART=0 in platform\config\equipment.env to
rem manage it by hand instead.
rem
rem Keep this file ASCII-only: cmd.exe decodes .bat with the OEM code page and would
rem garble non-ASCII text.

setlocal
set "BIN=D:\app\Graph\target\release\graphctl.exe"
set "DATA=D:\app\dify\platform\data\graphstore"
set "ADDR=127.0.0.1:7710"
set "CMD=%~1"
if "%CMD%"=="" set "CMD=status"

if /I "%CMD%"=="status" (
  powershell -NoProfile -Command "try { (Invoke-WebRequest -UseBasicParsing http://%ADDR%/api/health -TimeoutSec 3).Content } catch { 'graph db not reachable on %ADDR%' }"
  exit /b 0
)

if /I "%CMD%"=="serve" (
  if not exist "%DATA%" mkdir "%DATA%"
  "%BIN%" serve --addr %ADDR% --bolt off --data-dir "%DATA%"
  exit /b %ERRORLEVEL%
)

if /I "%CMD%"=="stop" (
  powershell -NoProfile -Command "$p = Get-NetTCPConnection -LocalPort 7710 -State Listen -ErrorAction SilentlyContinue; if ($p) { Stop-Process -Id $p.OwningProcess -Force; 'stopped' } else { 'not running' }"
  exit /b 0
)

rem anything else (query / shell / ask) is passed straight to graphctl
"%BIN%" %*
exit /b %ERRORLEVEL%
