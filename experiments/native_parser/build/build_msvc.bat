@echo off
REM Build libpg_query 17-6.2.5 as a Windows DLL using MSVC (native cl.exe).
REM Usage: build_msvc.bat [--debug-posix]
REM
REM This is the ONLY supported Windows build in the PoC. It compiles with
REM -DDEBUG so that libpg_query's POSIX stderr-capture code (pipe/dup2/fcntl)
REM is excluded; the shims under build\shim supply the missing header names.
setlocal enabledelayedexpansion
set ROOT=%~dp0..
set LPG=%ROOT%\native\libpg_query
set SHIM=%ROOT%\build\shim
set OUT=%ROOT%\build\out
set LOG=%ROOT%\build\build.log

REM NP-02: discover the MSVC x64 toolchain instead of assuming a fixed VS
REM version/path. vswhere.exe ships with the VS Installer at the standard
REM location; we ask it for an installation that has the C++ x64 tools, then
REM call that installation's vcvars64.bat. Any failure aborts the build.
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" (
  echo ERROR: vswhere.exe not found at "%VSWHERE%". Install Visual Studio Build Tools.
  exit /b 1
)

set "VSINSTALL="
for /f "usebackq tokens=*" %%i in (`"%VSWHERE%" -latest -products * ^
  -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 ^
  -property installationPath`) do set "VSINSTALL=%%i"

if not defined VSINSTALL (
  echo ERROR: no Visual Studio installation with C++ x64 tools found via vswhere.
  exit /b 1
)

set "VCVARS=%VSINSTALL%\VC\Auxiliary\Build\vcvars64.bat"
if not exist "%VCVARS%" (
  echo ERROR: vcvars64.bat not found at "%VCVARS%".
  exit /b 1
)

call "%VCVARS%" >nul 2>&1
if errorlevel 1 (
  echo ERROR: failed to initialize the MSVC environment via "%VCVARS%".
  exit /b 1
)

where cl.exe >nul 2>&1
if errorlevel 1 (
  echo ERROR: cl.exe not available after calling "%VCVARS%".
  exit /b 1
)

if not exist "%OUT%" mkdir "%OUT%"
break > "%LOG%"

set INC=/I"%LPG%" /I"%LPG%\vendor" /I"%LPG%\src\include" /I"%LPG%\src\postgres\include" /I"%LPG%\src\postgres\include\port\win32" /I"%SHIM%"
set FLAGS=/nologo /c /DDEBUG /D_CRT_SECURE_NO_WARNINGS /w

cd /d "%LPG%"
for %%f in (src\*.c src\postgres\*.c vendor\protobuf-c\*.c vendor\xxhash\*.c protobuf\*.c) do (
  cl %FLAGS% %INC% "%%f" /Fo:"%OUT%\\" >>"%LOG%" 2>&1
  if errorlevel 1 (
    echo COMPILE FAILED: %%f
    type "%LOG%"
    exit /b 1
  )
)

cl /nologo /LD /DDEBUG /D_CRT_SECURE_NO_WARNINGS /Fe:"%OUT%\pg_query.dll" "%OUT%\*.obj" /link /DEF:"%ROOT%\build\pg_query.def" >>"%LOG%" 2>&1
if errorlevel 1 (
  echo LINK FAILED
  type "%LOG%"
  exit /b 1
)

echo BUILD OK: %OUT%\pg_query.dll
exit /b 0
