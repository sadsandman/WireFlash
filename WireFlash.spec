# -*- mode: python ; coding: utf-8 -*-
"""Spec de PyInstaller para WireFlash (Windows y Linux).

Windows -> dist\\WireFlash.exe        un solo ejecutable autocontenido
Linux   -> dist/WireFlash/WireFlash   carpeta (la empaqueta build-appimage.sh)

En Linux se arma como carpeta porque la AppImage ya va comprimida: un
ejecutable de un solo archivo se descomprimiría entero en /tmp en cada
arranque (varios segundos).

Solo entran los módulos de Qt que el programa importa (Core, Gui, Widgets,
PrintSupport, Svg y SvgWidgets): los hooks de PyInstaller siguen esas
importaciones. Los módulos grandes que no se usan se excluyen explícitamente
por si alguna dependencia los arrastrara.

Uso:
    pyinstaller --noconfirm WireFlash.spec
"""

import sys

block_cipher = None
ONEDIR = sys.platform.startswith('linux')

# módulos de Qt que WireFlash no usa (WebEngine solo pesa más de 100 MB)
QT_UNUSED = [
    'PySide6.' + m for m in (
        'Qt3DAnimation', 'Qt3DCore', 'Qt3DExtras', 'Qt3DInput', 'Qt3DLogic',
        'Qt3DRender', 'QtBluetooth', 'QtCharts', 'QtConcurrent',
        'QtDataVisualization', 'QtDesigner', 'QtGraphs', 'QtGraphsWidgets',
        'QtHelp', 'QtHttpServer', 'QtLocation', 'QtMultimedia',
        'QtMultimediaWidgets', 'QtNetworkAuth', 'QtNfc', 'QtOpenGL',
        'QtOpenGLWidgets', 'QtPdf', 'QtPdfWidgets', 'QtPositioning',
        'QtQml', 'QtQuick', 'QtQuick3D', 'QtQuickControls2',
        'QtQuickTest', 'QtQuickWidgets', 'QtRemoteObjects', 'QtScxml',
        'QtSensors', 'QtSerialBus', 'QtSerialPort', 'QtSpatialAudio',
        'QtSql', 'QtStateMachine', 'QtTest', 'QtTextToSpeech', 'QtUiTools',
        'QtWebChannel', 'QtWebEngineCore', 'QtWebEngineQuick',
        'QtWebEngineWidgets', 'QtWebSockets', 'QtWebView', 'QtXml',
        'QtAxContainer', 'QtCanvasPainter',
    )
]

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('wireflash/data', 'wireflash/data')],
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=['tkinter', 'PySide6.scripts'] + QT_UNUSED,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

if ONEDIR:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name='WireFlash',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        name='WireFlash',
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.zipfiles,
        a.datas,
        [],
        name='WireFlash',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        icon='appicon.ico',
    )
