# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置：pyinstaller --noconfirm --clean studio.spec
import os

PROJ = os.path.dirname(os.path.abspath(SPEC))
GEN = os.path.join(PROJ, "gen")

a = Analysis(
    ["studio.py"],
    pathex=[PROJ, GEN],
    binaries=[],
    datas=[],
    hiddenimports=[
        "sc.game.telemetry.v1.api_pb2",
        "sc.game.telemetry.v1.api_pb2_grpc",
        "sc.game.telemetry.v1.types_pb2",
        "sc.game.telemetry.v1.types_pb2_grpc",
        "serial",
        "serial.tools",
        "serial.tools.list_ports",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "matplotlib", "numpy", "pandas", "PIL", "scipy",
        "PyQt5", "PyQt6", "PySide2", "PySide6", "IPython", "pytest",
        "notebook", "jupyter", "torch", "cv2",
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
    upx=False,                 # UPX 容易被杀软误报，也不差这点体积
    runtime_tmpdir=None,
    console=False,             # 双击不弹黑框；日志写进 exe 旁边的「上位机日志.txt」
    disable_windowed_traceback=False,
    icon=os.path.join(PROJ, "app.ico"),
    version=os.path.join(PROJ, "version_info.txt"),
)
