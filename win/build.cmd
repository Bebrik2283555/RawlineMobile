@echo off
rem Wrapper: bypasses the PowerShell execution policy. Arguments go to build.ps1.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1" %*
