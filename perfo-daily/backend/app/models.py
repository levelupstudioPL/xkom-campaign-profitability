"""Modele danych: użytkownicy i bezpieczeństwo, dane kampanijne (raw), karty rekomendacji."""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


# ---------------------------------------------------------------- użytkownicy i sesje

ROLES = ("specialist", "lead", "admin")


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="specialist")
    accounts: Mapped[list] = mapped_column(JSON(none_as_null=True), default=list)  # [] = wszystkie konta
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_login_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    sessions: Mapped[list[UserSession]] = relationship(back_populates="user", cascade="all, delete-orphan")

    def can_see(self, account: str) -> bool:
        return not self.accounts or account in self.accounts


class UserSession(Base):
    """Sesja po stronie serwera; w cookie trafia tylko losowy token, w bazie jego hash."""
    __tablename__ = "user_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)

    user: Mapped[User] = relationship(back_populates="sessions")


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    object_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    object_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


class LoginAttempt(Base):
    """Rate limiting logowania per IP (trwałe, działa też po restarcie)."""
    __tablename__ = "login_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ip: Mapped[str] = mapped_column(String(64), index=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    success: Mapped[bool] = mapped_column(Boolean, default=False)


# ---------------------------------------------------------------- konta i importy

class Account(Base):
    __tablename__ = "accounts"
    key: Mapped[str] = mapped_column(String(32), primary_key=True)        # xkom | neonet
    name: Mapped[str] = mapped_column(String(120))
    customer_id: Mapped[str | None] = mapped_column(String(32), nullable=True)  # Google Ads CID
    ga4_property: Mapped[str | None] = mapped_column(String(32), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="PLN")
    target_roas: Mapped[float] = mapped_column(Float, default=5.0)
    target_cpa: Mapped[float] = mapped_column(Float, default=60.0)
    monthly_budget: Mapped[float] = mapped_column(Float, default=0.0)
    brand_pattern: Mapped[str] = mapped_column(String(255), default="brand")  # fragment nazwy kampanii
    excluded_brands: Mapped[list] = mapped_column(JSON(none_as_null=True), default=list)
    promo_days: Mapped[list] = mapped_column(JSON(none_as_null=True), default=list)              # ["2026-11-27", ...]
    category_margins: Mapped[dict] = mapped_column(JSON(none_as_null=True), default=dict)        # {"laptopy": 0.08}
    default_margin: Mapped[float] = mapped_column(Float, default=0.10)
    merchant_id: Mapped[str | None] = mapped_column(String(32), nullable=True)   # P1-2: Google Merchant Center


class ImportBatch(Base):
    __tablename__ = "import_batches"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    account: Mapped[str] = mapped_column(String(32), index=True)
    source: Mapped[str] = mapped_column(String(32), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    rows: Mapped[int] = mapped_column(Integer, default=0)
    date_min: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    date_max: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    warnings: Mapped[list] = mapped_column(JSON(none_as_null=True), default=list)
    imported_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True)


# ---------------------------------------------------------------- dane raw (dzienne)

class _Daily:
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[dt.date] = mapped_column(Date, index=True)
    account: Mapped[str] = mapped_column(String(32), index=True)
    batch_id: Mapped[str | None] = mapped_column(String(32), nullable=True)


class AdsCampaignDaily(_Daily, Base):
    __tablename__ = "ads_campaign_daily"
    campaign_id: Mapped[str] = mapped_column(String(32), index=True)
    campaign_name: Mapped[str] = mapped_column(String(255))
    campaign_type: Mapped[str] = mapped_column(String(32), default="SEARCH")
    status: Mapped[str] = mapped_column(String(32), default="ENABLED")
    bidding_strategy: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_roas: Mapped[float | None] = mapped_column(Float, nullable=True)
    target_cpa: Mapped[float | None] = mapped_column(Float, nullable=True)
    budget: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    impressions: Mapped[int] = mapped_column(Integer, default=0)
    clicks: Mapped[int] = mapped_column(Integer, default=0)
    conversions: Mapped[float] = mapped_column(Float, default=0.0)
    conv_value: Mapped[float] = mapped_column(Float, default=0.0)
    search_is: Mapped[float | None] = mapped_column(Float, nullable=True)
    lost_is_budget: Mapped[float | None] = mapped_column(Float, nullable=True)
    lost_is_rank: Mapped[float | None] = mapped_column(Float, nullable=True)
    __table_args__ = (UniqueConstraint("date", "account", "campaign_id", name="uq_ads_campaign_daily"),)


