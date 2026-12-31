# PyInstaller: pyinstaller packaging/facturacao.spec   (correr a partir da pasta do projecto)
# Tem de ser executado em cada sistema onde o programa vai correr: o PyInstaller não compila entre sistemas.
import os, sys
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas, binaries, hidden = [(os.path.join(ROOT, "facturacao", "static"), "facturacao/static"), (os.path.join(ROOT, "facturacao", "schemas"), "facturacao/schemas")], [], []
for pkg in ("reportlab", "openpyxl", "qrcode", "PIL", "uvicorn", "multipart", "tzdata", "webview", "lxml", "pythonnet", "clr_loader"):
    try:
        d, b, h = collect_all(pkg)
    except Exception:                       # webview é opcional: sem ele o programa abre no browser
        continue
    datas += d; binaries += b; hidden += h
hidden += collect_submodules("facturacao") + collect_submodules("sqlalchemy.dialects.sqlite") + ["psycopg2"]

a = Analysis([os.path.join(SPECPATH, "entrada.py")], pathex=[ROOT], datas=datas, binaries=binaries, hiddenimports=hidden,
             excludes=["tkinter", "pytest", "psycopg2.tests", "PyQt5", "PyQt6", "PySide2", "PySide6", "qtpy", "gi", "hypothesis"])
pyz = PYZ(a.pure)
ICON = os.path.join(SPECPATH, "vgt.icns" if sys.platform == "darwin" else "vgt.ico")
# Modo pasta (dist/VGT/VGT.exe): arranca em 1-2 segundos e assusta menos o antivírus. É o usado no Windows e no Mac (dentro de VGT.app).
# VGT_ONEFILE=1 gera um único ficheiro VGT.exe (mais fácil de copiar, mas descompacta tudo em cada arranque).
if not os.environ.get("VGT_ONEFILE"):
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="VGT", console=False, upx=False, icon=ICON)
    coll = COLLECT(exe, a.binaries, a.datas, name="VGT")
    if sys.platform == "darwin":
        app = BUNDLE(coll, name="VGT.app", icon=os.path.join(SPECPATH, "vgt.icns"), bundle_identifier="ao.vgt.facturacao",
                     info_plist={"CFBundleDisplayName": "VGT", "NSHighResolutionCapable": True})
else:
    # sem janela de consola: é uma aplicação (a janela do programa é aberta pelo launcher)
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="VGT", console=False, upx=False, icon=ICON)
