"""Scoped automatic browser imports with review only for ambiguous rows.

Scope is set during personal pairing, never by an uploaded bank observation.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import re
import secrets
from uuid import uuid4

from sqlalchemy import func, select, update

from .image_review import ReviewProfile, _build_reviewed_batch, _candidates_in_session, _review
from .import_models import ImportPreview, ImportReceipt
from .import_schema import ImportError, canonical_json
from .import_service import _commit_in_session, _preview_in_session, _receipt_result
from .models import Account
from .sync_auto import AUTO_PARSER_VERSION, COUNTS, automatically_import, remember_review
from .sync_models import SyncDraft, SyncState, UploadCapability
from .sync_schema import (
    MAX_SYNC_BYTES, MAX_SYNC_ROWS, UPCOMING_PROVENANCE, UPCOMING_REASON, UPCOMING_SCOPE,
    CapabilityInput, SyncError, UploadInput, parse_input,
)


SYNC_PARSER_VERSION = "extension-review-v1"
CAPABILITY_LIFETIME = timedelta(days=90)
DRAFT_LIFETIME = timedelta(days=7)
MAX_ACTIVE_CAPABILITIES = 5
MAX_PENDING_DRAFTS = 20
MAX_RETAINED_CAPABILITIES = 25
MAX_RETAINED_DRAFTS = 1000
UPLOAD_WINDOW = timedelta(minutes=1)
MAX_UPLOADS_PER_WINDOW = 30
TOKEN_PATTERN = r"hf_sync_[A-Za-z0-9_-]{43}"
SYNC_PROFILE = ReviewProfile(
    SYNC_PARSER_VERSION, "local-extension-v1:",
    "User-reviewed browser observation; this local ID is not a bank-issued identifier.",
    "User-reviewed browser observation; other rows may be missing.",
    "PARTIAL_EXTENSION_OBSERVATION", MAX_SYNC_ROWS,
)


def _now():
    return datetime.now(UTC)


def _actor(actor):
    if not isinstance(actor, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", actor):
        raise SyncError("SYNC_INVALID_ACTOR")


def _lock(session):
    # Taking a write lock before any reads avoids SQLite read/write upgrades;
    # PostgreSQL locks the same singleton row. The financial revision is separate.
    changed = session.execute(update(SyncState).where(SyncState.id == 1).values(
        revision=SyncState.revision + 1,
    ))
    if changed.rowcount != 1:
        raise SyncError("SYNC_SCHEMA_NOT_READY", 503)


def _public_capability(capability):
    return {
        "id": capability.id, "account_id": capability.account_id,
        "source": capability.source, "source_user_alias": capability.source_user_alias,
        "source_account_alias": capability.source_account_alias,
        "view_type": capability.view_type,
        "created_at": capability.created_at.isoformat(),
        "expires_at": capability.expires_at.isoformat(),
        "revoked_at": capability.revoked_at.isoformat() if capability.revoked_at else None,
    }


def _forget_preview(session, draft):
    if draft.preview_id is None:
        return
    preview = session.get(ImportPreview, draft.preview_id)
    draft.preview_id = None
    session.flush()
    if preview is not None and preview.payload.get("parser_version") == SYNC_PARSER_VERSION:
        session.delete(preview)


def _purge(session, now):
    count = 0
    expired = session.scalars(select(SyncDraft).where(
        SyncDraft.status == "needs_review", SyncDraft.expires_at <= now,
    )).all()
    for draft in expired:
        _forget_preview(session, draft)
        draft.observation = None
        draft.status = "expired"
        count += 1
    session.flush()
    # Idempotency tombstones outlive usable tokens. Once the token has expired
    # and its final draft has expired, there is no valid upload that can replay it.
    old_capabilities = session.scalars(select(UploadCapability).where(
        UploadCapability.expires_at <= now - DRAFT_LIFETIME,
    )).all()
    for capability in old_capabilities:
        drafts = session.scalars(select(SyncDraft).where(
            SyncDraft.capability_id == capability.id,
        )).all()
        for draft in drafts:
            _forget_preview(session, draft)
            session.delete(draft)
        session.flush()
        session.delete(capability)
    # Revocation of a never-used key need not consume history capacity.
    unused_revoked = session.scalars(select(UploadCapability).where(
        UploadCapability.revoked_at.is_not(None),
        ~select(SyncDraft.id).where(SyncDraft.capability_id == UploadCapability.id).exists(),
    )).all()
    for capability in unused_revoked:
        session.delete(capability)
    session.flush()
    return count


def purge_expired(database):
    """Erase expired observation payloads and eventually bounded replay history."""
    with database.session() as session:
        _lock(session)
        return _purge(session, _now())


def issue_capability(database, payload, actor):
    """Return a random upload-only secret once; retain only its SHA-256 hash."""
    _actor(actor)
    context = parse_input(payload, CapabilityInput, maximum=8192)
    now = _now()
    token = "hf_sync_" + secrets.token_urlsafe(32)
    with database.session() as session:
        _lock(session)
        _purge(session, now)
        if session.get(Account, context.account_id) is None:
            raise SyncError("ACCOUNT_NOT_FOUND", 404)
        active = session.scalar(select(func.count()).select_from(UploadCapability).where(
            UploadCapability.actor == actor, UploadCapability.revoked_at.is_(None),
            UploadCapability.expires_at > now,
        ))
        total = session.scalar(select(func.count()).select_from(UploadCapability).where(
            UploadCapability.actor == actor,
        ))
        if active >= MAX_ACTIVE_CAPABILITIES:
            raise SyncError("SYNC_CAPABILITY_LIMIT", 429)
        if total >= MAX_RETAINED_CAPABILITIES:
            raise SyncError("SYNC_HISTORY_LIMIT", 429)
        capability = UploadCapability(
            id=str(uuid4()), token_hash=sha256(token.encode()).hexdigest(), actor=actor,
            **context.model_dump(), created_at=now, expires_at=now + CAPABILITY_LIFETIME,
            window_started_at=now, window_uploads=0,
        )
        session.add(capability)
        return {"capability": _public_capability(capability), "token": token}


def list_capabilities(database, actor):
    _actor(actor)
    with database.session() as session:
        return [_public_capability(row) for row in session.scalars(
            select(UploadCapability).where(UploadCapability.actor == actor)
            .order_by(UploadCapability.created_at.desc(), UploadCapability.id)
        )]


def revoke_capability(database, capability_id, actor):
    """Stop future uploads; the owner's existing draft remains reviewable."""
    _actor(actor)
    with database.session() as session:
        _lock(session)
        row = session.scalar(select(UploadCapability).where(
            UploadCapability.id == capability_id, UploadCapability.actor == actor,
        ))
        if row is None:
            raise SyncError("SYNC_CAPABILITY_NOT_FOUND", 404)
        if row.revoked_at is None:
            row.revoked_at = _now()
        return {"ok": True}


