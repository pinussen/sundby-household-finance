"""Provider-neutral, idempotent import of synthetic or approved booked transactions."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
import re

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base, _new_id
from .types import MinorAmount, NonemptyText

IMPORT_VERSION = 1


class FinancialAccount(Base):
    """Separate card/bank identity; deliberately unrelated to bill-plan Account."""
    __tablename__ = "financial_accounts"
    __table_args__ = (CheckConstraint("kind IN ('bank', 'card')", name="kind"),)
    id: Mapped[str] = mapped_column(NonemptyText(36), primary_key=True, default=_new_id)
    alias: Mapped[str] = mapped_column(NonemptyText(100), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="SEK")


class SpendingTransaction(Base):
    __tablename__ = "spending_transactions"
    __table_args__ = (
        UniqueConstraint("account_id", "source_id", name="uq_spending_source"),
        CheckConstraint("event_type IN ('purchase','refund','fee','interest','transfer','card_payment','unknown')", name="event_type"),
        CheckConstraint("status = 'booked'", name="booked_only"),
    )
    id: Mapped[str] = mapped_column(NonemptyText(36), primary_key=True, default=_new_id)
    account_id: Mapped[str] = mapped_column(NonemptyText(36), ForeignKey("financial_accounts.id", ondelete="RESTRICT"), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(NonemptyText(200), nullable=False)
    transport: Mapped[str] = mapped_column(NonemptyText(40), nullable=False)
    booked_on: Mapped[date] = mapped_column(nullable=False, index=True)
    merchant: Mapped[str] = mapped_column(NonemptyText(200), nullable=False)
    amount_minor: Mapped[int] = mapped_column(MinorAmount(), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="booked")
    manual_category: Mapped[str | None] = mapped_column(String(100), nullable=True)


class SpendingRule(Base):
    __tablename__ = "spending_rules"
    id: Mapped[str] = mapped_column(NonemptyText(36), primary_key=True, default=_new_id)
    merchant_pattern: Mapped[str] = mapped_column(NonemptyText(200), nullable=False, unique=True)
    category: Mapped[str] = mapped_column(NonemptyText(100), nullable=False)


def _minor(value: object) -> int:
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount * 100 != (amount * 100).to_integral_value():
            raise ValueError
        minor = int(amount * 100)
        if minor == 0 or abs(minor) > 9_000_000_000_000_000:
            raise ValueError
        return minor
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("INVALID_AMOUNT") from None


def _event(row: dict) -> tuple[str, int]:
    kind = row.get("type")
    amount = _minor(row.get("amount"))
    if kind not in {"purchase", "refund", "fee", "interest", "transfer", "card_payment", "unknown"}:
        raise ValueError("INVALID_EVENT_TYPE")
    if kind in {"purchase", "fee", "interest"} and amount >= 0:
        raise ValueError("INVALID_DIRECTION")
    if kind == "refund" and amount <= 0:
        raise ValueError("INVALID_DIRECTION")
    if kind in {"transfer", "card_payment", "unknown"} and amount == 0:
        raise ValueError("INVALID_DIRECTION")
    return kind, amount


def import_booked(database, payload: dict) -> dict:
    """Atomically upsert a versioned batch; stable source IDs unify transports."""
    if not isinstance(payload, dict) or payload.get("version") != IMPORT_VERSION:
        raise ValueError("UNSUPPORTED_IMPORT_VERSION")
    account = payload.get("account")
    rows = payload.get("transactions")
    if not isinstance(account, dict) or account.get("kind") not in {"bank", "card"} or not isinstance(rows, list):
        raise ValueError("INVALID_IMPORT")
    if not isinstance(account.get("alias"), str) or not account["alias"].strip() or len(account["alias"]) > 100:
        raise ValueError("INVALID_ACCOUNT")
    account_currency = account.get("currency", "SEK")
    if not isinstance(account_currency, str) or not re.fullmatch(r"[A-Z]{3}", account_currency):
        raise ValueError("INVALID_CURRENCY")
    prepared = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("INVALID_TRANSACTION")
        source_id, merchant = row.get("source_id"), row.get("merchant")
        if not isinstance(source_id, str) or not source_id.strip() or len(source_id) > 200 or not isinstance(merchant, str) or not merchant.strip() or len(merchant) > 200:
            raise ValueError("INVALID_TRANSACTION")
        kind, minor = _event(row)
        try:
            booked = date.fromisoformat(row["booked_on"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("INVALID_DATE") from None
        currency = row.get("currency", "SEK")
        if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError("INVALID_CURRENCY")
        if source_id in seen:
            raise ValueError("DUPLICATE_SOURCE_ID_IN_BATCH")
        seen.add(source_id)
        prepared.append((source_id, merchant.strip(), booked, currency, kind, minor))
    with database.session() as session:
        acct = session.scalar(select(FinancialAccount).where(FinancialAccount.alias == account.get("alias")))
        if acct is None:
            acct = FinancialAccount(alias=account["alias"], kind=account["kind"], currency=account_currency)
            session.add(acct)
            session.flush()
        elif acct.kind != account["kind"] or acct.currency != account_currency:
            raise ValueError("ACCOUNT_IDENTITY_CONFLICT")
        rules = list(session.scalars(select(SpendingRule)))
        inserted = updated = unchanged = 0
        for source_id, merchant, booked, currency, kind, minor in prepared:
            tx = session.scalar(select(SpendingTransaction).where(SpendingTransaction.account_id == acct.id, SpendingTransaction.source_id == source_id))
            if tx is None:
                normalized = merchant.casefold()
                category = next((r.category for r in rules if r.merchant_pattern.casefold() in normalized), None)
                tx = SpendingTransaction(account_id=acct.id, source_id=source_id, transport=str(payload.get("transport", "provider-neutral")), booked_on=booked, merchant=merchant, amount_minor=minor, currency=currency, event_type=kind, category=category)
                session.add(tx); inserted += 1
            else:
                changed = (tx.booked_on, tx.merchant, tx.amount_minor, tx.currency, tx.event_type) != (booked, merchant, minor, currency, kind)
                if changed:
                    tx.booked_on, tx.merchant, tx.amount_minor, tx.currency, tx.event_type = booked, merchant, minor, currency, kind
                    updated += 1
                else: unchanged += 1
                tx.transport = str(payload.get("transport", "provider-neutral"))
                if tx.manual_category is None:
                    normalized = merchant.casefold()
                    tx.category = next((r.category for r in rules if r.merchant_pattern.casefold() in normalized), None)
        return {"inserted": inserted, "updated": updated, "unchanged": unchanged}


def set_category_rule(database, merchant_pattern: str, category: str) -> None:
    if not merchant_pattern.strip() or not category.strip():
        raise ValueError("INVALID_RULE")
    with database.session() as session:
        rule = session.scalar(select(SpendingRule).where(SpendingRule.merchant_pattern == merchant_pattern))
        if rule is None:
            session.add(SpendingRule(merchant_pattern=merchant_pattern, category=category))
        else:
            rule.category = category


def set_manual_category(database, transaction_id: str, category: str | None) -> None:
    with database.session() as session:
        tx = session.get(SpendingTransaction, transaction_id)
        if tx is None:
            raise ValueError("TRANSACTION_NOT_FOUND")
        tx.manual_category = category
        if category is not None:
            tx.category = category


def monthly_spending(database, year: int, month: int) -> list[dict]:
    if not 1 <= month <= 12:
        raise ValueError("INVALID_MONTH")
    start, end = date(year, month, 1), date(year + (month == 12), month % 12 + 1, 1)
    with database.session() as session:
        rows = session.execute(select(SpendingTransaction, FinancialAccount.alias).join(FinancialAccount).where(SpendingTransaction.booked_on >= start, SpendingTransaction.booked_on < end)).all()
        return [{"account": alias, "merchant": tx.merchant, "date": tx.booked_on.isoformat(), "amount_minor": tx.amount_minor, "currency": tx.currency, "event_type": tx.event_type, "category": tx.manual_category or tx.category} for tx, alias in rows if tx.event_type in {"purchase", "refund", "fee", "interest"}]
