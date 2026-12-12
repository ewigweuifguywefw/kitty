@echo off
cd /d "%~dp0"
set "URL=http://127.0.0.1:8765"

call :port_up
if not errorlevel 1 goto open_app

where pyw >nul 2>nul
if not errorlevel 1 (
  start "" pyw -3 panel.py
  goto wait_first
)
where pythonw >nul 2>nul
if not errorlevel 1 (
  start "" pythonw panel.py
  goto wait_first
)
goto fallback

:wait_first
timeout /t 6 /nobreak >nul
call :port_up
if not errorlevel 1 goto open_app

:fallback
where py >nul 2>nul
if not errorlevel 1 (
  type nul > startup.log
  start "kitty bot" cmd /c "py -3 panel.py >> startup.log 2>&1"
  goto wait_second
)
where python >nul 2>nul
if not errorlevel 1 (
  type nul > startup.log
  start "kitty bot" cmd /c "python panel.py >> startup.log 2>&1"
  goto wait_second
)
goto open_app

:wait_second
timeout /t 6 /nobreak >nul

:open_app
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
if exist "%EDGE%" (
  start "" "%EDGE%" --app=%URL% --start-fullscreen
  goto :eof
)
set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"
if exist "%CHROME%" (
  start "" "%CHROME%" --app=%URL% --start-fullscreen
  goto :eof
)
start "" %URL%
goto :eof

:port_up
powershell -NoProfile -Command "try { $c = New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1', 8765); $c.Close(); exit 0 } catch { exit 1 }" >nul 2>nul
exit /b %errorlevel%
