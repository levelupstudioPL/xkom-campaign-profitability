# PyInstaller spec — serwer Perfo Daily jako jeden katalog (onedir) bez konsoli.
# Budowanie (z katalogu perfo-daily): pyinstaller installer/perfo-server.spec --noconfirm
import os
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent          # perfo-daily/
BACKEND = ROOT / "backend"
DIST = ROOT / "frontend" / "dist"
ICON = ROOT / "installer" / "branding" / "out" / "icon.ico"
assert DIST.exists(), "Najpierw zbuduj frontend: cd frontend && npm run build"

block_cipher = None

a = Analysis(
    [str(BACKEND / "server.py")],
    pathex=[str(BACKEND)],
    binaries=[],
    datas=[
        (str(DIST), "frontend_dist"),
        (str(BACKEND / "app" / "rules" / "catalog.yaml"), "app/rules"),
        (str(BACKEND / "app" / "rules" / "accounts.yaml"), "app/rules"),
    ],
    hiddenimports=[
        "uvicorn.logging", "uvicorn.loops", "uvicorn.loops.auto", "uvicorn.protocols", "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto", "uvicorn.protocols.websockets", "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan", "uvicorn.lifespan.on", "email_validator", "bcrypt", "multipart", "python_multipart",
        "sqlalchemy.dialects.sqlite", "pandas", "yaml",
        "app.routers.auth", "app.routers.cards", "app.routers.imports", "app.routers.rules", "app.routers.status",
        "app.routers.setup", "app.pipeline.synthetic", "app.pipeline.api_sync", "app.connectors.google_ads", "app.connectors.ga4",
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "IPython", "notebook", "pytest"],
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="PerfoDailyServer",
    debug=False,
    strip=False,
    upx=False,
    console=False,                       # bez okna konsoli; logi w %LOCALAPPDATA%\PerfoDaily\server.log
    icon=str(ICON) if ICON.exists() else None,
)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name="PerfoDailyServer")
