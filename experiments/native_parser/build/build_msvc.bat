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

call "C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\VC\Auxiliary\Build\vcvars64.bat" >nul 2>&1
if errorlevel 1 (
  echo ERROR: vcvars64.bat not found. Install MSVC Build Tools.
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
