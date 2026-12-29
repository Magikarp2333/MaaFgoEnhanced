@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "GUI=%~dp0console\build\windows\x64\runner\Release\maafgo_enhanced.exe"
rem Keep an independent package runnable while an earlier build is still open.
set "PACK=%~dp0console\build\workshop-release\maafgo_enhanced.exe"
if exist "%PACK%" if exist "%~dp0console\build\workshop-release\data\app.so" (
    if not exist "%GUI%" (
        set "GUI=%PACK%"
    ) else (
        for /f %%V in ('powershell.exe -NoProfile -Command "if ([IO.File]::GetLastWriteTimeUtc([IO.Path]::Combine([IO.Path]::GetDirectoryName($env:PACK),'data','app.so')) -gt [IO.File]::GetLastWriteTimeUtc([IO.Path]::Combine([IO.Path]::GetDirectoryName($env:GUI),'data','app.so'))) { 1 }"') do if "%%V"=="1" set "GUI=%PACK%"
    )
)
if not exist "%GUI%" (
    echo 请先在 console 目录运行 flutter pub get 和 flutter build windows --release。
    pause
    exit /b 1
)
start "" "%GUI%" %*
