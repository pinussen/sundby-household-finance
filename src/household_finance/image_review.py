"""Explicitly reviewed screenshots reuse the existing atomic import contract.

Images and OCR output never enter this module or the database. A scoped image
digest identifies exact retries; a person chooses every new or existing record.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, ValidationError
from sqlalchemy import select

from .import_models import CurrentRecord, ImportPreview, ImportReceipt
from .import_schema import (
    MAX_IMPORT_BYTES, ImportError, Timestamp, _check_json_strings, _unique_object,
    canonical_json,
)
from .import_service import commit_import, preview_import, record_identity
from .models import Account
from .sync_relations import mailbox_alias_ids, mailbox_counterpart


PARSER_VERSION = "image-review-v1"
LOCAL_ID_PREFIX = "local-image-v1:"


@dataclass(frozen=True)
class ReviewProfile:
    """Evidence labels vary; identity, matching and import rules stay shared."""

    parser_version: str
    local_id_prefix: str
    assumption: str
    coverage_reason: str
    warning: str
    max_records: int = 50
    allow_mailbox_links: bool = False


IMAGE_PROFILE = ReviewProfile(
    PARSER_VERSION, LOCAL_ID_PREFIX,
    "User-reviewed screenshot; this local ID is not a bank-issued identifier.",
    "User-reviewed screenshot; other rows may be missing.", "PARTIAL_SCREENSHOT",
)
VIEW_TYPES = {
    "invoices": "invoice", "payments": "payment", "direct_debits": "direct_debit",
    "booked_transactions": "booked_transaction", "balances": "balance",
}
_COMMON_FIELDS = {
    "record_type", "counterparty", "reference", "amount_minor", "currency",
    "status_original", "invoice_due_date", "bank_payment_date", "expected_debit_date",
    "bank_debit_at", "funds_required_by",
}
_TYPE_FIELDS = {
    "invoice": {"invoice_state", "payment_state"},
    "payment": {"direction", "payment_state"},
    "direct_debit": {"direction", "payment_state", "period"},
    "booked_transaction": {"direction", "payment_state", "booked_date", "effective_at"},
    "balance": {"balance_type", "effective_at", "reservations_included"},
}
_CANDIDATE_FIELDS = _COMMON_FIELDS | {
    "source_record_id", "source_user_alias", "source", "observed_at",
    "invoice_state", "payment_state", "direction", "period", "balance_type",
    "booked_date", "effective_at", "reservations_included", "needs_review",
    "linked_invoice_id", "linked_payment_id",
}
_ID = Annotated[str, StringConstraints(min_length=1, max_length=160)]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class _Line(_StrictModel):
    client_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,80}$")]
    decision: Literal["new", "existing"]
    existing_record_id: _ID | None = None
    linked_invoice_id: _ID | None = None
    linked_payment_id: _ID | None = None
    record: dict


class _Review(_StrictModel):
    observed_at: Timestamp
    observation_confirmed: StrictBool
    review_confirmed: StrictBool
    confirm_account_mapping: StrictBool
    records: list[_Line] = Field(min_length=1, max_length=200)


def _identifier(value, *, maximum=160):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or "\x00" in value:
        raise ImportError("IMAGE_CONTEXT_INVALID")
    return value


def _instant(value):
    try:
        if not isinstance(value, str) or "T" not in value:
            raise ValueError
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError
        return result.astimezone(UTC)
    except (ValueError, TypeError):
        raise ImportError("IMAGE_CONTEXT_INVALID") from None


def image_batch_id(image_digest, bank, source_user_alias, account_id):
    """A private content digest is scoped to the selected source and local plan."""
    if not isinstance(bank, str) or bank not in {"seb", "nordea"}:
        raise ImportError("IMAGE_BANK_UNSUPPORTED")
    if not isinstance(image_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", image_digest):
        raise ImportError("IMAGE_CONTEXT_INVALID")
    key = [bank, _identifier(source_user_alias), _identifier(account_id, maximum=36), image_digest]
    return "image-v1-" + sha256(canonical_json(key).encode()).hexdigest()


def _context(job, actor=None):
    if not isinstance(job, dict):
        raise ImportError("IMAGE_JOB_NOT_FOUND")
    if actor is not None and job.get("actor") != actor:
        raise ImportError("IMAGE_JOB_NOT_FOUND")
    try:
        if job["view_type"] not in VIEW_TYPES:
            raise ImportError("IMAGE_VIEW_UNSUPPORTED")
        _identifier(job["id"], maximum=80)
        _identifier(job["actor"], maximum=100)
        batch_id = image_batch_id(job["image_digest"], job["bank"],
                                  job["source_user_alias"], job["account_id"])
        captured_at = _instant(job["captured_at"])
        if _instant(job["expires_at"]) <= datetime.now(UTC):
            raise ImportError("IMAGE_JOB_EXPIRED")
        alias = job.get("source_account_alias")
        if alias is not None:
            _identifier(alias)
        return batch_id, captured_at
    except KeyError:
        raise ImportError("IMAGE_CONTEXT_INVALID") from None


def _receipt_result(receipt):
    return {
        "receipt_id": receipt.id, "source": receipt.source, "batch_id": receipt.batch_id,
        "account_id": receipt.account_id, "revision": receipt.revision,
        "counts": deepcopy(receipt.counts), "replayed": True,
    }


def image_receipt(database, bank, source_user_alias, account_id, image_digest):
    """Recognise an exact prior image without extending its observation time."""
    batch_id = image_batch_id(image_digest, bank, source_user_alias, account_id)
    with database.session() as session:
        receipt = session.scalar(select(ImportReceipt).where(
            ImportReceipt.source == bank, ImportReceipt.batch_id == batch_id,
            ImportReceipt.account_id == account_id,
        ))
        return _receipt_result(receipt) if receipt is not None else None


def _belongs(row, job, record_type, *, invoice_owner=True):
    return (
        row is not None and row.account_id == job["account_id"]
        and row.record_type == record_type and row.data.get("source") == job["bank"]
        and isinstance(row.data.get("source_record_id"), str)
        and bool(row.data["source_record_id"].strip())
        and (record_type != "invoice" or not invoice_owner
             or row.data.get("source_user_alias") == job["source_user_alias"])
    )


def candidates(database, job, record_type):
    """Return possible matches for a person's explicit choice, never auto-merge."""
    _context(job)
    with database.session() as session:
        return _candidates_in_session(session, job, record_type)


