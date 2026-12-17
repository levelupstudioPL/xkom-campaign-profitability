"""P1-6: poranny skrót (Claude / szablon) i lista mailingowa raportu."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import brief
from ..db import get_db
from ..deps import current_user, require_role
from ..models import DailyBrief, MailRecipient, User
from ..security import audit

router = APIRouter(prefix="/api/brief", tags=["brief"])
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _out(b: DailyBrief | None) -> dict | None:
    if b is None:
        return None
    return {"id": b.id, "date": b.brief_date, "created_at": b.created_at, "source": b.source, "text": b.text,
            "data": b.data, "sent_to": b.sent_to, "sent_at": b.sent_at, "send_error": b.send_error}


@router.get("/latest")
def latest(user: User = Depends(current_user), db: Session = Depends(get_db)):
    b = db.execute(select(DailyBrief).order_by(DailyBrief.created_at.desc()).limit(1)).scalar_one_or_none()
    out = _out(b)
    if out and user.role == "specialist":   # specjalista widzi tylko swoje konta
        out["data"] = {**out["data"], "accounts": [a for a in out["data"].get("accounts", []) if a["key"] in (user.accounts or [])]}
    return {"brief": out, "smtp_configured": brief.smtp_configured()}


@router.post("/generate")
def generate(request: Request, user: User = Depends(require_role("lead", "admin")), db: Session = Depends(get_db)):
    b = brief.generate(db)
    audit(db, request, user.id, "brief_generated", detail={"source": b.source})
    db.commit()
    return {"brief": _out(b)}


class SendIn(BaseModel):
    test_email: str | None = None


@router.post("/send")
def send(body: SendIn, request: Request, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    b = db.execute(select(DailyBrief).order_by(DailyBrief.created_at.desc()).limit(1)).scalar_one_or_none() or brief.generate(db)
    if body.test_email and not _EMAIL.match(body.test_email.strip()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Zły adres e-mail")
    try:
        res = brief.send(db, b, only=[body.test_email.strip()] if body.test_email else None)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Wysyłka nieudana: {e}") from e
    audit(db, request, user.id, "brief_sent", detail={"sent": len(res["sent"]), "errors": len(res["errors"]), "test": bool(body.test_email)})
    db.commit()
    return res


class RecipientIn(BaseModel):
    email: str
    name: str | None = None
    accounts: list[str] = []


@router.get("/recipients")
def list_recipients(user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    rows = db.execute(select(MailRecipient).order_by(MailRecipient.email)).scalars().all()
    return [{"id": r.id, "email": r.email, "name": r.name, "accounts": r.accounts, "active": r.active} for r in rows]


@router.post("/recipients")
def add_recipient(body: RecipientIn, request: Request, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if not _EMAIL.match(email):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Zły adres e-mail")
    r = db.execute(select(MailRecipient).where(MailRecipient.email == email)).scalar_one_or_none()
    if r is None:
        r = MailRecipient(email=email)
        db.add(r)
    r.name, r.accounts, r.active = body.name, [a for a in body.accounts if a], True
    audit(db, request, user.id, "recipient_added", detail={"email": email})
    db.commit()
    return {"id": r.id, "email": r.email, "name": r.name, "accounts": r.accounts, "active": r.active}


@router.delete("/recipients/{rid}")
def remove_recipient(rid: int, request: Request, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    r = db.get(MailRecipient, rid)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego odbiorcy")
    db.delete(r)
    audit(db, request, user.id, "recipient_removed", detail={"email": r.email})
    db.commit()
    return {"ok": True}