class AdsAdGroupDaily(_Daily, Base):
    __tablename__ = "ads_adgroup_daily"
    campaign_id: Mapped[str] = mapped_column(String(32), index=True)
    campaign_name: Mapped[str] = mapped_column(String(255))
    ad_group_id: Mapped[str] = mapped_column(String(32), index=True)
    ad_group_name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), default="ENABLED")
    final_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ad_strength: Mapped[str | None] = mapped_column(String(32), nullable=True)   # POOR/AVERAGE/GOOD/EXCELLENT
    headlines_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    descriptions_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ad_policy_status: Mapped[str | None] = mapped_column(String(32), nullable=True)  # APPROVED/LIMITED/DISAPPROVED
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    impressions: Mapped[int] = mapped_column(Integer, default=0)
    clicks: Mapped[int] = mapped_column(Integer, default=0)
    conversions: Mapped[float] = mapped_column(Float, default=0.0)
    conv_value: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (UniqueConstraint("date", "account", "ad_group_id", name="uq_ads_adgroup_daily"),)


class AdsSearchTermDaily(_Daily, Base):
    __tablename__ = "ads_search_term_daily"
    campaign_id: Mapped[str] = mapped_column(String(32), index=True)
    ad_group_id: Mapped[str] = mapped_column(String(32), index=True)
    search_term: Mapped[str] = mapped_column(String(255), index=True)
    match_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_keyword: Mapped[bool] = mapped_column(Boolean, default=False)   # czy jest już słowem kluczowym
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    impressions: Mapped[int] = mapped_column(Integer, default=0)
    clicks: Mapped[int] = mapped_column(Integer, default=0)
    conversions: Mapped[float] = mapped_column(Float, default=0.0)
    conv_value: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (Index("ix_st_acc_term_date", "account", "search_term", "date"),)


class AdsKeywordDaily(_Daily, Base):
    __tablename__ = "ads_keyword_daily"
    campaign_id: Mapped[str] = mapped_column(String(32), index=True)
    ad_group_id: Mapped[str] = mapped_column(String(32), index=True)
    keyword_id: Mapped[str] = mapped_column(String(32))
    keyword: Mapped[str] = mapped_column(String(255))
    match_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    quality_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    impressions: Mapped[int] = mapped_column(Integer, default=0)
    clicks: Mapped[int] = mapped_column(Integer, default=0)
    conversions: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (UniqueConstraint("date", "account", "ad_group_id", "keyword_id", name="uq_ads_keyword_daily"),)


class AdsProductDaily(_Daily, Base):
    __tablename__ = "ads_product_daily"
    campaign_id: Mapped[str] = mapped_column(String(32), index=True)
    item_id: Mapped[str] = mapped_column(String(64), index=True)
    product_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category: Mapped[str | None] = mapped_column(String(120), nullable=True)
    availability: Mapped[str | None] = mapped_column(String(32), nullable=True)  # in_stock / out_of_stock
    product_status: Mapped[str | None] = mapped_column(String(32), nullable=True) # approved / disapproved
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    impressions: Mapped[int] = mapped_column(Integer, default=0)
    clicks: Mapped[int] = mapped_column(Integer, default=0)
    conversions: Mapped[float] = mapped_column(Float, default=0.0)
    conv_value: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (UniqueConstraint("date", "account", "campaign_id", "item_id", name="uq_ads_product_daily"),)


class AdsAssetGroupDaily(_Daily, Base):
    """Performance Max: grupa plików (asset group) dziennie."""
    __tablename__ = "ads_asset_group_daily"
    campaign_id: Mapped[str] = mapped_column(String(32), index=True)
    campaign_name: Mapped[str] = mapped_column(String(255))
    asset_group_id: Mapped[str] = mapped_column(String(32), index=True)
    asset_group_name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ad_strength: Mapped[str | None] = mapped_column(String(32), nullable=True)   # POOR/AVERAGE/GOOD/EXCELLENT
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    impressions: Mapped[int] = mapped_column(Integer, default=0)
    clicks: Mapped[int] = mapped_column(Integer, default=0)
    conversions: Mapped[float] = mapped_column(Float, default=0.0)
    conv_value: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (UniqueConstraint("date", "account", "asset_group_id", name="uq_ads_asset_group_daily"),)


class AdsChangeEvent(_Daily, Base):
    """Historia zmian z Google Ads (change_event, maks. 30 dni wstecz). date = dzień zmiany."""
    __tablename__ = "ads_change_event"
    change_id: Mapped[str] = mapped_column(String(255), index=True)
    changed_at: Mapped[str] = mapped_column(String(32))               # "2026-12-16 14:03:11"
    campaign_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    ad_group_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resource_type: Mapped[str | None] = mapped_column(String(48), nullable=True)
    operation: Mapped[str | None] = mapped_column(String(16), nullable=True)
    changed_fields: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    user_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_type: Mapped[str | None] = mapped_column(String(48), nullable=True)
    __table_args__ = (UniqueConstraint("date", "account", "change_id", name="uq_ads_change_event"),)


