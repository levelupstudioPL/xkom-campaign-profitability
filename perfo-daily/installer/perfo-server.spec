# PyInstaller spec — serwer Perfo Daily jako jeden katalog (onedir) bez konsoli.
# Budowanie (z katalogu perfo-daily): pyinstaller installer/perfo-server.spec --noconfirm
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).resolve().parent          # perfo-daily/
BACKEND = ROOT / "backend"
DIST = ROOT / "frontend" / "dist"
import sys as _sys
ICON = ROOT / "installer" / "branding" / "out" / ("icon.icns" if _sys.platform == "darwin" else "icon.ico")
assert DIST.exists(), "Najpierw zbuduj frontend: cd frontend && npm run build"

block_cipher = None

# Biblioteki Google ładują moduły wersji API dynamicznie — trzeba je zebrać jawnie.
google_hidden = (collect_submodules("google.ads.googleads") + collect_submodules("google.analytics.data_v1beta")
                 + collect_submodules("google.oauth2") + collect_submodules("google_auth_oauthlib")
                 + collect_submodules("google.api_core") + collect_submodules("grpc") + ["google.protobuf", "proto"]
                 + collect_submodules("anthropic") + ["httpx", "jiter", "distro", "sniffio", "anyio"]
                 + collect_submodules("keyring") + collect_submodules("jaraco")
                 + collect_submodules("nacl") + ["_cffi_backend"]
                 + collect_submodules("pg8000") + collect_submodules("scramp") + ["sqlalchemy.dialects.postgresql.pg8000"]
                 + (collect_submodules("win32ctypes") if _sys.platform == "win32" else []))
google_datas = copy_metadata("keyring") + copy_metadata("pg8000") + copy_metadata("scramp") + collect_data_files("google.ads.googleads") + collect_data_files("google.analytics.data_v1beta") + collect_data_files("grpc")

a = Analysis(
    [str(BACKEND / "server.py")],
    pathex=[str(BACKEND)],
    binaries=[],
    datas=[
        (str(DIST), "frontend_dist"),
        (str(BACKEND / "app" / "rules" / "catalog.yaml"), "app/rules"),
        (str(BACKEND / "app" / "rules" / "accounts.yaml"), "app/rules"),
    ] + google_datas,
    hiddenimports=[
        "uvicorn.logging", "uvicorn.loops", "uvicorn.loops.auto", "uvicorn.protocols", "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto", "uvicorn.protocols.websockets", "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan", "uvicorn.lifespan.on", "email_validator", "bcrypt", "multipart", "python_multipart",
        "sqlalchemy.dialects.sqlite", "pandas", "yaml",
        "app.routers.auth", "app.routers.cards", "app.routers.imports", "app.routers.rules", "app.routers.status",
        "app.routers.setup", "app.routers.google", "app.routers.update", "app.pipeline.synthetic", "app.pipeline.api_sync",
        "app.connectors.google_ads", "app.connectors.ga4", "app.connectors.google_auth", "requests", "app.llm",
    ] + google_hidden,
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
if _sys.platform == "darwin":
    app = BUNDLE(coll, name="Perfo Daily Server.app", icon=str(ICON) if ICON.exists() else None,
                 bundle_identifier="pl.levelupstudio.perfodaily.server",
                 info_plist={"LSUIElement": True, "CFBundleDisplayName": "Perfo Daily Server", "NSHighResolutionCapable": True})
