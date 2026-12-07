@echo off
setlocal
title IClippEr
cd /d "%~dp0"

rem IClippEr one-click start for Windows.
rem   start.bat         install anything missing, then launch IClippEr
rem   start.bat setup   install only, don't launch
rem The first run takes a while (about 2 GB of downloads). Later runs start in seconds
rem and only reinstall when requirements.txt or package-lock.json change (e.g. after git pull).

echo.
echo  ===  IClippEr  ===
echo.

rem ---------- Python 3.12 ----------
set "PY="
py -3.12 -c "" >nul 2>&1 && set "PY=py -3.12"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)" >nul 2>&1 && set "PY=python"
if not defined PY (
    echo  [!] Python 3.12 was not found.
    echo      Install it from https://www.python.org/downloads/release/python-3120/
    echo      and tick "Add python.exe to PATH" in the installer. Then run start.bat again.
    goto :fail
)

rem ---------- Node 20+ ----------
node -e "process.exit(+process.versions.node.split('.')[0] >= 20 ? 0 : 1)" >nul 2>&1
if errorlevel 1 (
    echo  [!] Node.js 20 or newer was not found.
    echo      Install the LTS version from https://nodejs.org and run start.bat again.
    goto :fail
)

rem ---------- API: Python packages ----------
if not exist "apps\api\.venv\Scripts\python.exe" (
    echo  Creating the Python environment...
    %PY% -m venv "apps\api\.venv"
    if errorlevel 1 goto :fail
)
fc /b "apps\api\requirements.txt" "apps\api\.venv\.installed-requirements.txt" >nul 2>&1
if errorlevel 1 (
    echo  Installing Python packages. The first time this downloads about 1.5 GB...
    "apps\api\.venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
    "apps\api\.venv\Scripts\python.exe" -m pip install -r "apps\api\requirements.txt"
    if errorlevel 1 (
        echo  [!] Installing the Python packages failed. See the error above.
        goto :fail
    )
    copy /y "apps\api\requirements.txt" "apps\api\.venv\.installed-requirements.txt" >nul
)

rem ---------- Web: Node packages ----------
fc /b "apps\web\package-lock.json" "apps\web\node_modules\.installed-lock.json" >nul 2>&1
if errorlevel 1 (
    echo  Installing web app packages...
    pushd "apps\web"
    call npm install
    if errorlevel 1 (
        popd
        echo  [!] npm install failed. See the error above.
        goto :fail
    )
    popd
    copy /y "apps\web\package-lock.json" "apps\web\node_modules\.installed-lock.json" >nul
)

rem ---------- Settings ----------
if not exist "apps\api\.env" copy "apps\api\.env.example" "apps\api\.env" >nul
if not exist "apps\web\.env.local" (
    copy "apps\web\.env.example" "apps\web\.env.local" >nul
    powershell -NoProfile -Command "$f='apps\web\.env.local'; (Get-Content $f) -replace '^NEXT_PUBLIC_API_MODE=.*$','NEXT_PUBLIC_API_MODE=live' | Set-Content $f"
)

findstr /r /c:"^GEMINI_API_KEY=..*" "apps\api\.env" >nul 2>&1
if errorlevel 1 (
    echo.
    echo  IClippEr needs a free Gemini API key to pick the best moments.
    echo  Get one at https://aistudio.google.com  ^(sign in, then "Get API key"^).
    echo.
    set "IC_KEY="
    set /p "IC_KEY=  Paste your key here and press Enter (or just Enter to skip): "
    call :savekey
)

if /i "%~1"=="setup" (
    echo.
    echo  Setup finished. Run start.bat to launch IClippEr.
    goto :done
)

rem ---------- Launch ----------
echo.
echo  Starting IClippEr. Two windows will open: keep them open while you use it,
echo  and close them when you're done.
start "IClippEr API (keep open)" /D "%~dp0apps\api" cmd /k ".venv\Scripts\python.exe -m uvicorn app.main:app --port 8000"
start "IClippEr Web (keep open)" /D "%~dp0apps\web" cmd /k "npm run dev"

echo  Waiting for the app to be ready...
set /a tries=0
:wait
set /a tries+=1
curl.exe -s -o nul http://localhost:3000 >nul 2>&1 && goto :open
if %tries% geq 90 goto :open
timeout /t 2 /nobreak >nul
goto :wait

:open
start "" http://localhost:3000
echo.
echo  IClippEr is open at http://localhost:3000
goto :done

:savekey
if not defined IC_KEY (
    echo  Skipped. Add it later as GEMINI_API_KEY= in apps\api\.env
    goto :eof
)
powershell -NoProfile -Command "$f='apps\api\.env'; (Get-Content $f) -replace '^GEMINI_API_KEY=.*$', ('GEMINI_API_KEY=' + $env:IC_KEY.Trim()) | Set-Content $f"
echo  Key saved.
goto :eof

:fail
echo.
pause
exit /b 1

:done
echo.
timeout /t 8 >nul
exit /b 0
