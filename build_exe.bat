@echo off
cd /d "%~dp0"
rem Build a multi-file (onedir) portable exe: dist\BD2Guide\BD2Guide.exe
rem Requires: pip install pyinstaller
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] python not found in PATH. Install Python 3.10+ first.
    exit /b 1
)
python -m PyInstaller --noconfirm --clean --onedir --noconsole ^
  --name BD2Guide ^
  --collect-all rapidocr_onnxruntime ^
  --collect-binaries onnxruntime ^
  --hidden-import certifi ^
  --exclude-module PySide6.QtWebEngineCore ^
  --exclude-module PySide6.QtWebEngineWidgets ^
  --exclude-module PySide6.QtWebEngineQuick ^
  --exclude-module PySide6.QtQml ^
  --exclude-module PySide6.QtQuick ^
  --exclude-module PySide6.QtQuickWidgets ^
  --exclude-module PySide6.QtQuickControls2 ^
  --exclude-module PySide6.QtPdf ^
  --exclude-module PySide6.QtPdfWidgets ^
  --exclude-module PySide6.QtSql ^
  --exclude-module PySide6.QtMultimedia ^
  --exclude-module PySide6.QtMultimediaWidgets ^
  --exclude-module PySide6.QtSvg ^
  --exclude-module PySide6.QtSvgWidgets ^
  --exclude-module PySide6.QtTest ^
  --exclude-module PySide6.QtDesigner ^
  --exclude-module PySide6.QtHelp ^
  --exclude-module PySide6.QtBluetooth ^
  --exclude-module PySide6.QtPositioning ^
  --exclude-module PySide6.QtPrintSupport ^
  --exclude-module PySide6.QtDBus ^
  --exclude-module PySide6.QtXml ^
  --exclude-module PySide6.QtConcurrent ^
  --exclude-module PySide6.QtOpenGL ^
  --exclude-module PySide6.QtOpenGLWidgets ^
  --exclude-module PySide6.QtNetwork ^
  --exclude-module PySide6.QtSensors ^
  --exclude-module PySide6.QtSerialPort ^
  --exclude-module PySide6.QtWebSockets ^
  --exclude-module PySide6.QtWebChannel ^
  --exclude-module PySide6.QtSpatialAudio ^
  --exclude-module PySide6.QtTextToSpeech ^
  --exclude-module PySide6.QtCharts ^
  --exclude-module PySide6.QtDataVisualization ^
  --exclude-module PySide6.Qt3DCore ^
  --exclude-module PySide6.Qt3DRender ^
  --exclude-module PySide6.Qt3DInput ^
  --exclude-module PySide6.Qt3DLogic ^
  --exclude-module PySide6.Qt3DExtras ^
  --exclude-module PySide6.Qt3DAnimation ^
  --exclude-module tkinter ^
  --exclude-module matplotlib ^
  --exclude-module scipy ^
  --exclude-module pandas ^
  --exclude-module IPython ^
  run_app.py
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed
    exit /b 1
)
echo.
echo Build OK: dist\BD2Guide\BD2Guide.exe
echo Copy the whole dist\BD2Guide folder anywhere and run BD2Guide.exe.
echo Cache (data) will be created next to the exe on first run.
exit /b 0
