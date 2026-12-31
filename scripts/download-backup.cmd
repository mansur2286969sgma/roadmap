@echo off
rem Copies the newest backup from the server to this computer. Just double-click it.
rem The SSH key is looked for next to the project folder; both values can be set by hand.
setlocal
if "%ROAD_SERVER%"=="" set "ROAD_SERVER=ubuntu@129.151.197.233"
set "ROOT=%~dp0..\.."
if "%ROAD_KEY%"=="" for %%k in ("%ROOT%\roadmap-ssh-key*.key") do set "ROAD_KEY=%%~fk"
set "DEST=%ROOT%\roadmap-backups"
if "%ROAD_KEY%"=="" echo No roadmap-ssh-key*.key next to the project folder.& goto failed

set "NAME="
for /f "usebackq delims=" %%n in (`ssh -i "%ROAD_KEY%" %ROAD_SERVER% "cat roadmap/backups/latest.txt"`) do set "NAME=%%n"
if "%NAME%"=="" echo No connection, or there is no backup on the server yet.& goto failed

if not exist "%DEST%" mkdir "%DEST%"
scp -i "%ROAD_KEY%" "%ROAD_SERVER%:roadmap/backups/%NAME%" "%DEST%\"
if errorlevel 1 goto failed
echo.
echo Done: %NAME%
for %%d in ("%DEST%") do echo Folder: %%~fd
if not "%1"=="auto" pause
exit /b 0

:failed
echo The backup was not downloaded.
if not "%1"=="auto" pause
exit /b 1
