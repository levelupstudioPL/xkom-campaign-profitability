"""CLI: python -m app.cli <komenda>

  create-admin --email x --name "Imię" [--password ...]   tworzy administratora (hasło z promptu, jeśli brak)
  create-user  --email x --name "Imię" --role specialist|lead|admin [--accounts xkom,neonet]
  seed-demo [--days 60]                                   dane syntetyczne dla xkom i neonet
  import --account xkom --source ads_campaign --file raport.csv
  run [--account xkom] [--date 2026-12-14] [--dry-run]    przeliczenie reguł i publikacja listy
  verify                                                  weryfikacja kart "Zrobione" po terminie
  check [--account xkom]                                  test połączeń z Google Ads API i GA4
  sync [--account xkom] [--days 3] [--sources ads_campaign,ga4_campaign]   pobranie danych z API
  purge-sessions
  predykcja-ruch [--od 2025-08-01] [--do 2026-12-16] [--out ruch.json] [--bez-api]
                                                          ruch Apple (GA4 + Ads) dla aplikacji predykcji zakupów
"""
from __future__ import annotations

import argparse
import datetime as dt
import getpass
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # konsola Windows (cp1252) a polskie znaki

from sqlalchemy import select

from .config import settings
from .db import SessionLocal, init_db
from .models import ROLES, Account, User
from .pipeline.accounts import sync_accounts_from_yaml
from .security import hash_password, purge_expired_sessions, validate_password


def _password(args) -> str:
    pw = getattr(args, "password", None)
    if not pw:
        pw = getpass.getpass("Hasło: ")
        if pw != getpass.getpass("Powtórz hasło: "):
            sys.exit("Hasła się różnią")
    validate_password(pw)
    return pw


def cmd_create_user(args, role: str | None = None):
    role = role or args.role
    if role not in ROLES:
        sys.exit(f"Rola musi być jedną z {ROLES}")
    pw = _password(args)
    with SessionLocal() as db:
        if db.scalar(select(User).where(User.email == args.email.lower())):
            sys.exit("Użytkownik już istnieje")
        accounts = [a.strip() for a in (getattr(args, "accounts", "") or "").split(",") if a.strip()]
        u = User(email=args.email.lower(), name=args.name, password_hash=hash_password(pw), role=role, accounts=accounts)
        db.add(u)
        db.commit()
        print(f"Utworzono {role}: {u.email}")


def cmd_seed_demo(args):
    from .pipeline.synthetic import generate
    run_date = dt.date.today() - dt.timedelta(days=1)
    with SessionLocal() as db:
        sync_accounts_from_yaml(db)
        counts = generate(db, run_date, days=args.days)
    for k, v in counts.items():
        print(f"  {k}: {v}")
    print(f"Dane demo do {run_date}. Teraz: python -m app.cli run")


def cmd_import(args):
    from .pipeline.csv_import import import_csv
    raw = Path(args.file).read_bytes()
    with SessionLocal() as db:
        res = import_csv(db, raw, args.source, args.account, Path(args.file).name)
    print(f"Zaimportowano {res.rows} wierszy ({res.date_min} – {res.date_max}); kolumny: {res.columns_mapped}")
    for w in res.warnings:
        print("  ! " + w)


def cmd_run(args):
    from .rules.engine import run_account, verify_due
    run_date = dt.date.fromisoformat(args.date) if args.date else dt.date.today() - dt.timedelta(days=1)
    with SessionLocal() as db:
        sync_accounts_from_yaml(db)
        accs = db.execute(select(Account)).scalars().all()
        if args.account:
            accs = [a for a in accs if a.key == args.account]
        for acc in accs:
            run = run_account(db, acc, run_date, dry_run=args.dry_run)
            print(f"[{acc.key}] {run.status}: kandydatów {run.candidates}, kart {run.cards_created}")
            for line in run.log:
                print("   " + line)
            if args.dry_run:
                for c in getattr(run, "_cards", []):
                    flag = "*" if c.on_shortlist else " "
                    print(f"  {flag} {c.severity:8} {c.rule_id:13} {c.score:9.0f}  {c.title}")
        if not args.dry_run:
            n = verify_due(db, dt.date.today())
            print(f"Zweryfikowano kart: {n}")


