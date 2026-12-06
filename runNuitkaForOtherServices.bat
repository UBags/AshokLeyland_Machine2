@echo off
setlocal EnableExtensions
REM ==========================================================================================================
REM  Build OtherServices.exe with Nuitka (CHANGES 401): the web service (endpoints\AshokLeylandWebService.py, port 8000),
REM  the MI dashboard (endpoints\AshokLeyland_MI_Light.py, port 8050) and the show-screen stream (endpoints\ShowScreen.py,
REM  ports 8100 / 8099), each in its own process, started by OtherServices.py.
REM
REM    runNuitkaForOtherServices.bat siemens        Machine 2: ApplicationConfiguration.Machine2.properties
REM    runNuitkaForOtherServices.bat allenbradley   Machine 1: ApplicationConfiguration.Machine1.properties
REM    runNuitkaForOtherServices.bat siemens copyonly   no build: copies the properties file into OtherServices.dist
REM                                                     and checks it (also: allenbradley copyonly)
REM
REM  Run from the project root with the project's .venv activated. Output: OtherServices.dist\OtherServices.exe.
REM  On the plant PC copy the whole folder to D:\AshokLeyland\OtherServices.dist - the logon launcher
REM  ("Start-Hub-And-Disc-application - Production.vbs") starts OtherServices.exe from there when it exists and is not
REM  already running. The exe reads ApplicationConfiguration.properties (ports, tuning keys) from its own folder.
REM  No torch / YOLO / Qt in this exe: the services only read PostgreSQL and grab the screen.
REM ==========================================================================================================

set "VENDOR=%~1"
set "MODE=%~2"
if /I "%VENDOR%"=="allenbradley" (
    set "VENDOR=allenbradley"
    set "MACHINE=1"
    set "PROPS=ApplicationConfiguration.Machine1.properties"
) else if /I "%VENDOR%"=="siemens" (
    set "VENDOR=siemens"
    set "MACHINE=2"
    set "PROPS=ApplicationConfiguration.Machine2.properties"
) else (
    goto :usage
)
if /I "%MODE%"=="copyonly" goto :copyfiles
if not "%MODE%"=="" goto :usage

echo ============================================
echo Compiling OtherServices.py with Nuitka for Machine %MACHINE% (%VENDOR%)
echo ============================================
echo Started: %date% %time%

if not exist "%PROPS%" (
    echo ERROR: %PROPS% not found in the current folder
    goto :end
)
for %%F in (OtherServices.py endpoints\static\app.js endpoints\assets\bootstrap.min.css) do (
    if not exist "%%F" (
        echo ERROR: %%F not found - run from the project root
        goto :end
    )
)
python -c "import flask, flask_cors, plotly, pandas, aiohttp, websockets, PIL, psycopg2; print('service packages present')"
if errorlevel 1 (
    echo ERROR: a package of the services is missing in this Python ^(pip install -r requirements.txt^)
    goto :end
)

if exist OtherServices.dist rmdir /s /q OtherServices.dist
if exist OtherServices.build rmdir /s /q OtherServices.build

REM Data folders: Flask serves endpoints\static\app.js and the MI dashboard endpoints\assets\ (bootstrap) from the
REM folder of their module, so both go next to the compiled endpoints package. plotly.js comes from the plotly
REM package's data (get_plotlyjs). websockets loads its submodules lazily: included as a package.
REM torch / ultralytics / PySide6 are not imported by the services; excluded so that no optional import pulls them in.
REM "python -m nuitka", not "nuitka" (nuitka.cmd from a batch file without CALL never returns, CHANGES 113).
python -m nuitka --version
python -m nuitka --standalone ^
    --jobs=4 ^
    --report=compilation-report-otherservices.xml ^
    --assume-yes-for-downloads ^
    --remove-output ^
    --include-module=psycopg2._psycopg ^
    --include-package=psycopg2 ^
    --include-package=endpoints ^
    --include-data-dir=endpoints/static=endpoints/static ^
    --include-data-dir=endpoints/assets=endpoints/assets ^
    --include-package=flask ^
    --include-package=flask_cors ^
    --include-package=plotly ^
    --include-package-data=plotly ^
    --include-package=websockets ^
    --include-package=aiohttp ^
    --windows-console-mode=attach ^
    --python-flag=unbuffered ^
    --nofollow-import-to=torch ^
    --nofollow-import-to=torchvision ^
    --nofollow-import-to=ultralytics ^
    --nofollow-import-to=mobile_sam ^
    --nofollow-import-to=PySide6 ^
    --nofollow-import-to=seaborn ^
    --nofollow-import-to=boto3 ^
    --nofollow-import-to=botocore ^
    --output-filename=OtherServices.exe ^
    OtherServices.py

if errorlevel 1 (
    echo.
    echo ============================================
    echo ERROR! Compilation failed.
    echo ============================================
    goto :end
)

:copyfiles
echo.
echo ============================================
echo Copying run-time files into OtherServices.dist
echo ============================================
set "PROBLEMS=0"
if not exist "OtherServices.dist\" (
    echo   ERROR: OtherServices.dist not found - build first: runNuitkaForOtherServices.bat %VENDOR%
    set "PROBLEMS=1"
    goto :summary
)
copy /Y "%PROPS%" "OtherServices.dist\ApplicationConfiguration.properties" >nul 2>&1
if errorlevel 1 (
    echo   ERROR: could not copy %PROPS% - is OtherServices.exe running?
    set "PROBLEMS=1"
) else (
    echo   ApplicationConfiguration.properties  ^<-  %PROPS%
)

echo.
echo ============================================
echo Checking OtherServices.dist
echo ============================================
for %%F in (OtherServices.exe ApplicationConfiguration.properties endpoints\static\app.js endpoints\assets\bootstrap.min.css endpoints\assets\bootstrap.bundle.min.js) do (
    if exist "OtherServices.dist\%%F" (echo   OK: %%F) else (echo   MISSING: %%F& set "PROBLEMS=1")
)
findstr /B /C:"plc.vendor=%VENDOR%" "OtherServices.dist\ApplicationConfiguration.properties" >nul 2>&1
if errorlevel 1 (echo   MISSING in ApplicationConfiguration.properties: plc.vendor=%VENDOR%& set "PROBLEMS=1") else (echo   OK: plc.vendor=%VENDOR%)

:summary
echo.
echo ============================================
if "%PROBLEMS%"=="0" (
    echo SUCCESS! Machine %MACHINE% ^(%VENDOR%^) services executable:
) else (
    echo SOMETHING ABOVE FAILED OR IS MISSING - fix it before copying to the plant PC. Executable:
)
echo OtherServices.dist\OtherServices.exe
echo Plant PC: copy the folder to D:\AshokLeyland\OtherServices.dist
echo Web service http://^<PC^>:8000/   MI dashboard http://^<PC^>:8050/   show screen http://127.0.0.1:8100/ ^(this PC only^)
echo ============================================

:end
echo Ended: %date% %time%
endlocal
pause
exit /b

:usage
echo.
echo runNuitkaForOtherServices.bat - builds OtherServices.exe (web service, MI dashboard, show screen) with Nuitka:
echo.
echo     runNuitkaForOtherServices.bat siemens        Machine 2 ^(ApplicationConfiguration.Machine2.properties^)
echo     runNuitkaForOtherServices.bat allenbradley   Machine 1 ^(ApplicationConfiguration.Machine1.properties^)
echo     runNuitkaForOtherServices.bat siemens copyonly   no build: copies the properties file and checks the folder
echo.
if not "%~1"=="" echo Not a valid option: "%~1 %~2"
endlocal
exit /b 1
