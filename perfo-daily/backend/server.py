"""Punkt wejścia serwera w wersji zainstalowanej (PyInstaller): python server.py [--port 8000] [--no-browser]

Uruchamia API + interfejs, otwiera przeglądarkę. Logi w katalogu danych (%LOCALAPPDATA%\\PerfoDaily\\server.log).
"""
from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
import threading
import webbrowser
from logging.handlers import RotatingFileHandler


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=int(os.environ.get("PERFO_PORT", "8000")))
    p.add_argument("--host", default=os.environ.get("PERFO_HOST", "127.0.0.1"))
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--run-daily", action="store_true", help="synchronizacja API + przeliczenie + weryfikacja i wyjście (Harmonogram zadań)")
    p.add_argument("--reset-admin", action="store_true", help="otwiera w przeglądarce stronę ustawienia nowego hasła administratora")
    p.add_argument("--self-update", action="store_true", help="sprawdza nowe wydanie i (Windows) instaluje je cicho, potem wychodzi")
    p.add_argument("--uninstall-launchagents", action="store_true", help="macOS: usuwa autostart i codzienne zadanie")
    args = p.parse_args()
    os.environ.setdefault("PORT", str(args.port))

    from app.config import settings  # noqa: E402  (po ustawieniu PORT)
    log_file = settings.data_dir / "server.log"
    handler = RotatingFileHandler(log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)

    # sieci firmowe z inspekcją SSL (np. Fortinet): ufaj też certyfikatom z systemu — przed pierwszym połączeniem
    from app.certs import install_bundle
    install_bundle(settings.data_dir)

    if args.self_update:
        from app.routers.update import self_update
        log = logging.getLogger("perfo.update")
        try:
            log.info("nocna aktualizacja: %s", self_update())
        except Exception:
            log.exception("nocna aktualizacja nieudana")
        return
    if args.run_daily:
        _run_daily()
        return
    if args.uninstall_launchagents:
        _launchagents(install=False, port=args.port)
        return
    if sys.platform == "darwin" and getattr(sys, "frozen", False) and not args.no_browser:
        _launchagents(install=True, port=args.port)

    url = f"http://{args.host}:{args.port}/"
    if args.reset_admin:
        from app.routers.setup import create_reset_token
        url = url + "?reset=" + create_reset_token()
        if _port_in_use(args.host, args.port):
            webbrowser.open(url)
            return
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
        import uvicorn

        from app.main import app
        uvicorn.run(app, host=args.host, port=args.port, log_config=None, access_log=False)
        return
    if _port_in_use(args.host, args.port):
        # serwer już działa (np. drugi klik w skrót) — tylko otwórz przeglądarkę
        if not args.no_browser:
            webbrowser.open(url)
        logging.getLogger("perfo").info("Serwer już działa na %s — otwieram przeglądarkę", url)
        return

    if not args.no_browser and settings.open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()

    import uvicorn

    from app.main import app
    uvicorn.run(app, host=args.host, port=args.port, log_config=None, access_log=False)


def _run_daily() -> None:
    """Codzienne zadanie: sync z API (jeśli skonfigurowany) → przeliczenie list → weryfikacja kart."""
    import datetime as dt

    from app.models import Account
    from app.pipeline.accounts import sync_accounts_from_yaml
    from app.pipeline.api_sync import sync_account
    from app.rules.engine import run_account, verify_due
    from sqlalchemy import select

    from app.db import SessionLocal, init_db

    log = logging.getLogger("perfo.daily")
    init_db()
    run_date = dt.date.today() - dt.timedelta(days=1)
    with SessionLocal() as db:
        sync_accounts_from_yaml(db)
        for acc in db.execute(select(Account)).scalars().all():
            try:
                for r in sync_account(db, acc):
                    log.info("[%s] sync %s", acc.key, r)
            except Exception:
                log.exception("[%s] sync nieudany — liczę na danych z bazy", acc.key)
            run = run_account(db, acc, run_date)
            log.info("[%s] run %s: kandydatów %s, kart %s", acc.key, run.status, run.candidates, run.cards_created)
        log.info("zweryfikowano kart: %s", verify_due(db, dt.date.today()))
        from app import web_export
        if web_export.web_configured():
            try:
                res = web_export.publish(db)
                log.info("podgląd web: commit %s", res.get("commit"))
            except Exception:
                log.exception("publikacja podglądu web nieudana")
        from app import predykcja_export
        if predykcja_export.skonfigurowany():
            try:
                res = predykcja_export.publikuj(db)
                log.info("predykcja: ruch.json commit %s (%s linii)", res.get("commit"), res.get("linie"))
            except Exception:
                log.exception("eksport ruchu do predykcji nieudany")


def _launchagents(install: bool, port: int) -> None:
    """macOS: autostart serwera przy logowaniu + codzienne przeliczenie 07:00 (~/Library/LaunchAgents)."""
    import plistlib
    import subprocess
    from pathlib import Path

    log = logging.getLogger("perfo.launchd")
    exe = sys.executable
    agents = Path.home() / "Library" / "LaunchAgents"
    agents.mkdir(parents=True, exist_ok=True)
    items = {
        "pl.levelupstudio.perfodaily.server": {"ProgramArguments": [exe, "--no-browser", "--port", str(port)], "RunAtLoad": True, "KeepAlive": False},
        "pl.levelupstudio.perfodaily.daily": {"ProgramArguments": [exe, "--run-daily"], "StartCalendarInterval": {"Hour": 7, "Minute": 0}},
    }
    for label, body in items.items():
        plist = agents / f"{label}.plist"
        if install:
            if plist.exists():
                continue
            plist.write_bytes(plistlib.dumps({"Label": label, **body, "StandardOutPath": "/tmp/perfodaily.log", "StandardErrorPath": "/tmp/perfodaily.log"}))
            subprocess.run(["launchctl", "load", str(plist)], check=False)
            log.info("zarejestrowano %s", label)
        elif plist.exists():
            subprocess.run(["launchctl", "unload", str(plist)], check=False)
            plist.unlink()
            log.info("usunięto %s", label)


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        os.chdir(os.path.dirname(sys.executable))
    main()