def cmd_check(args):
    from .pipeline.api_sync import check_connections
    with SessionLocal() as db:
        sync_accounts_from_yaml(db)
        for acc in db.execute(select(Account)).scalars().all():
            if args.account and acc.key != args.account:
                continue
            print(f"[{acc.key}]")
            for line in check_connections(acc):
                print("   " + line)


def cmd_sync(args):
    from .pipeline.api_sync import sync_account
    sources = tuple(s.strip() for s in args.sources.split(",") if s.strip()) if args.sources else None
    with SessionLocal() as db:
        sync_accounts_from_yaml(db)
        for acc in db.execute(select(Account)).scalars().all():
            if args.account and acc.key != args.account:
                continue
            print(f"[{acc.key}]")
            for r in sync_account(db, acc, days=args.days, sources=sources):
                print("   " + (f"{r['source']}: {r['rows']} wierszy ({r['date_min']} – {r['date_max']})" if "rows" in r else f"{r['source']}: BŁĄD {r['error']}"))


def cmd_verify(_):
    from .rules.engine import verify_due
    with SessionLocal() as db:
        print(f"Zweryfikowano kart: {verify_due(db, dt.date.today())}")


def cmd_publish_web(args):
    from . import web_export
    with SessionLocal() as db:
        if args.out:
            Path(args.out).write_bytes(web_export.export_json(db))
            print(f"Zapisano {args.out}")
            return
        res = web_export.publish(db)
        print(f"Opublikowano: commit {res.get('commit')} ({res['bytes']} B) → {res.get('url')}")


def cmd_predykcja_ruch(args):
    from . import predykcja_export as pe
    od = dt.date.fromisoformat(args.od) if args.od else None
    do = dt.date.fromisoformat(args.do) if args.do else None
    with SessionLocal() as db:
        sync_accounts_from_yaml(db)
        if args.out:
            import json
            dane = pe.eksportuj(db, od, do, bez_api=args.bez_api)
            Path(args.out).write_text(json.dumps(dane, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"Zapisano {args.out}: {len(dane['linie'])} linii, zakres {dane['zakres']}")
            for s in dane["status"]:
                print(f"   [{s['konto']}] {s['zrodlo']}: {s['status']} {s.get('blad', '')}")
            return
        if not pe.skonfigurowany():
            sys.exit("Brak PREDYKCJA_REPO / tokenu w .env — użyj --out plik.json albo uzupełnij konfigurację")
        res = pe.publikuj(db, od, do, bez_api=args.bez_api)
        print(f"Opublikowano ruch.json: {res['linie']} linii, commit {res.get('commit')} ({res['bytes']} B)")


def cmd_purge(_):
    with SessionLocal() as db:
        purge_expired_sessions(db)
    print("OK")


def cmd_reset_password(args):
    """Serwer bez pulpitu (VPS): nowe hasło i zdjęcie blokady z konsoli, przez SSH."""
    from .security import destroy_all_sessions
    pw = _password(args)
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == args.email.lower()))
        if u is None:
            sys.exit("Nie ma takiego użytkownika")
        u.password_hash = hash_password(pw)
        u.must_change_password = False
        u.is_active = True
        u.failed_logins, u.locked_until = 0, None
        destroy_all_sessions(db, u.id)
        db.commit()
        print(f"Nowe hasło ustawione, blokada zdjęta: {u.email}")


def cmd_seed_state(args):
    """Chmura: użytkownicy, konta, kalibracja i lista mailingowa z serwera lokalnego (przy każdym przebiegu)."""
    import json

    from .cloud import import_state
    f = Path(args.file)
    if not f.exists() or not f.read_text(encoding="utf-8").strip():
        print("Brak pliku stanu — pomijam")
        return
    init_db()
    with SessionLocal() as db:
        print("Stan:", import_state(db, json.loads(f.read_text(encoding="utf-8"))))


def cmd_cycle_report(args):
    """Chmura: wynik ostatniego cyklu do pliku JSON (czyta go panel „Chmura” w aplikacji)."""
    import json

    from .cloud import cycle_report
    with SessionLocal() as db:
        rep = cycle_report(db)
    Path(args.file).write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
    print(f"Wynik cyklu: {rep['status']}")
    for p in rep["problems"]:
        print(f"::warning::{p}")


