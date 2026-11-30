@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
  echo Project environment not found.
  popd
  exit /b 1
)
".venv\Scripts\python.exe" -m dweather.control stop
set "result=%errorlevel%"
popd
exit /b %result%
