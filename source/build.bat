@echo off
rem Builds "Media Converter.exe" (single file, no console window)
rem into the folder above this one, so users only see the .exe.
cd /d "%~dp0"
.venv\Scripts\python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "Media Converter" ^
  --icon "static\icons\icon.ico" ^
  --splash "static\icons\splash.png" ^
  --distpath .. ^
  --workpath build ^
  --specpath . ^
  --add-data "templates;templates" ^
  --add-data "static;static" ^
  --hidden-import segno ^
  --collect-all imageio_ffmpeg ^
  --collect-submodules yt_dlp ^
  --collect-all webview ^
  desktop.py