def cmd_prune_raw(args):
    """Usuwa surowe dane starsze niż N dni i kompaktuje bazę (chmura: mniejszy plik między przebiegami)."""
    from sqlalchemy import delete, text

    from .db import Base, engine
    from .models import _Daily
    cutoff = dt.date.today() - dt.timedelta(days=args.keep_days)
    total = 0
    with SessionLocal() as db:
        for mapper in Base.registry.mappers:
            cls = mapper.class_
            if issubclass(cls, _Daily):
                total += db.execute(delete(cls).where(cls.date < cutoff)).rowcount or 0
        db.commit()
    if settings.database_url.startswith("sqlite"):
        with engine.connect() as c:
            c.execution_options(isolation_level="AUTOCOMMIT").execute(text("VACUUM"))
    print(f"Usunięto {total} wierszy starszych niż {cutoff}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="perfo-daily")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("create-admin")
    a.add_argument("--email", required=True)
    a.add_argument("--name", required=True)
    a.add_argument("--password")
    a.set_defaults(fn=lambda args: cmd_create_user(args, role="admin"))
    u = sub.add_parser("create-user")
    u.add_argument("--email", required=True)
    u.add_argument("--name", required=True)
    u.add_argument("--role", default="specialist")
    u.add_argument("--accounts", default="")
    u.add_argument("--password")
    u.set_defaults(fn=cmd_create_user)
    s = sub.add_parser("seed-demo")
    s.add_argument("--days", type=int, default=60)
    s.set_defaults(fn=cmd_seed_demo)
    i = sub.add_parser("import")
    i.add_argument("--account", required=True)
    i.add_argument("--source", required=True)
    i.add_argument("--file", required=True)
    i.set_defaults(fn=cmd_import)
    r = sub.add_parser("run")
    r.add_argument("--account")
    r.add_argument("--date")
    r.add_argument("--dry-run", action="store_true")
    r.set_defaults(fn=cmd_run)
    sub.add_parser("verify").set_defaults(fn=cmd_verify)
    c = sub.add_parser("check")
    c.add_argument("--account")
    c.set_defaults(fn=cmd_check)
    y = sub.add_parser("sync")
    y.add_argument("--account")
    y.add_argument("--days", type=int, default=None)
    y.add_argument("--sources", default="")
    y.set_defaults(fn=cmd_sync)
    ss = sub.add_parser("seed-state", help="chmura: wczytaj stan z serwera lokalnego do pustej bazy")
    ss.add_argument("--file", required=True)
    ss.set_defaults(fn=cmd_seed_state)
    cr = sub.add_parser("cycle-report", help="chmura: wynik ostatniego cyklu do JSON")
    cr.add_argument("--file", required=True)
    cr.set_defaults(fn=cmd_cycle_report)
    pr2 = sub.add_parser("prune-raw", help="usuń surowe dane starsze niż N dni + VACUUM")
    pr2.add_argument("--keep-days", type=int, default=120)
    pr2.set_defaults(fn=cmd_prune_raw)
    rp = sub.add_parser("reset-password", help="nowe hasło + zdjęcie blokady (np. przez SSH na VPS)")
    rp.add_argument("--email", required=True)
    rp.add_argument("--password")
    rp.set_defaults(fn=cmd_reset_password)
    sub.add_parser("purge-sessions").set_defaults(fn=cmd_purge)
    w = sub.add_parser("publish-web", help="eksport podglądu web i push do repo (albo --out plik.json bez pushu)")
    w.add_argument("--out")
    w.set_defaults(fn=cmd_publish_web)
    pr = sub.add_parser("predykcja-ruch", help="ruch Apple z GA4 i Google Ads → predykcja/dane/ruch.json w repo predykcji")
    pr.add_argument("--od", help="początek zakresu (domyślnie 7 dni wstecz); jednorazowo np. 2025-08-01")
    pr.add_argument("--do", help="koniec zakresu (domyślnie wczoraj)")
    pr.add_argument("--out", help="zapisz do pliku zamiast pushu")
    pr.add_argument("--bez-api", action="store_true", help="tylko dane z bazy Perfo (bez zapytań do API)")
    pr.set_defaults(fn=cmd_predykcja_ruch)
    args = p.parse_args(argv)
    init_db()
    args.fn(args)


if __name__ == "__main__":
    main()