class Ga4CampaignDaily(_Daily, Base):
    __tablename__ = "ga4_campaign_daily"
    campaign_id: Mapped[str] = mapped_column(String(32), index=True)
    campaign_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sessions: Mapped[int] = mapped_column(Integer, default=0)
    engaged_sessions: Mapped[int] = mapped_column(Integer, default=0)
    item_views: Mapped[int] = mapped_column(Integer, default=0)
    add_to_cart: Mapped[int] = mapped_column(Integer, default=0)
    begin_checkout: Mapped[int] = mapped_column(Integer, default=0)
    purchases: Mapped[int] = mapped_column(Integer, default=0)
    revenue: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (UniqueConstraint("date", "account", "campaign_id", name="uq_ga4_campaign_daily"),)


class Ga4LandingDaily(_Daily, Base):
    __tablename__ = "ga4_landing_daily"
    campaign_id: Mapped[str] = mapped_column(String(32), index=True)
    landing_page: Mapped[str] = mapped_column(String(512))
    sessions: Mapped[int] = mapped_column(Integer, default=0)
    engaged_sessions: Mapped[int] = mapped_column(Integer, default=0)
    item_views: Mapped[int] = mapped_column(Integer, default=0)
    add_to_cart: Mapped[int] = mapped_column(Integer, default=0)
    purchases: Mapped[int] = mapped_column(Integer, default=0)
    revenue: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (UniqueConstraint("date", "account", "campaign_id", "landing_page", name="uq_ga4_landing_daily"),)


class Ga4DeviceDaily(_Daily, Base):
    __tablename__ = "ga4_device_daily"
    campaign_id: Mapped[str] = mapped_column(String(32), index=True)
    device: Mapped[str] = mapped_column(String(16))   # mobile / desktop / tablet
    sessions: Mapped[int] = mapped_column(Integer, default=0)
    purchases: Mapped[int] = mapped_column(Integer, default=0)
    revenue: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (UniqueConstraint("date", "account", "campaign_id", "device", name="uq_ga4_device_daily"),)


# ---------------------------------------------------------------- karty i reguły

CARD_STATUSES = ("open", "done", "snoozed", "dismissed")
# powód odrzucenia → na ile dni wyciszyć regułę dla tego obiektu
DISMISS_REASONS = {"intended": 30, "already_done": 14, "not_worth": 30, "bad_advice": 30, "bad_rule": 30, "bad_data": 7,
                   "blocked": 7, "other": 30}
DISMISS_WRONG = ("bad_rule", "bad_data", "bad_advice")   # liczą się przeciw trafności reguły


class Card(Base):
    __tablename__ = "cards"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    run_date: Mapped[dt.date] = mapped_column(Date, index=True)
    account: Mapped[str] = mapped_column(String(32), index=True)
    rule_id: Mapped[str] = mapped_column(String(32), index=True)
    category: Mapped[str] = mapped_column(String(16))
    severity: Mapped[str] = mapped_column(String(16))       # low / medium / high / critical
    object_level: Mapped[str] = mapped_column(String(16))   # account/campaign/adgroup/keyword/search_term/landing/product
    object_id: Mapped[str] = mapped_column(String(255))
    object_name: Mapped[str] = mapped_column(String(255))
    campaign_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    campaign_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)  # sha1(account|rule|object)
    title: Mapped[str] = mapped_column(String(255))
    summary: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list] = mapped_column(JSON(none_as_null=True), default=list)   # [{label, value, baseline, unit, source}]
    action: Mapped[dict] = mapped_column(JSON(none_as_null=True), default=dict)     # {steps:[], deep_link, copy_items:[]}
    related: Mapped[list] = mapped_column(JSON(none_as_null=True), default=list)    # powiązane sygnały (zdeduplikowane)
    value_pln: Mapped[float] = mapped_column(Float, default=0.0)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    urgency: Mapped[int] = mapped_column(Integer, default=1)
    novelty: Mapped[float] = mapped_column(Float, default=1.0)
    score: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    on_shortlist: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    status_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snooze_until: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    dismiss_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    verify_due: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    verify_result: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    __table_args__ = (Index("ix_cards_run_account", "run_date", "account"),)


