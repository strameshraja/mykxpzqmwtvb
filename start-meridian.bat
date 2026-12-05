@echo off
REM STRAMESHRAJA web app - starts python, npm and the Cloudflare tunnel in one click
set "APP_DIR=C:\Users\LENOVO\meridian"
set "WEB_DIR=C:\Users\LENOVO\meridian"
set "TUNNEL_NAME=meridian"

set "PYCMD=python app.py"
set "TUNCMD=& '%APP_DIR%\cloudflared.exe.exe' tunnel --protocol http2 --edge-ip-version 4 --retries 10 run %TUNNEL_NAME%"

where wt >nul 2>nul
if %errorlevel%==0 (
  wt -w new new-tab --title "1 Python app.py" -d "%APP_DIR%" powershell -NoExit -Command "%PYCMD%" ; new-tab --title "2 npm run dev" -d "%WEB_DIR%" powershell -NoExit -Command "npm run dev" ; new-tab --title "3 Cloudflare tunnel" -d "%APP_DIR%" powershell -NoExit -Command "%TUNCMD%"
) else (
  start "1 Python app.py" /D "%APP_DIR%" powershell -NoExit -Command "%PYCMD%"
  timeout /t 3 /nobreak >nul
  start "2 npm run dev" /D "%WEB_DIR%" powershell -NoExit -Command "npm run dev"
  start "3 Cloudflare tunnel" /D "%APP_DIR%" powershell -NoExit -Command "%TUNCMD%"
)
