# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置（桌面版 Qt 界面）：pyinstaller --noconfirm --clean desktop.spec
import os

PROJ = os.path.dirname(os.path.abspath(SPEC))
GEN = os.path.join(PROJ, "gen")

a = Analysis(
    ["desktop.py"],
    pathex=[PROJ, GEN],
    binaries=[],
    datas=[(os.path.join(PROJ, "icon256.png"), "."),
           (os.path.join(PROJ, "web"), "web")],
    hiddenimports=[
        "sc.game.telemetry.v1.api_pb2",
        "sc.game.telemetry.v1.api_pb2_grpc",
        "sc.game.telemetry.v1.types_pb2",
        "sc.game.telemetry.v1.types_pb2_grpc",
        "serial",
        "serial.tools",
        "serial.tools.list_ports",
        "studio",
        "bridge",
        "webserve",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "matplotlib", "numpy", "pandas", "PIL", "scipy",
        "PyQt5", "PyQt6", "PySide2", "IPython", "pytest",
        "notebook", "jupyter", "torch", "cv2",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebChannel",
        "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQuickWidgets",
        "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.Qt3DCore",
        "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtBluetooth",
        "PySide6.QtPositioning", "PySide6.QtLocation", "PySide6.QtSerialPort",
        "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtAssistant",
        "PySide6.QtHelp", "PySide6.QtUiTools", "PySide6.QtSensors",
        "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtStateMachine",
        "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="SC遥测上位机",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=os.path.join(PROJ, "app.ico"),
    version=os.path.join(PROJ, "version_info.txt"),
)
