@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "COMESH_PYTEST=import platform,sys; assert sys.version_info[:2] == (3,10) and sys.maxsize.bit_length() == 63 and platform.machine().lower() in ('amd64','x86_64')"
set "COMESH_EXIT=1"
rem Keep the Python 3.10 training environment separate from communication's .venv.
rem Wheels stay outside Git; an existing offline bundle can be passed as argument 2.
set "COMESH_WHEELS=%CD%\wheelhouse"
if not "%~2"=="" set "COMESH_WHEELS=%~f2"
if not exist "requirements-offline.txt" goto missing_files
if not exist "main\train.py" goto missing_files
if not exist "%COMESH_WHEELS%\*.whl" goto missing_wheels
if exist ".venv-training\Scripts\python.exe" goto install
if exist ".venv-training" goto incomplete_venv
if not "%~1"=="" goto explicit_python

py -3.10-64 -I -c "%COMESH_PYTEST%" >nul 2>&1
if errorlevel 1 goto path_python
py -3.10-64 -I -m venv ".venv-training"
if errorlevel 1 goto done
goto install

:path_python
python -I -c "%COMESH_PYTEST%" >nul 2>&1
if errorlevel 1 goto wrong_python
python -I -m venv ".venv-training"
if errorlevel 1 goto done
goto install

:explicit_python
"%~1" -I -c "%COMESH_PYTEST%" >nul 2>&1
if errorlevel 1 goto wrong_python
"%~1" -I -m venv ".venv-training"
if errorlevel 1 goto done
goto install

:install
".venv-training\Scripts\python.exe" -I -c "%COMESH_PYTEST%"
if errorlevel 1 goto wrong_python
".venv-training\Scripts\python.exe" -I -m pip --isolated --disable-pip-version-check install --no-index --find-links "%COMESH_WHEELS%" --require-hashes -r "requirements-offline.txt"
if errorlevel 1 goto done
".venv-training\Scripts\python.exe" -I -m pip --isolated --disable-pip-version-check check
if errorlevel 1 goto done
".venv-training\Scripts\python.exe" -I -c "import numpy,sys,torch; assert torch.version.cuda is None; print('Python',sys.version.split()[0], 'PyTorch',torch.__version__, 'NumPy',numpy.__version__, 'CPU test', torch.tensor([2,3]).sum().item())"
if errorlevel 1 goto check_runtime
echo Offline installation succeeded. Start run-node.cmd.
set "COMESH_EXIT=0"
goto done

:missing_files
echo Run this installer from a complete CoMesh repository checkout or ZIP.
goto done

:missing_wheels
echo Offline wheel files were not found at "%COMESH_WHEELS%".
echo Copy wheelhouse here or pass its path as the second argument. See README-OFFLINE.md.
goto done

:incomplete_venv
echo An incomplete .venv-training exists. Inspect or rename it before retrying.
goto done

:wrong_python
echo A Windows x64 Python 3.10 interpreter is required.
echo Usage: install-offline.cmd "C:\Path\To\python.exe" "D:\Offline\wheelhouse"
echo If the existing .venv-training uses another Python, rename it and retry.
goto done

:check_runtime
echo The environment was installed, but the CPU import check failed.
echo If the error mentions a missing DLL, see README-OFFLINE.md.

:done
popd
if not defined COMESH_NO_PAUSE pause
exit /b %COMESH_EXIT%
