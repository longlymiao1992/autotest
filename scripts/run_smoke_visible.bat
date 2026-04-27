@echo off
REM 冒烟测试：在独立窗口中由 daily_smoke_watch 调用。
REM 参数1：python.exe 的完整路径（含引号由调用方处理）
setlocal
cd /d "%~dp0.."
if "%~1"=="" (
  echo [run_smoke_visible] 错误：未传入 Python 路径
  exit /b 2
)
"%~1" -m pytest -m smoke -v -s --tb=short
exit /b %ERRORLEVEL%