def _mailbox_counterpart(row, job, record_type, alias_ids=()):
    return mailbox_counterpart(row, account_id=job["account_id"], source=job["bank"],
                               source_user_alias=job["source_user_alias"], record_type=record_type,
                               alias_ids=alias_ids)


def _reverse_payment_candidate(row, job):
    return bool(row is not None and row.data.get("source_user_alias") == job["source_user_alias"]
                and row.data.get("data_classification") == "private"
                and row.data.get("direction") == "out"
                and (_belongs(row, job, "payment") or _mailbox_counterpart(row, job, "payment")))


def _candidates_in_session(session, job, record_type, *, maximum=100, allow_mailbox_links=False):
    """Select the same scoped candidates for screenshot and extension reviews."""
    if record_type not in _TYPE_FIELDS:
        raise ImportError("IMAGE_VIEW_UNSUPPORTED")
    result = []
    if session.get(Account, job["account_id"]) is None:
        raise ImportError("ACCOUNT_NOT_FOUND")
    mailbox_ids = mailbox_alias_ids(session, job["account_id"]) if allow_mailbox_links else set()
    rows = session.scalars(select(CurrentRecord).where(
        CurrentRecord.account_id == job["account_id"],
        CurrentRecord.record_type == record_type,
    ).order_by(CurrentRecord.observed_at.desc(), CurrentRecord.record_id))
    for row in rows:
        allowed = _belongs(row, job, record_type)
        if allow_mailbox_links:
            allowed = allowed or _mailbox_counterpart(row, job, record_type, mailbox_ids)
            if job["view_type"] == "invoices" and record_type == "payment":
                allowed = _reverse_payment_candidate(row, job)
        if not allowed:
            continue
        item = {key: deepcopy(value) for key, value in row.data.items() if key in _CANDIDATE_FIELDS}
        item["id"] = row.record_id
        item["needs_review"] = row.conflicted or row.data.get("needs_review", False)
        result.append(item)
        if len(result) == maximum:
            break
    return result


