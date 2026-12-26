@echo off
setlocal
REM Replace these example paths with your NX and NX-compatible Python locations.
set "UGII_BASE_DIR=C:\Example\Siemens\NX"
set "NX_PYTHON_DIR=C:\Example\Conda\envs\nxopenkit-env"
set "UGII_PYTHON_DLL=python38.dll"
set "UGII_PYTHON_HOME=%NX_PYTHON_DIR%"
set "UGII_PYTHON_LIBRARY_DIR=%NX_PYTHON_DIR%"
set "UGII_PYTHONPATH=%UGII_BASE_DIR%\NXBIN\python;%NX_PYTHON_DIR%;%NX_PYTHON_DIR%\DLLs;%NX_PYTHON_DIR%\Lib;%NX_PYTHON_DIR%\Lib\site-packages;%NX_PYTHON_DIR%\libs;%UGII_PYTHONPATH%"
set "NXOPENKIT_SITE_PACKAGES=%NX_PYTHON_DIR%\Lib\site-packages"
set "NXOPENKIT_HOST=127.0.0.1"
set "NXOPENKIT_PORT=9002"

if not exist "%UGII_BASE_DIR%\UGII\ugraf.exe" (
  echo NX executable not found. Edit UGII_BASE_DIR in this file.
  exit /b 1
)
if not exist "%NX_PYTHON_DIR%\%UGII_PYTHON_DLL%" (
  echo Python DLL not found. Check NX_PYTHON_DIR and UGII_PYTHON_DLL.
  exit /b 1
)
if not exist "%NXOPENKIT_SITE_PACKAGES%\nxopenkit\__init__.py" (
  echo NXOpenKit not found in the configured Python environment.
  exit /b 1
)
call "%UGII_BASE_DIR%\UGII\ugraf.exe"
endlocal
