"""Private upload capabilities, matching memory and bounded extension drafts."""

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base, _new_id, _now
from .types import NonemptyText, UTCDateTime


class SyncState(Base):
    """A small shared write guard, independent of the financial import revision."""

    __tablename__ = "sync_state"
    __table_args__ = (CheckConstraint("id = 1", name="singleton"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    recovery_key_check: Mapped[str | None] = mapped_column(String(64), nullable=True)


class UploadCapability(Base):
    __tablename__ = "upload_capabilities"
    __table_args__ = (
        CheckConstraint("source IN ('seb', 'nordea', 'kivra')", name="source"),
        CheckConstraint("source <> 'kivra' OR view_type = 'invoices'", name="source_view"),
        CheckConstraint("view_type IN ('invoices', 'payments', 'both')", name="view_type"),
        CheckConstraint("view_type = 'invoices' OR source_account_alias IS NOT NULL", name="payment_scope"),
        CheckConstraint("window_uploads >= 0", name="window_uploads"),
    )
    id: Mapped[str] = mapped_column(NonemptyText(36), primary_key=True, default=_new_id)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    actor: Mapped[str] = mapped_column(NonemptyText(100), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    source_user_alias: Mapped[str] = mapped_column(NonemptyText(160), nullable=False)
    source_account_alias: Mapped[str | None] = mapped_column(NonemptyText(160), nullable=True)
    invoice_source_account_alias: Mapped[str | None] = mapped_column(NonemptyText(160), nullable=True)
    view_type: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str | None] = mapped_column(NonemptyText(80), nullable=True)
    recovery_nonce: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recovery_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    replaced_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    window_started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    window_uploads: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class SyncDraft(Base):
    __tablename__ = "sync_drafts"
    __table_args__ = (
        UniqueConstraint("capability_id", "upload_id", name="uq_sync_drafts_capability_upload"),
        CheckConstraint("status IN ('needs_review', 'committed', 'discarded', 'expired')", name="status"),
        CheckConstraint("rows_observed >= 1 AND rows_observed <= 200", name="rows_observed"),
    )
    id: Mapped[str] = mapped_column(NonemptyText(36), primary_key=True, default=_new_id)
    capability_id: Mapped[str] = mapped_column(ForeignKey("upload_capabilities.id", ondelete="RESTRICT"), nullable=False, index=True)
    upload_id: Mapped[str] = mapped_column(String(36), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="needs_review")
    observation: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    rows_observed: Mapped[int] = mapped_column(Integer, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)
    preview_id: Mapped[str | None] = mapped_column(ForeignKey("import_previews.id", ondelete="SET NULL"), nullable=True)
    receipt_id: Mapped[str | None] = mapped_column(ForeignKey("import_receipts.id", ondelete="RESTRICT"), nullable=True)
    summary: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    review_reasons: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    resolved_view_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resolved_source_account_alias: Mapped[str | None] = mapped_column(NonemptyText(160), nullable=True)


class SyncMatch(Base):
    """Private heuristic identity, not a bank-issued invoice identifier.

    Equal sibling rows occupy separate occurrences. Scope excludes the upload
    key so a replacement key can recognise the same source observations.
    """

    __tablename__ = "sync_matches"
    __table_args__ = (CheckConstraint("occurrence >= 1", name="occurrence"),)
    scope_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    occurrence: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_id: Mapped[str] = mapped_column(ForeignKey("current_records.record_id", ondelete="RESTRICT"), nullable=False, index=True)
    identity: Mapped[dict] = mapped_column(JSON, nullable=False)
    observation_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
