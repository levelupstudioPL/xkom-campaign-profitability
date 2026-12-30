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
    p.add_argument("--check-secrets", action="store_true", help="test magazynu sekretów: zapis/odczyt/usunięcie (CI)")
    p.add_argument("--state-db-off", action="store_true", help="odłącz wspólną bazę (Neon) i wróć do bazy na tym komputerze")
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

    if args.state_db_off:
        from app import state_db
        state_db.remember("")
        print("Odłączono wspólną bazę. Uruchom ponownie serwer Perfo Daily.")
        return
    if args.check_secrets:
        from app import secret_store, state_db
        state_db.make_engine("postgresql://u:p@localhost/x").dispose()   # sterownik Postgresa jest w paczce (błąd = wyjątek)
        ok = secret_store.enabled()
        rt = ok and secret_store.put("PERFO_SELFTEST", "ok-123") and secret_store.get("PERFO_SELFTEST") == "ok-123"
        if ok:
            secret_store.put("PERFO_SELFTEST", None)
        print(f"magazyn: {secret_store.storage_name()} | aktywny={ok} | zapis/odczyt={bool(rt)}")
        sys.exit(0 if (rt or sys.platform != "win32") else 3)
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
        threading.Thread(target=_watch_cloud, daemon=True, name="chmura").start()
        import uvicorn

        from app.main import app
        uvicorn.run(app, host=args.host, port=args.port, log_config=None, access_log=False)
        return
    if _port_in_use(args.host, args.port) and sys.platform == "darwin" and getattr(sys, "frozen", False):
        _replace_older_server(args.host, args.port)
    if _port_in_use(args.host, args.port):
        # serwer już działa (np. drugi klik w skrót) — tylko otwórz przeglądarkę
        if not args.no_browser:
            webbrowser.open(url)
        logging.getLogger("perfo").info("Serwer już działa na %s — otwieram przeglądarkę", url)
        return

    if not args.no_browser and settings.open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()

    threading.Thread(target=_watch_cloud, daemon=True, name="chmura").start()
    import uvicorn

    from app.main import app
    uvicorn.run(app, host=args.host, port=args.port, log_config=None, access_log=False)


def _run_daily() -> None:
    """Poranny cykl pod wspólną blokadą — czeka, aż skończy się ręczne pobieranie/przeliczanie."""
    from app.heavy_lock import heavy_lock
    with heavy_lock:
        _run_daily_cycle()


def _call_cloud(db, log) -> None:
    from app import cloud
    try:
        log.info("cykl w chmurze: %s", cloud.ensure_today(db))
    except Exception as e:  # noqa: BLE001 — brak internetu/GitHuba nie może zatrzymać lokalnego pobierania
        log.warning("nie udało się sprawdzić cyklu w chmurze: %s", e)


def _watch_cloud() -> None:
    """Co 30 min po 7:15: jeśli dzisiejszego cyklu w chmurze nie było, uruchom go."""
    import datetime as dt
    import time

    from app.config import settings
    from app.db import SessionLocal
    log = logging.getLogger("perfo.daily")
    time.sleep(60)
    while True:
        now = dt.datetime.now()
        if (now.hour, now.minute) >= (7, 15) and settings.cloud_repo and settings.state_database_url:
            try:
                with SessionLocal() as db:
                    _call_cloud(db, log)
            except Exception as e:  # noqa: BLE001
                log.warning("sprawdzanie chmury: %s", e)
        time.sleep(1800)


def _cloud_makes_lists(session_factory) -> bool:
    """Przy wspólnej bazie listy liczy chmura. Dotyczy też komputerów bez ustawień chmury (np. drugi Mac):
    poznajemy to po cyklach z chmury w ostatnich 3 dniach. Gdy chmura stanie, komputer liczy listy sam."""
    import datetime as dt

    from app.models import DailyCycle
    from sqlalchemy import select

    from app.config import settings
    if settings.cloud or not settings.state_database_url:
        return False
    with session_factory() as db:
        since = dt.datetime.now(dt.UTC) - dt.timedelta(days=3)
        cycles = db.scalars(select(DailyCycle).where(DailyCycle.started_at >= since)).all()
        return any((c.details or {}).get("cloud") and c.status in ("ok", "partial") for c in cycles)