def _authenticated_capability(session, token, now):
    if not isinstance(token, str) or not re.fullmatch(TOKEN_PATTERN, token):
        raise SyncError("SYNC_AUTH_REQUIRED", 401)
    capability = session.scalar(select(UploadCapability).where(
        UploadCapability.token_hash == sha256(token.encode()).hexdigest(),
    ))
    if capability is None or capability.revoked_at is not None or capability.expires_at <= now:
        raise SyncError("SYNC_AUTH_REQUIRED", 401)
    return capability


def _consume_rate(capability, now):
    if now >= capability.window_started_at + UPLOAD_WINDOW:
        capability.window_started_at, capability.window_uploads = now, 0
    if capability.window_uploads >= MAX_UPLOADS_PER_WINDOW:
        raise SyncError("SYNC_TRY_LATER", 429)
    capability.window_uploads += 1


def _summary(draft):
    if draft.summary is None:
        return {"new": 0, "updated": 0, "unchanged": 0 if draft.status == "needs_review" else draft.rows_observed,
                "needs_review": draft.rows_observed if draft.status == "needs_review" else 0}
    return {key: draft.summary[key] for key in COUNTS}


def _upload_reply(draft, *, replayed):
    result = {"draft_id": draft.id, "status": draft.status, "replayed": replayed}
    # Edge 0.2 validates the original three-key receipt exactly.
    if draft.summary is not None and draft.summary.get("reply_version") == 2:
        result["summary"] = _summary(draft)
    return result


