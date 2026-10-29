@echo off
set "TARGET_DIR=%~1"
if "%TARGET_DIR%"=="" set "TARGET_DIR=%~dp0outputs"
echo Dang mo thu muc chua anh: %TARGET_DIR%
explorer.exe "%TARGET_DIR%"