def _run_daily_cycle() -> None:
    """Codzienne zadanie: kopia bazy → sync z API → przeliczenie list → weryfikacja → podgląd web.

    Wynik (w tym błędy poszczególnych źródeł) trafia do tabeli daily_cycles — aplikacja pokazuje alert,
    gdy cykl się nie udał albo dawno go nie było.
    """
    import datetime as dt

    from app.models import Account, DailyCycle, ImportBatch
    from app.pipeline.accounts import sync_accounts_from_yaml
    from app.pipeline.api_sync import sync_account
    from app.rules.engine import run_account, verify_due
    from sqlalchemy import func, select

    from app.db import SessionLocal, init_db

    log = logging.getLogger("perfo.daily")
    init_db()
    run_date = dt.date.today() - dt.timedelta(days=1)
    from app.config import settings
    if _cloud_makes_lists(SessionLocal):
        # listy liczy chmura i zapisuje do wspólnej bazy; tu tylko odświeżamy surowe dane (kalibracja, podgląd)
        with SessionLocal() as db:
            _call_cloud(db, log)
            for acc in db.execute(select(Account)).scalars().all():
                try:
                    for r in sync_account(db, acc):
                        log.info("[%s] sync %s", acc.key, r)
                except Exception:  # noqa: BLE001
                    db.rollback()
                    log.exception("[%s] sync nieudany", acc.key)
        return
    with SessionLocal() as db:
        cycle = DailyCycle(problems=[], details={})
        db.add(cycle)
        db.commit()
        problems: list[str] = []
        details: dict = {"accounts": {}, "cloud": settings.cloud}
        try:
            from app.backup import backup_now
            details["backup"] = backup_now()["name"]
        except Exception as e:  # noqa: BLE001
            log.exception("kopia bazy")
            problems.append(f"kopia bazy: {e}")
        try:
            sync_accounts_from_yaml(db)
            for acc in db.execute(select(Account)).scalars().all():
                info: dict = {}
                try:
                    res = sync_account(db, acc)
                    for r in res:
                        log.info("[%s] sync %s", acc.key, r)
                        if r.get("error") and "nieskonfigurowany" not in r["error"]:
                            problems.append(f"[{acc.key}] {r['source']}: {r['error'][:200]}")
                    info["sync"] = {r["source"]: (r.get("rows") if not r.get("error") else "błąd") for r in res}
                except Exception as e:  # noqa: BLE001
                    db.rollback()
                    log.exception("[%s] sync nieudany — liczę na danych z bazy", acc.key)
                    problems.append(f"[{acc.key}] pobieranie: {e}")
                try:
                    run = run_account(db, acc, run_date)
                    info["run"] = {"status": run.status, "cards": run.cards_created}
                    log.info("[%s] run %s: kandydatów %s, kart %s", acc.key, run.status, run.candidates, run.cards_created)
                    has_data = db.scalar(select(func.count()).select_from(ImportBatch).where(ImportBatch.account == acc.key))
                    if run.status != "ok" and has_data:   # konto jeszcze bez danych to nie awaria
                        why = "; ".join(str(x) for x in (run.log or [])[-2:])
                        problems.append(f"[{acc.key}] przeliczenie {run.status}" + (f": {why}" if why else ""))
                except Exception as e:  # noqa: BLE001
                    db.rollback()
                    log.exception("[%s] przeliczenie", acc.key)
                    problems.append(f"[{acc.key}] przeliczenie: {e}")
                details["accounts"][acc.key] = info
            details["verified"] = verify_due(db, dt.date.today())
            log.info("zweryfikowano kart: %s", details["verified"])
            from app import web_export
            if web_export.web_configured():
                try:
                    res = web_export.publish(db)
                    log.info("podgląd web: commit %s", res.get("commit"))
                except Exception as e:  # noqa: BLE001
                    log.exception("publikacja podglądu web nieudana")
                    problems.append(f"podgląd web: {e}")
            from app import predykcja_export
            if predykcja_export.skonfigurowany():
                try:
                    res = predykcja_export.publikuj(db)
                    details["predykcja_ruch"] = {"commit": res.get("commit"), "linie": res.get("linie")}
                    log.info("predykcja: ruch.json commit %s (%s linii)", res.get("commit"), res.get("linie"))
                except Exception as e:  # noqa: BLE001
                    log.exception("eksport ruchu do predykcji nieudany")
                    problems.append(f"eksport ruchu do predykcji: {e}")
            status = "partial" if problems else "ok"
        except Exception as e:  # noqa: BLE001
            db.rollback()
            log.exception("cykl dzienny")
            problems.append(f"cykl przerwany: {e}")
            status = "error"
        cycle = db.get(DailyCycle, cycle.id)
        cycle.status, cycle.problems, cycle.details = status, problems, details
        cycle.finished_at = dt.datetime.now(dt.UTC)
        db.commit()
        _after_cycle(db, cycle, log)


