@echo off
setlocal EnableExtensions
chcp 65001 >nul
title Bilibili 本机浏览器助手安装程序
set "INSTALL_LOG=%TEMP%\ticket-bili-helper-install.log"

>"%INSTALL_LOG%" echo [%date% %time%] 启动安装程序
echo ========================================
echo   Bilibili 本机浏览器助手安装程序
echo ========================================
echo.
echo 安装已经启动，请不要关闭此窗口。
echo 完整日志：%INSTALL_LOG%
echo.

if not exist "%~dp0install-windows.ps1" (
  >>"%INSTALL_LOG%" echo 找不到 install-windows.ps1，请先完整解压安装包。
  goto :failed
)

where powershell.exe >nul 2>&1
if errorlevel 1 (
  >>"%INSTALL_LOG%" echo 系统找不到 powershell.exe。
  goto :failed
)

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-windows.ps1" -LogPath "%INSTALL_LOG%"
set "INSTALL_EXIT=%ERRORLEVEL%"
if not "%INSTALL_EXIT%"=="0" goto :failed

echo.
echo 安装完成，可以返回账号管理页面使用浏览器图标。
echo.
echo 按任意键关闭此窗口...
pause >nul
exit /b 0

:failed
echo.
echo 安装失败，错误日志将自动用记事本打开：
echo %INSTALL_LOG%
if exist "%INSTALL_LOG%" start "" notepad.exe "%INSTALL_LOG%"
echo.
echo 按任意键关闭此窗口...
pause >nul
exit /b 1
