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
    manual_event_type: Mapped[str | None] = mapped_column(String(20), nullable=True)


class AmexSourceObservation(Base):
    """Multiple source observations may describe one spending transaction."""
    __tablename__ = "amex_source_observations"
    __table_args__ = (
        UniqueConstraint("account_id","transport","source_id",name="uq_amex_source"),
        CheckConstraint("transport IN ('amex-csv','amex-pdf')",name="transport"),
    )
    id: Mapped[str] = mapped_column(NonemptyText(36),primary_key=True,default=_new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("financial_accounts.id",ondelete="RESTRICT"),nullable=False,index=True)
    transaction_id: Mapped[str] = mapped_column(ForeignKey("spending_transactions.id",ondelete="RESTRICT"),nullable=False,index=True)
    source_id: Mapped[str] = mapped_column(NonemptyText(200),nullable=False)
    transport: Mapped[str] = mapped_column(String(40),nullable=False)
    transaction_date: Mapped[date] = mapped_column(nullable=False)
    processed_date: Mapped[date | None] = mapped_column(nullable=True)
    merchant: Mapped[str] = mapped_column(NonemptyText(200),nullable=False)
    amount_minor: Mapped[int] = mapped_column(MinorAmount(),nullable=False)
    event_type: Mapped[str] = mapped_column(String(20),nullable=False)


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


def import_booked(database, payload: dict, *, reject_changes=False) -> dict:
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
        if currency != account_currency or not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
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
                if reject_changes and (changed or tx.transport != payload.get("transport")):
                    raise ValueError("AMEX_REFERENCE_CONFLICT")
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
        else:
            rules = list(session.scalars(select(SpendingRule)))
            tx.category = next((r.category for r in rules if r.merchant_pattern.casefold() in tx.merchant.casefold()), None)


EXPENSE_TYPES = {"purchase", "refund", "fee", "interest"}
EVENT_TYPES = EXPENSE_TYPES | {"transfer", "card_payment", "unknown"}


def effective_event_type(tx, inferred=None):
    event = tx.manual_event_type or (inferred if tx.event_type=="unknown" and inferred else tx.event_type)
    if (event not in EVENT_TYPES
            or (event in {"purchase", "fee", "interest"} and tx.amount_minor >= 0)
            or (event == "refund" and tx.amount_minor <= 0)):
        return "unknown"
    return event


def classify_transaction(database, transaction_id, event_type=None, category=None):
    if event_type is not None and event_type not in EVENT_TYPES:
        raise ValueError("INVALID_EVENT_TYPE")
    if category is not None and (not isinstance(category, str) or not category.strip()
                                 or len(category) > 100 or any(ord(c) < 32 for c in category)):
        raise ValueError("INVALID_CATEGORY")
    with database.session() as session:
        tx = session.get(SpendingTransaction, transaction_id)
        if tx is None:
            raise ValueError("TRANSACTION_NOT_FOUND")
        if (event_type in {"purchase", "fee", "interest"} and tx.amount_minor >= 0
                or event_type == "refund" and tx.amount_minor <= 0):
            raise ValueError("INVALID_DIRECTION")
        tx.manual_event_type = event_type
        tx.manual_category = category.strip() if category is not None else None
        if tx.manual_category is None:
            rules = list(session.scalars(select(SpendingRule)))
            tx.category = next((r.category for r in rules if r.merchant_pattern.casefold() in tx.merchant.casefold()), None)
        else:
            tx.category = tx.manual_category


def monthly_details(database, year: int, month: int) -> dict:
    if not 1 <= month <= 12 or not 1 <= year <= 9998:
        raise ValueError("INVALID_MONTH")
    start, end = date(year, month, 1), date(year + (month == 12), month % 12 + 1, 1)
    with database.session() as session:
        accounts = list(session.scalars(select(FinancialAccount).order_by(FinancialAccount.alias)))
        rows = session.execute(
            select(SpendingTransaction, FinancialAccount)
            .join(FinancialAccount)
            .where(SpendingTransaction.booked_on >= start, SpendingTransaction.booked_on < end)
            .order_by(SpendingTransaction.booked_on.desc(), SpendingTransaction.id)
            .limit(10001)
        ).all()
        if len(rows) > 10000:
            raise ValueError("SPENDING_REPORT_TOO_LARGE")
        from .spending_evidence import evidence_for_month, display_alias
        evidence, labels = evidence_for_month(session, rows, accounts)
        def label(acct):
            return labels.get(acct.id, display_alias(acct.alias))
        result=[]
        for tx,acct in rows:
            match=evidence.get(tx.id)
            inferred=match["event_type"] if match else None
            automatic=inferred if tx.event_type=="unknown" and inferred else tx.event_type
            # A confirmed Amex settlement is not consumption, even if a
            # provider mislabels it as a purchase. Explicit manual choices
            # remain authoritative and are never overwritten.
            if inferred=="card_payment":
                automatic="card_payment"
            event=tx.manual_event_type or automatic
            if ((event in {"purchase","fee","interest"} and tx.amount_minor>=0)
                    or (event=="refund" and tx.amount_minor<=0) or event not in EVENT_TYPES):
                event="unknown"
            result.append({"id":tx.id,"account_id":acct.id,"account":label(acct),"merchant":tx.merchant,
                "date":tx.booked_on.isoformat(),"amount_minor":tx.amount_minor,"currency":tx.currency,
                "event_type":event,"provider_event_type":tx.event_type,"automatic_event_type":automatic,
                "manual_event_type":tx.manual_event_type,"manual_category":tx.manual_category,
                "category":tx.manual_category or tx.category or (match["category"] if match else None),
                "reconciliation":({k:match[k] for k in ("plan","invoice","payment","counterparty")} if match else None)})
        return {"accounts":[{"id":a.id,"alias":label(a),"kind":a.kind,"currency":a.currency} for a in accounts],
                "rows":result}


def monthly_spending(database, year: int, month: int) -> list[dict]:
    return [{key: row[key] for key in ("account", "merchant", "date", "amount_minor", "currency", "event_type", "category")}
            for row in monthly_details(database, year, month)["rows"] if row["event_type"] in EXPENSE_TYPES]