def _after_cycle(db, cycle, log) -> None:
    """Haki po cyklu: P1-6 poranny skrót (Claude/szablon) i wysyłka do listy mailingowej. Błędy tylko w logu."""
    from app import brief
    from app.config import settings
    try:
        b = brief.generate(db)
        log.info("skrót dnia: %s (%s)", b.brief_date, b.source)
    except Exception:
        log.exception("skrót dnia")
        return
    if settings.cloud_repo and not settings.cloud:
        return      # raport wysyła chmura — bez tego odbiorcy dostawaliby go dwa razy
    if settings.brief_auto_send and brief.smtp_configured() and brief.recipients(db):
        try:
            res = brief.send(db, b)
            log.info("raport mailowy: wysłano %s, błędy %s", len(res["sent"]), len(res["errors"]))
            cycle.details = {**(cycle.details or {}), "mail": {"sent": len(res["sent"]), "errors": len(res["errors"])}}
            db.commit()
        except Exception:
            log.exception("raport mailowy")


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
    if install and (exe.startswith("/Volumes/") or "/AppTranslocation/" in exe):
        log.warning("uruchomiono spoza Applications (%s) — autostart pominięty", exe)
        return
    for label, body in items.items():
        plist = agents / f"{label}.plist"
        if install:
            if plist.exists():
                try:
                    if plistlib.loads(plist.read_bytes()).get("ProgramArguments") == body["ProgramArguments"]:
                        continue
                except Exception:  # noqa: BLE001 — uszkodzony wpis zapisujemy od nowa
                    log.warning("nieczytelny %s", plist)
                # wpis wskazuje inną (starą) kopię aplikacji; bez unload, bo zamknęłoby to działający serwer
                subprocess.run(["launchctl", "remove", label], check=False) if label.endswith(".daily") else None
            plist.write_bytes(plistlib.dumps({"Label": label, **body, "StandardOutPath": "/tmp/perfodaily.log", "StandardErrorPath": "/tmp/perfodaily.log"}))
            subprocess.run(["launchctl", "load", str(plist)], check=False)
            log.info("zarejestrowano %s", label)
        elif plist.exists():
            subprocess.run(["launchctl", "unload", str(plist)], check=False)
            plist.unlink()
            log.info("usunięto %s", label)


def _is_older(running: str | None, mine: str) -> bool:
    def t(v: str) -> tuple[int, ...]:
        return tuple(int(x) for x in v.split("."))
    try:
        return bool(running) and t(running) < t(mine)
    except ValueError:
        return False


def _replace_older_server(host: str, port: int) -> bool:
    """macOS: podmiana aplikacji w Applications nie zamyka działającego serwera, więc nowa wersja łączyła się ze starą.
    Jeśli na porcie działa starszy Perfo Daily tego użytkownika — kończy go i zwalnia port."""
    import json
    import signal
    import subprocess
    import time
    import urllib.request

    from app import __version__
    log = logging.getLogger("perfo.update")
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://{host}:{port}/api/setup/status", timeout=5) as r:
            running = json.load(r).get("version")
    except Exception as e:  # noqa: BLE001 — to nie Perfo Daily albo nie odpowiada: nie ruszamy cudzego programu
        log.warning("nie rozpoznaję programu na porcie %s: %s", port, e)
        return False
    if not _is_older(running, __version__):
        return False
    try:
        out = subprocess.run(["/usr/sbin/lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], capture_output=True, text=True, timeout=15)
        pids = [int(x) for x in out.stdout.split()]
        for pid in pids:
            cmd = subprocess.run(["/bin/ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=15).stdout
            if "PerfoDailyServer" in cmd and pid != os.getpid():
                os.kill(pid, signal.SIGTERM)
        for i in range(40):
            if not _port_in_use(host, port):
                log.info("zamknięto starszy serwer %s, uruchamiam %s", running, __version__)
                return True
            if i == 20:
                for pid in pids:
                    cmd = subprocess.run(["/bin/ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=15).stdout
                    if "PerfoDailyServer" in cmd:
                        os.kill(pid, signal.SIGKILL)
            time.sleep(0.5)
    except (OSError, ValueError, subprocess.SubprocessError):
        log.exception("nie udało się zamknąć starszego serwera")
    return False


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        os.chdir(os.path.dirname(sys.executable))
    main()
