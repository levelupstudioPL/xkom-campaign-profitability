"""Feedback do aplikacji: zgłoszenia zespołu, odpowiedzi prowadzących i zebrane powody odrzuceń kart."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import __version__
from ..db import get_db
from ..deps import current_user, require_role
from ..models import FEEDBACK_KINDS, FEEDBACK_STATUSES, Card, Feedback, User
from ..security import audit

router = APIRouter(prefix="/api/feedback", tags=["feedback"])
MANAGERS = ("lead", "admin")


class FeedbackIn(BaseModel):
    kind: str
    text: str = Field(min_length=3, max_length=4000)
    rating: int | None = Field(default=None, ge=1, le=5)
    account: str | None = Field(default=None, max_length=32)


class FeedbackPatch(BaseModel):
    status: str | None = None
    reply: str | None = Field(default=None, max_length=4000)


def _names(db: Session) -> dict[str, str]:
    return {u.id: u.name for u in db.scalars(select(User))}


def _out(f: Feedback, names: dict[str, str], me: str) -> dict:
    return {"id": f.id, "created_at": f.created_at, "kind": f.kind, "rating": f.rating, "text": f.text, "account": f.account,
            "version": f.version, "status": f.status, "reply": f.reply, "reply_at": f.reply_at,
            "reply_by_name": names.get(f.reply_by or ""), "user_name": names.get(f.user_id, "?"), "mine": f.user_id == me}


@router.get("")
def listing(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Prowadzący widzą wszystko, specjalista — swoje zgłoszenia i odpowiedzi na nie."""
    q = select(Feedback).order_by(Feedback.created_at.desc()).limit(300)
    if user.role not in MANAGERS:
        q = q.where(Feedback.user_id == user.id)
    names = _names(db)
    items = [_out(f, names, user.id) for f in db.scalars(q)]
    rated = [i["rating"] for i in items if i["rating"]]
    return {"items": items, "can_manage": user.role in MANAGERS, "new": sum(1 for i in items if i["status"] == "new"),
            "avg_rating": round(sum(rated) / len(rated), 1) if rated else None, "ratings": len(rated)}


@router.get("/new-count")
def new_count(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role not in MANAGERS:
        return {"new": 0}
    return {"new": db.scalar(select(func.count(Feedback.id)).where(Feedback.status == "new")) or 0}


@router.post("", status_code=status.HTTP_201_CREATED)
def create(body: FeedbackIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.kind not in FEEDBACK_KINDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Rodzaj musi być jednym z {FEEDBACK_KINDS}")
    if len(body.text.strip()) < 3:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Napisz, o co chodzi")
    account = body.account if body.account and user.can_see(body.account) else None
    f = Feedback(user_id=user.id, kind=body.kind, text=body.text.strip(), rating=body.rating, account=account, version=__version__)
    db.add(f)
    db.flush()
    audit(db, request, user.id, "feedback_created", "feedback", f.id, {"kind": f.kind})
    db.commit()
    return _out(f, _names(db), user.id)


@router.patch("/{feedback_id}")
def update(feedback_id: str, body: FeedbackPatch, request: Request, user: User = Depends(require_role(*MANAGERS)),
           db: Session = Depends(get_db)):
    f = db.get(Feedback, feedback_id)
    if f is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego zgłoszenia")
    if body.status is not None:
        if body.status not in FEEDBACK_STATUSES:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Status musi być jednym z {FEEDBACK_STATUSES}")
        f.status = body.status
    if body.reply is not None:
        text = body.reply.strip()
        f.reply = text or None
        f.reply_by, f.reply_at = (user.id, dt.datetime.now(dt.UTC)) if text else (None, None)
    audit(db, request, user.id, "feedback_updated", "feedback", f.id, {"status": f.status, "replied": bool(f.reply)})
    db.commit()
    return _out(f, _names(db), user.id)


@router.get("/dismissals")
def dismissals(days: int = Query(default=30, ge=1, le=365), user: User = Depends(require_role(*MANAGERS)),
               db: Session = Depends(get_db)):
    """Dlaczego zespół odrzuca zadania — wszystkie konta, do których prowadzący ma dostęp."""
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=days)
    cards = [c for c in db.scalars(select(Card).where(Card.status == "dismissed", Card.status_at >= since)
                                   .order_by(Card.status_at.desc())) if user.can_see(c.account)]
    names = _names(db)
    counts: dict[str, int] = {}
    for c in cards:
        counts[c.dismiss_reason or "other"] = counts.get(c.dismiss_reason or "other", 0) + 1
    return {"days": days, "total": len(cards), "counts": counts, "cards": [
        {"id": c.id, "account": c.account, "rule_id": c.rule_id, "title": c.title, "campaign_name": c.campaign_name,
         "reason": c.dismiss_reason, "comment": c.comment, "by": names.get(c.status_by or "", "?"), "at": c.status_at}
        for c in cards[:200]]}
