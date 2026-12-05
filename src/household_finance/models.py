"""Initial storage model, not the complete invoice or import implementation."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import CheckConstraint, ForeignKey, MetaData, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from .types import MinorAmount, NonemptyText, UTCDateTime


def _new_id() -> str:
    return str(uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Account(Base):
    """A local account alias; real account mappings belong to private storage."""

    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("currency = 'SEK'", name="currency_sek"),
    )

    id: Mapped[str] = mapped_column(NonemptyText(36), primary_key=True, default=_new_id)
    alias: Mapped[str] = mapped_column(NonemptyText(100), nullable=False, unique=True)
    bank: Mapped[str] = mapped_column(NonemptyText(32), nullable=False, default="manual")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="SEK")
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_now
    )

    balance_snapshots: Mapped[list["BalanceSnapshot"]] = relationship(
        back_populates="account", passive_deletes=True
    )


class PlanArchive(Base):
    """Archive state is separate from the plan's immutable identity and history."""
    __tablename__ = "plan_archives"
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"), primary_key=True)
    archived_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_now)


class BalanceSnapshot(Base):
    """An observed balance, with observation and effective times kept separate."""

    __tablename__ = "balance_snapshots"
    __table_args__ = (
        CheckConstraint("currency = 'SEK'", name="currency_sek"),
        CheckConstraint(
            "balance_type IN ('booked', 'available', 'unknown')",
            name="balance_type",
        ),
    )

    id: Mapped[str] = mapped_column(NonemptyText(36), primary_key=True, default=_new_id)
    account_id: Mapped[str] = mapped_column(
        NonemptyText(36), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False,
        index=True,
    )
    balance_type: Mapped[str] = mapped_column(String(16), nullable=False)
    amount_minor: Mapped[int] = mapped_column(MinorAmount(), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="SEK")
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    effective_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_now
    )

    account: Mapped[Account] = relationship(back_populates="balance_snapshots")
