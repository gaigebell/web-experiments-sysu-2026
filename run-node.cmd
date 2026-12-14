@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "COMESH_EXIT=1"
set "COMESH_ROOT=%CD%"
set "COMESH_ROLE="
set "COMESH_EPOCHS="
rem Source files live at the repository root after migration from the offline bundle.
if not exist ".venv-training\Scripts\python.exe" goto missing_venv
if not exist "comesh\config\training_profiles.json" goto missing_project
if not exist "main\train.py" goto missing_project

if /i "%~1"=="A" set "COMESH_ROLE=A"
if /i "%~1"=="P" set "COMESH_ROLE=P"
if /i "%~1"=="B" set "COMESH_ROLE=B"
if /i "%~1"=="C" set "COMESH_ROLE=C"
if /i "%~1"=="D" set "COMESH_ROLE=D"
if defined COMESH_ROLE goto chosen_role
if not "%~1"=="" goto usage
choice /C APBCD /M "Which role is this PC"
set "COMESH_KEY=%ERRORLEVEL%"
if "%COMESH_KEY%"=="1" set "COMESH_ROLE=A"
if "%COMESH_KEY%"=="2" set "COMESH_ROLE=P"
if "%COMESH_KEY%"=="3" set "COMESH_ROLE=B"
if "%COMESH_KEY%"=="4" set "COMESH_ROLE=C"
if "%COMESH_KEY%"=="5" set "COMESH_ROLE=D"
if not defined COMESH_ROLE goto usage

:chosen_role
if not "%COMESH_ROLE%"=="A" goto run
if /i "%~2"=="full" goto run
if /i "%~2"=="smoke" goto smoke
if not "%~2"=="" goto usage
choice /C SF /M "Press S for one trial epoch or F for 200 epochs"
if "%ERRORLEVEL%"=="2" goto run
if not "%ERRORLEVEL%"=="1" goto usage

:smoke
set "COMESH_EPOCHS=--epochs 1"

:run
echo Starting role %COMESH_ROLE% with the LAN profile.
"%COMESH_ROOT%\.venv-training\Scripts\python.exe" -B -m main.train --role %COMESH_ROLE% --profile lan --log-file "%COMESH_ROOT%\logs\%COMESH_ROLE%.jsonl" --output-dir "%COMESH_ROOT%\results" %COMESH_EPOCHS%
set "COMESH_EXIT=%ERRORLEVEL%"
goto done

:missing_venv
echo Set up .venv-training first. See README-OFFLINE.md or docs\five_pc_training.md.
goto done

:missing_project
echo Run this launcher from a complete CoMesh repository checkout or ZIP.
goto done

:usage
echo Usage: run-node.cmd A smoke
echo        run-node.cmd A full
echo        run-node.cmd P
echo Roles B, C and D are launched just like P.

:done
popd
if "%~1"=="" if not defined COMESH_NO_PAUSE pause
exit /b %COMESH_EXIT%