def receive_observation(database, token, payload):
    """Import recognised rows atomically; save only unresolved rows for review."""
    if not isinstance(token, str) or not re.fullmatch(TOKEN_PATTERN, token):
        raise SyncError("SYNC_AUTH_REQUIRED", 401)
    now = _now()
    failure, result = None, None
    with database.session() as session:
        _lock(session)
        capability = _authenticated_capability(session, token, now)
        _consume_rate(capability, now)
        _purge(session, now)
        try:
            # A rejected import rolls back its financial writes and matching
            # memory, while the outer transaction still consumes the rate slot.
            with session.begin_nested():
                parsed = parse_input(payload, UploadInput)
                observation = parsed.observation.model_dump(mode="json", exclude_unset=True)
                if observation.get("evidence_scope") == UPCOMING_SCOPE and (
                    capability.view_type != "payments" or capability.source_account_alias is None
                ):
                    raise SyncError("SYNC_VIEW_MISMATCH")
                observed_at = datetime.fromisoformat(observation["observed_at"].replace("Z", "+00:00"))
                if observed_at > now + timedelta(minutes=5):
                    raise SyncError("SYNC_OBSERVATION_IN_FUTURE")
                digest = sha256(canonical_json(observation).encode()).hexdigest()
                previous = session.scalar(select(SyncDraft).where(
                    SyncDraft.capability_id == capability.id, SyncDraft.upload_id == parsed.upload_id,
                ))
                if previous is not None:
                    if previous.payload_hash != digest:
                        raise SyncError("SYNC_UPLOAD_CONFLICT", 409)
                    result = _upload_reply(previous, replayed=True)
                else:
                    actor_drafts = select(func.count()).select_from(SyncDraft).join(
                        UploadCapability, SyncDraft.capability_id == UploadCapability.id,
                    ).where(UploadCapability.actor == capability.actor)
                    if session.scalar(actor_drafts) >= MAX_RETAINED_DRAFTS:
                        raise SyncError("SYNC_HISTORY_LIMIT", 429)
                    draft = SyncDraft(
                        id=str(uuid4()), capability_id=capability.id, upload_id=parsed.upload_id,
                        payload_hash=digest, status="needs_review", observation=observation,
                        rows_observed=len(observation["records"]), observed_at=observed_at,
                        received_at=now, expires_at=now + DRAFT_LIFETIME,
                    )
                    session.add(draft)
                    automatically_import(session, capability, draft)
                    pending = session.scalar(actor_drafts.where(SyncDraft.status == "needs_review"))
                    if pending > MAX_PENDING_DRAFTS:
                        raise SyncError("SYNC_DRAFT_LIMIT", 429)
                    result = _upload_reply(draft, replayed=False)
        except ImportError as error:
            failure = _review_error(error)
        except SyncError as error:
            failure = error
    if failure is not None:
        raise failure from None
    return result


def _owned_draft(session, draft_id, actor):
    result = session.execute(select(SyncDraft, UploadCapability).join(
        UploadCapability, SyncDraft.capability_id == UploadCapability.id,
    ).where(SyncDraft.id == draft_id, UploadCapability.actor == actor)).one_or_none()
    if result is None:
        raise SyncError("SYNC_DRAFT_NOT_FOUND", 404)
    return result


def _active_draft(draft, now):
    if draft.status == "needs_review" and draft.expires_at <= now or draft.status == "expired":
        raise SyncError("SYNC_DRAFT_EXPIRED", 409)
    if draft.status != "needs_review" or draft.observation is None:
        raise SyncError("SYNC_DRAFT_CLOSED", 409)


def _draft_summary(draft, capability):
    return {
        "id": draft.id, "bank": capability.source, "account_id": capability.account_id,
        "source_user_alias": capability.source_user_alias,
        "source_account_alias": capability.source_account_alias,
        "view_type": capability.view_type, "captured_at": draft.observed_at.isoformat(),
        "observed_at": draft.observed_at.isoformat(), "received_at": draft.received_at.isoformat(),
        "expires_at": draft.expires_at.isoformat(), "status": draft.status,
        "rows_observed": draft.rows_observed, "preview_id": draft.preview_id,
        "summary": _summary(draft),
        "review_reasons": {key: value for key, value in (draft.review_reasons or {}).items() if not key.startswith("_")},
    }


def list_drafts(database, actor, account_id=None):
    """List only the owner's live review queue, never another user's inbox."""
    _actor(actor)
    query = select(SyncDraft, UploadCapability).join(
        UploadCapability, SyncDraft.capability_id == UploadCapability.id,
    ).where(UploadCapability.actor == actor, SyncDraft.status == "needs_review",
            SyncDraft.expires_at > _now())
    if account_id is not None:
        query = query.where(UploadCapability.account_id == account_id)
    with database.session() as session:
        return [_draft_summary(draft, capability) for draft, capability in session.execute(
            query.order_by(SyncDraft.received_at.desc(), SyncDraft.id),
        )]


def get_draft(database, draft_id, actor):
    _actor(actor)
    with database.session() as session:
        draft, capability = _owned_draft(session, draft_id, actor)
        _active_draft(draft, _now())
        return {**_draft_summary(draft, capability), "observation": deepcopy(draft.observation),
                "currency": session.get(Account, capability.account_id).currency}


def _review_error(error):
    code = error.code
    if code.startswith("IMAGE_"):
        code = "SYNC_" + code[6:]
    return SyncError(code, 409 if any(term in code for term in ("CONFLICT", "STALE", "EXPIRED")) else 400)


def draft_candidates(database, draft_id, actor, record_type):
    _actor(actor)
    with database.session() as session:
        draft, capability = _owned_draft(session, draft_id, actor)
        _active_draft(draft, _now())
        allowed = {"invoice"} if capability.view_type == "invoices" else {"invoice", "payment"}
        if record_type not in allowed:
            raise SyncError("SYNC_VIEW_UNSUPPORTED")
        try:
            return _candidates_in_session(
                session, _draft_summary(draft, capability), record_type, maximum=MAX_SYNC_ROWS,
            )
        except ImportError as error:
            raise _review_error(error) from None


