@echo off
setlocal
pushd "%~dp0" || exit /b 1
where python.exe >nul 2>nul
if errorlevel 1 (
  echo Can Python 3 de chay may chu video.
  pause
  exit /b 1
)
python -u -c "from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler; import webbrowser; server=ThreadingHTTPServer(('127.0.0.1',0), SimpleHTTPRequestHandler); url='http://127.0.0.1:'+str(server.server_port)+'/src/player/'; print('Trang phat:',url,flush=True); print('Giu cua so nay mo khi xem video. Nhan Ctrl+C de dung.',flush=True); webbrowser.open_new_tab(url); server.serve_forever()"
if errorlevel 1 pause
popd