def _amount(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 21 or not re.fullmatch(r"-?(0|[1-9][0-9]*)", value):
        raise ImportError("INVALID_AMOUNT")
    return int(value)


def _review(payload, *, max_records=50):
    try:
        if isinstance(payload, bytes):
            if len(payload) > MAX_IMPORT_BYTES:
                raise ImportError("IMPORT_TOO_LARGE")
            payload = payload.decode("utf-8")
        if isinstance(payload, str):
            if len(payload.encode("utf-8")) > MAX_IMPORT_BYTES:
                raise ImportError("IMPORT_TOO_LARGE")
            payload = json.loads(
                payload, object_pairs_hook=_unique_object,
                parse_constant=lambda _: (_ for _ in ()).throw(ImportError("INVALID_JSON")),
            )
        if not isinstance(payload, dict):
            raise ImportError("IMAGE_REVIEW_INVALID")
        _check_json_strings(payload)
        if len(canonical_json(payload).encode("utf-8")) > MAX_IMPORT_BYTES:
            raise ImportError("IMPORT_TOO_LARGE")
        reviewed = _Review.model_validate(payload)
        if len(reviewed.records) > max_records:
            raise ImportError("IMAGE_REVIEW_INVALID")
    except ImportError:
        raise
    except ValidationError:
        raise ImportError("IMAGE_REVIEW_INVALID") from None
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ImportError("INVALID_JSON") from None
    if not all((reviewed.observation_confirmed, reviewed.review_confirmed,
                reviewed.confirm_account_mapping)):
        raise ImportError("IMAGE_REVIEW_REQUIRED")
    return reviewed


def preview_image_review(database, job, payload, actor):
    """Turn corrected fields and explicit identities into a normal saved preview."""
    batch_id, captured_at = _context(job, actor)
    with database.session() as session:
        batch = _build_reviewed_batch(
            session, job, payload, batch_id=batch_id, captured_at=captured_at,
            profile=IMAGE_PROFILE,
        )
    return preview_import(database, batch, job["account_id"], actor, confirm_account_mapping=True)


def _build_reviewed_batch(session, job, payload, *, batch_id, captured_at, profile,
                          identity_aliases=None, reverse_links=None):
    """Shared explicit identities, links and corrected fields for bank-UI evidence."""
    reviewed = _review(payload, max_records=profile.max_records)
    if reviewed.observed_at > captured_at:
        raise ImportError("IMAGE_OBSERVATION_AFTER_CAPTURE")
    kind = VIEW_TYPES[job["view_type"]]
    if kind != "invoice" and job.get("source_account_alias") is None:
        raise ImportError("IMAGE_SOURCE_ACCOUNT_REQUIRED")
    if len({line.client_id for line in reviewed.records}) != len(reviewed.records):
        raise ImportError("IMAGE_DUPLICATE_RECORD")
    records, used_ids, aliased_targets = [], set(), set()
    if session.get(Account, job["account_id"]) is None:
        raise ImportError("ACCOUNT_NOT_FOUND")
    mailbox_ids = mailbox_alias_ids(session, job["account_id"]) if profile.allow_mailbox_links else set()
    for line in reviewed.records:
        value = deepcopy(line.record)
        if value.get("record_type") != kind:
            raise ImportError("IMAGE_RECORD_TYPE_MISMATCH")
        if value.keys() - (_COMMON_FIELDS | _TYPE_FIELDS[kind]):
            raise ImportError("IMAGE_REVIEW_FIELD_FORBIDDEN")
        if "currency" not in value:
            raise ImportError("IMAGE_REVIEW_INVALID")
        value["amount_minor"] = _amount(value.get("amount_minor"))
        if profile.allow_mailbox_links and kind == "invoice" and job["bank"] in {"kivra", "nordea"}:
            if value.get("payment_state", "unknown") != "unknown":
                raise ImportError("IMAGE_STATUS_EVIDENCE")
        if kind == "invoice" and line.linked_payment_id is not None:
            if not profile.allow_mailbox_links or reverse_links is None:
                raise ImportError("IMAGE_LINK_INVALID")
            payment = session.get(CurrentRecord, line.linked_payment_id)
            if (not _reverse_payment_candidate(payment, job) or payment.conflicted
                    or value["amount_minor"] is None or value["amount_minor"] <= 0
                    or payment.data.get("amount_minor") != value["amount_minor"]
                    or payment.data.get("currency") != value["currency"]):
                raise ImportError("IMAGE_LINK_INVALID")
            reverse_links[line.client_id] = payment.record_id
        identity_alias = False
        if line.decision == "existing":
            previous = session.get(CurrentRecord, line.existing_record_id) if line.existing_record_id else None
            if not _belongs(previous, job, kind):
                if (not profile.allow_mailbox_links or kind != "invoice" or identity_aliases is None
                        or not _mailbox_counterpart(previous, job, kind, mailbox_ids) or previous.conflicted
                        or previous.data.get("amount_minor") != value["amount_minor"]
                        or previous.data.get("currency") != value["currency"]
                        or previous.record_id in aliased_targets):
                    raise ImportError("IMAGE_MATCH_INVALID")
                identity_aliases[line.client_id] = previous.record_id
                aliased_targets.add(previous.record_id)
                identity_alias = True
            source_id = previous.data["source_record_id"]
        else:
            if line.existing_record_id is not None:
                raise ImportError("IMAGE_MATCH_INVALID")
            source_id = profile.local_id_prefix + sha256(canonical_json([batch_id, line.client_id]).encode()).hexdigest()
        if source_id in used_ids:
            raise ImportError("IMAGE_DUPLICATE_RECORD")
        used_ids.add(source_id)
        value.update(source_record_id=source_id, observed_at=reviewed.observed_at.isoformat(),
                     evidence_kind="issuer_document" if job["bank"] == "kivra" else "bank_ui")
        if source_id.startswith(profile.local_id_prefix):
            value["assumptions"] = [profile.assumption]
        if kind == "invoice":
            value.setdefault("invoice_state", "unknown")
            value.setdefault("payment_state", "unknown")
        elif kind in {"payment", "direct_debit"}:
            value.setdefault("payment_state", "unknown")
        elif kind == "balance":
            value.setdefault("balance_type", "unknown")
        for target_kind, target_id, allowed in (
            ("invoice", line.linked_invoice_id, kind in {"payment", "booked_transaction"}),
            ("payment", line.linked_payment_id, kind in {"booked_transaction", "direct_debit"}),
        ):
            if target_id is None:
                continue
            if target_kind == "payment" and kind == "invoice" and profile.allow_mailbox_links:
                # The extension commits the reverse relationship atomically
                # after the invoice exists, without refreshing bank evidence.
                continue
            if not allowed:
                raise ImportError("IMAGE_LINK_INVALID")
            target = session.get(CurrentRecord, target_id)
            same_source = _belongs(target, job, target_kind, invoice_owner=False)
            foreign_invoice = (profile.allow_mailbox_links and target_kind == "invoice"
                               and _mailbox_counterpart(target, job, target_kind, mailbox_ids))
            if not (same_source or foreign_invoice):
                raise ImportError("IMAGE_LINK_INVALID")
            if foreign_invoice:
                if (target.conflicted or value["amount_minor"] is None or value["amount_minor"] <= 0
                        or value["amount_minor"] != target.data.get("amount_minor")
                        or value["currency"] != target.data.get("currency")):
                    raise ImportError("IMAGE_LINK_INVALID")
                current_id = record_identity(job["bank"], job["source_user_alias"], job["account_id"], kind, source_id)
                if any(item.record_id != current_id and item.data.get("linked_invoice_id") == target.record_id
                       and item.data.get("payment_state") not in {"cancelled", "failed"}
                       for item in session.scalars(select(CurrentRecord).where(
                           CurrentRecord.account_id == job["account_id"], CurrentRecord.record_type == "payment"))):
                    raise ImportError("IMAGE_LINK_INVALID")
            value["linked_" + target_kind] = {
                "source_record_id": target.data["source_record_id"],
                "source": target.data["source"],
                "source_user_alias": target.data["source_user_alias"],
            }
            value["match_state"] = "linked"
        if not identity_alias:
            records.append(value)
    batch = {
        "schema_version": "1", "batch_id": batch_id, "source": job["bank"],
        "source_user_alias": job["source_user_alias"], "captured_at": captured_at.isoformat(),
        "parser_version": profile.parser_version, "data_classification": "private",
        "collections": [{
            "view_type": job["view_type"], "observed_at": reviewed.observed_at.isoformat(),
            "scope": {"source_account_alias": job.get("source_account_alias")},
            "coverage": {"state": "partial", "rows_observed": len(records), "displayed_total": None,
                         "pagination_state": "unknown", "reason": profile.coverage_reason},
            "records": records, "warnings": [profile.warning],
        }],
    }
    return batch


def _image_preview(preview, actor):
    if preview is None or preview.actor != actor:
        raise ImportError("PREVIEW_NOT_FOUND")
    batch = preview.payload
    if (
        batch.get("source") not in {"seb", "nordea"}
        or batch.get("parser_version") != PARSER_VERSION
        or batch.get("data_classification") != "private"
        or not re.fullmatch(r"image-v1-[0-9a-f]{64}", batch.get("batch_id", ""))
    ):
        raise ImportError("IMAGE_PREVIEW_MISMATCH")
    return batch


def commit_image_review(database, job_or_none, preview_id, actor):
    """Commit only the last job-bound preview; deleted jobs permit receipt replay."""
    if not isinstance(preview_id, str) or len(preview_id) != 36:
        raise ImportError("PREVIEW_NOT_FOUND")
    job = job_or_none
    if job is not None:
        batch_id, _ = _context(job, actor)
        if job.get("preview_id") != preview_id:
            raise ImportError("IMAGE_PREVIEW_MISMATCH")
    with database.session() as session:
        preview = session.get(ImportPreview, preview_id)
        batch = _image_preview(preview, actor)
        if job is not None and (
            batch["batch_id"] != batch_id or preview.account_id != job["account_id"]
            or batch["source"] != job["bank"]
            or batch["source_user_alias"] != job["source_user_alias"]
        ):
            raise ImportError("IMAGE_PREVIEW_MISMATCH")
        if job is None:
            receipt = session.scalar(select(ImportReceipt).where(
                ImportReceipt.source == batch["source"], ImportReceipt.batch_id == batch["batch_id"],
            ))
            if receipt is None:
                raise ImportError("IMAGE_JOB_EXPIRED")
            if (
                receipt.payload_hash != preview.payload_hash or receipt.account_id != preview.account_id
                or sha256(canonical_json(batch).encode()).hexdigest() != preview.payload_hash
            ):
                raise ImportError("BATCH_CONFLICT")
            return _receipt_result(receipt)
    return commit_import(database, preview_id, actor)