def _batch_id(draft):
    return "extension-v1-" + sha256(canonical_json([draft.capability_id, draft.upload_id]).encode()).hexdigest()


def preview_draft(database, draft_id, payload, actor):
    """Save the latest explicit review and its normal import preview atomically."""
    _actor(actor)
    failure, result = None, None
    with database.session() as session:
        _lock(session)
        draft, capability = _owned_draft(session, draft_id, actor)
        _active_draft(draft, _now())
        # An attempted changed review invalidates the old commit button even if
        # its replacement fails validation, matching the screenshot workflow.
        _forget_preview(session, draft)
        try:
            reviewed = _review(payload, max_records=MAX_SYNC_ROWS)
            raw_indices = {row["row_index"] for row in draft.observation["records"]}
            line_indices = []
            for line in reviewed.records:
                match = re.fullmatch(r"(?:dom-row-|row-)([1-9][0-9]*)", line.client_id)
                if match is None or int(match[1]) not in raw_indices:
                    raise ImportError("IMAGE_REVIEW_INVALID")
                line_indices.append(int(match[1]))
            if len(set(line_indices)) != len(line_indices):
                raise ImportError("IMAGE_DUPLICATE_RECORD")
            batch = _build_reviewed_batch(
                session, _draft_summary(draft, capability), payload,
                batch_id=_batch_id(draft), captured_at=draft.observed_at, profile=SYNC_PROFILE,
            )
            if draft.observation.get("evidence_scope") == UPCOMING_SCOPE:
                for collection in batch["collections"]:
                    collection["coverage"]["reason"] = UPCOMING_REASON
                    for record in collection["records"]:
                        assumptions = record.setdefault("assumptions", [])
                        if UPCOMING_PROVENANCE not in assumptions:
                            assumptions.append(UPCOMING_PROVENANCE)
            result = _preview_in_session(
                session, batch, capability.account_id, actor, confirm_account_mapping=True,
            )
            session.flush()
            draft.preview_id = result["preview_id"]
            draft.review_reasons = {**(draft.review_reasons or {}), "_review_ids": {
                str(index): record["record_id"]
                for index, record in zip(line_indices, result["records"], strict=True)
            }}
        except ImportError as error:
            failure = _review_error(error)
    if failure is not None:
        raise failure from None
    return result


def commit_draft(database, draft_id, preview_id, actor):
    """Bind draft ownership, latest preview, import and tombstone in one commit."""
    _actor(actor)
    with database.session() as session:
        _lock(session)
        draft, capability = _owned_draft(session, draft_id, actor)
        if not isinstance(preview_id, str) or draft.preview_id != preview_id:
            raise SyncError("SYNC_PREVIEW_MISMATCH", 409)
        if draft.status == "committed":
            receipt = session.get(ImportReceipt, draft.receipt_id)
            if receipt is None or receipt.account_id != capability.account_id or receipt.actor != actor:
                raise SyncError("SYNC_PREVIEW_MISMATCH", 409)
            return _receipt_result(receipt, replayed=True)
        _active_draft(draft, _now())
        preview = session.get(ImportPreview, preview_id)
        if (
            preview is None or preview.actor != actor or preview.account_id != capability.account_id
            or preview.payload.get("parser_version") != SYNC_PARSER_VERSION
            or preview.payload.get("batch_id") != _batch_id(draft)
            or preview.payload.get("source") != capability.source
            or preview.payload.get("source_user_alias") != capability.source_user_alias
        ):
            raise SyncError("SYNC_PREVIEW_MISMATCH", 409)
        try:
            result = _commit_in_session(session, preview_id, actor)
        except ImportError as error:
            raise _review_error(error) from None
        remember_review(session, capability, draft, preview)
        counts = _summary(draft)
        unresolved = counts["needs_review"]
        counts["new"] += result["counts"]["new"]
        counts["updated"] += result["counts"]["updated"]
        counts["unchanged"] += unresolved - result["counts"]["new"] - result["counts"]["updated"]
        counts["needs_review"] = 0
        draft.summary = {**counts, "reply_version": (draft.summary or {}).get("reply_version", 1)}
        draft.status, draft.observation, draft.review_reasons = "committed", None, None
        draft.receipt_id = result["receipt_id"]
        return result


def discard_draft(database, draft_id, actor):
    """Cancel a pending draft; retain only its bounded retry tombstone."""
    _actor(actor)
    with database.session() as session:
        _lock(session)
        draft, _capability = _owned_draft(session, draft_id, actor)
        if draft.status == "committed":
            raise SyncError("SYNC_DRAFT_CLOSED", 409)
        _forget_preview(session, draft)
        if draft.status != "expired":
            draft.status = "discarded"
        draft.observation = None
        return {"ok": True}
