"""Versioned imported observations; all rows are private installation data."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base, _new_id, _now
from .types import UTCDateTime


class ImportRevision(Base):
    __tablename__ = "import_revision"
    __table_args__ = (CheckConstraint("id = 1", name="singleton"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False)


class ImportPreview(Base):
    __tablename__ = "import_previews"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    actor: Mapped[str] = mapped_column(String(100), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    plan: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


class ImportReceipt(Base):
    __tablename__ = "import_receipts"
    __table_args__ = (UniqueConstraint("source", "batch_id", name="uq_import_receipts_source_batch"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    actor: Mapped[str] = mapped_column(String(100), nullable=False)
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    counts: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_now)


class CurrentRecord(Base):
    __tablename__ = "current_records"
    record_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False, index=True)
    record_type: Mapped[str] = mapped_column(String(32), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    conflicted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class RecordObservation(Base):
    __tablename__ = "record_observations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    record_id: Mapped[str] = mapped_column(ForeignKey("current_records.record_id", ondelete="RESTRICT"), nullable=False, index=True)
    receipt_id: Mapped[str] = mapped_column(ForeignKey("import_receipts.id", ondelete="RESTRICT"), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)


class CollectionObservation(Base):
    __tablename__ = "collection_observations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    receipt_id: Mapped[str] = mapped_column(ForeignKey("import_receipts.id", ondelete="RESTRICT"), nullable=False)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False, index=True)
    scope_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)


class PlanTransfer(Base):
    """Audit of a reviewed source relocation; receipt/observation payloads stay original."""
    __tablename__ = "plan_transfers"
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=_new_id)
    source_plan_id: Mapped[str] = mapped_column(ForeignKey("accounts.id",ondelete="RESTRICT"),nullable=False,index=True)
    target_plan_id: Mapped[str] = mapped_column(ForeignKey("accounts.id",ondelete="RESTRICT"),nullable=False,index=True)
    source: Mapped[str] = mapped_column(String(64),nullable=False)
    actor: Mapped[str] = mapped_column(String(100),nullable=False)
    revision: Mapped[int] = mapped_column(BigInteger,nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(),nullable=False,default=_now)
    detail: Mapped[dict] = mapped_column(JSON,nullable=False)