class RuleOverride(Base):
    """Nadpisania katalogu przez lead'a: on/off i progi per konto."""
    __tablename__ = "rule_overrides"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[str] = mapped_column(String(32), index=True)
    account: Mapped[str] = mapped_column(String(32), default="*")  # * = wszystkie
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    params: Mapped[dict] = mapped_column(JSON(none_as_null=True), default=dict)
    updated_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    __table_args__ = (UniqueConstraint("rule_id", "account", name="uq_rule_override"),)


class RuleMute(Base):
    """Wyciszenie reguły dla obiektu (cooldown po Zrobione / Odrzucone)."""
    __tablename__ = "rule_mutes"
    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    until: Mapped[dt.date | None] = mapped_column(Date, nullable=True)  # None = na stałe
    reason: Mapped[str] = mapped_column(String(32))
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    run_date: Mapped[dt.date] = mapped_column(Date, index=True)
    account: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="running")   # running/ok/blocked/error
    candidates: Mapped[int] = mapped_column(Integer, default=0)
    cards_created: Mapped[int] = mapped_column(Integer, default=0)
    data_quality: Mapped[dict] = mapped_column(JSON(none_as_null=True), default=dict)
    log: Mapped[list] = mapped_column(JSON(none_as_null=True), default=list)


FEEDBACK_KINDS = ("bug", "idea", "question", "praise")
FEEDBACK_STATUSES = ("new", "planned", "done", "rejected")


class Feedback(Base):
    """Opinie zespołu o całej aplikacji (nie o pojedynczej karcie) z odpowiedzią osoby prowadzącej."""
    __tablename__ = "feedback"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)      # 1-5, opcjonalna
    text: Mapped[str] = mapped_column(Text)
    account: Mapped[str | None] = mapped_column(String(32), nullable=True)
    version: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(16), default="new", index=True)
    reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    reply_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reply_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DailyCycle(Base):
    """Wynik porannego cyklu (sync → przeliczenie → weryfikacja) — do alertu, gdy coś się nie udało."""
    __tablename__ = "daily_cycles"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="running")   # running/ok/partial/error
    problems: Mapped[list] = mapped_column(JSON(none_as_null=True), default=list)            # ["[xkom] ads_products: …"]
    details: Mapped[dict] = mapped_column(JSON(none_as_null=True), default=dict)


class CompetitorPrice(Base):
    """P1-4: ostatni zrzut cen konkurencji z monitoringu cen (per konto i SKU); podmieniany przy każdym pobraniu."""
    __tablename__ = "competitor_prices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account: Mapped[str] = mapped_column(String(32), index=True)
    sku: Mapped[str] = mapped_column(String(64), index=True)
    ean: Mapped[str | None] = mapped_column(String(32), nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category: Mapped[str | None] = mapped_column(String(120), nullable=True)
    own_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    cheapest_shop: Mapped[str | None] = mapped_column(String(48), nullable=True)
    cheapest_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    cheapest_promo: Mapped[bool] = mapped_column(Boolean, default=False)
    diff_pln: Mapped[float | None] = mapped_column(Float, nullable=True)
    diff_pct: Mapped[float | None] = mapped_column(Float, nullable=True)       # ułamek: 0.12 = x-kom drożej o 12%
    url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    generated_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DailyBrief(Base):
    """P1-6: poranny skrót (Claude albo szablon) — wyświetlany w aplikacji i wysyłany mailem."""
    __tablename__ = "daily_briefs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    brief_date: Mapped[dt.date] = mapped_column(Date, index=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    source: Mapped[str] = mapped_column(String(16), default="template")   # claude / template
    text: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSON(none_as_null=True), default=dict)
    sent_to: Mapped[list] = mapped_column(JSON(none_as_null=True), default=list)
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    send_error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class MailRecipient(Base):
    """P1-6: lista mailingowa porannego raportu."""
    __tablename__ = "mail_recipients"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    accounts: Mapped[list] = mapped_column(JSON(none_as_null=True), default=list)   # puste = wszystkie konta
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)



class MerchantProduct(Base):
    """P1-2: stan produktu w Merchant Center (ostatni zrzut per konto): dostępność, status, problemy."""
    __tablename__ = "merchant_products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account: Mapped[str] = mapped_column(String(32), index=True)
    offer_id: Mapped[str] = mapped_column(String(128), index=True)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    availability: Mapped[str | None] = mapped_column(String(32), nullable=True)   # in_stock / out_of_stock / …
    status: Mapped[str | None] = mapped_column(String(48), nullable=True)         # ELIGIBLE / ELIGIBLE_LIMITED / NOT_ELIGIBLE_OR_DISAPPROVED
    issues: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
