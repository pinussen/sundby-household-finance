"""Scoped automatic browser imports with review only for ambiguous rows.

Scope is set during personal pairing, never by an uploaded bank observation.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import re
import secrets
from uuid import uuid4

from sqlalchemy import func, or_, select, update

from .image_review import ReviewProfile, _build_reviewed_batch, _candidates_in_session, _review, _reverse_payment_candidate
from .import_models import CurrentRecord, ImportPreview, ImportReceipt, RecordObservation
from .import_schema import ImportError, canonical_json
from .import_service import _commit_in_session, _preview_in_session, _receipt_result
from .models import Account
from .sync_auto import AUTO_PARSER_VERSION, COUNTS, automatically_import, capture_coverage_warnings, remember_review
from .sync_models import SyncDraft, SyncState, UploadCapability
from .sync_keys import RECOVERY_VERSION, derive_token, load_master, master_check
from .sync_schema import (
    MAX_SYNC_BYTES, MAX_SYNC_ROWS, PROVIDER_SCHEMA, UPCOMING_EVIDENCE,
    CapabilityInput, CapabilityReplacement, RevealInput, SyncError, UploadInput, parse_input,
    provider_status_from_label,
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
    "PARTIAL_EXTENSION_OBSERVATION", MAX_SYNC_ROWS, allow_mailbox_links=True,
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
        "invoice_source_account_alias": capability.invoice_source_account_alias,
        "view_type": capability.view_type,
        "name": capability.name,
        "last_used_at": capability.last_used_at.isoformat() if capability.last_used_at else None,
        "recoverable": capability.recovery_version == RECOVERY_VERSION and capability.recovery_nonce is not None,
        "replaced_by_id": capability.replaced_by_id,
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
    old_capabilities = session.scalars(select(UploadCapability).where(or_(
        UploadCapability.expires_at <= now - DRAFT_LIFETIME,
        UploadCapability.revoked_at <= now - DRAFT_LIFETIME,
    ))).all()
    for capability in old_capabilities:
        drafts = session.scalars(select(SyncDraft).where(
            SyncDraft.capability_id == capability.id,
        )).all()
        for draft in drafts:
            _forget_preview(session, draft)
            session.delete(draft)
        session.flush()
        session.delete(capability)
    session.flush()
    return count


def purge_expired(database):
    """Erase expired observation payloads and eventually bounded replay history."""
    with database.session() as session:
        _lock(session)
        return _purge(session, _now())


def _master(session, database, *, creating=False):
    state = session.get(SyncState, 1)
    if state is None:
        raise SyncError("SYNC_SCHEMA_NOT_READY", 503)
    master = load_master(database.runtime_dir, allow_create=creating and state.recovery_key_check is None)
    check = master_check(master)
    if state.recovery_key_check is None:
        if not creating:
            raise SyncError("SYNC_KEY_UNAVAILABLE", 503)
        state.recovery_key_check = check
    elif not secrets.compare_digest(state.recovery_key_check, check):
        raise SyncError("SYNC_KEY_UNAVAILABLE", 503)
    return master


def _new_capability(session, database, context, actor, now):
    from .plan_admin import is_archived
    from .plan_transfer import routed_away
    if is_archived(session,context["account_id"]):
        raise SyncError("PLAN_ARCHIVED",409)
    if routed_away(session,context["account_id"],context["source"]):
        raise SyncError("PLAN_SOURCE_MOVED",409)
    master = _master(session, database, creating=True)
    identifier, nonce = str(uuid4()), secrets.token_hex(32)
    token = derive_token(master, identifier, nonce, RECOVERY_VERSION)
    capability = UploadCapability(
        id=identifier, token_hash=sha256(token.encode()).hexdigest(), actor=actor,
        **context, recovery_nonce=nonce, recovery_version=RECOVERY_VERSION,
        created_at=now, expires_at=now + CAPABILITY_LIFETIME,
        window_started_at=now, window_uploads=0,
    )
    session.add(capability)
    return {"capability": _public_capability(capability), "token": token}


def _capacity(session, actor, now, *, replacing=None):
    active_query = select(func.count()).select_from(UploadCapability).where(
        UploadCapability.actor == actor, UploadCapability.revoked_at.is_(None),
        UploadCapability.expires_at > now,
    )
    if replacing is not None:
        active_query = active_query.where(UploadCapability.id != replacing.id)
    active = session.scalar(active_query)
    total = session.scalar(select(func.count()).select_from(UploadCapability).where(
        UploadCapability.actor == actor,
    ))
    if active >= MAX_ACTIVE_CAPABILITIES:
        raise SyncError("SYNC_CAPABILITY_LIMIT", 429)
    if total >= MAX_RETAINED_CAPABILITIES:
        raise SyncError("SYNC_HISTORY_LIMIT", 429)


def issue_capability(database, payload, actor):
    """Issue a recoverable upload-only key; never store its plaintext token."""
    _actor(actor)
    context = parse_input(payload, CapabilityInput, maximum=8192)
    now = _now()
    with database.session() as session:
        _lock(session)
        _purge(session, now)
        if session.get(Account, context.account_id) is None:
            raise SyncError("ACCOUNT_NOT_FOUND", 404)
        _capacity(session, actor, now)
        return _new_capability(session, database, context.model_dump(), actor, now)


def _owned_capability(session, capability_id, actor):
    row = session.scalar(select(UploadCapability).where(
        UploadCapability.id == capability_id, UploadCapability.actor == actor,
    ))
    if row is None:
        raise SyncError("SYNC_CAPABILITY_NOT_FOUND", 404)
    return row


def reveal_capability(database, capability_id, actor):
    """Return the owner's active key only after verifying its private master."""
    _actor(actor)
    with database.session() as session:
        _lock(session)
        row = _owned_capability(session, capability_id, actor)
        if row.revoked_at is not None or row.expires_at <= _now():
            raise SyncError("SYNC_CAPABILITY_INACTIVE", 409)
        if row.recovery_nonce is None or row.recovery_version is None:
            raise SyncError("SYNC_KEY_NOT_RECOVERABLE", 409)
        master = _master(session, database)
        token = derive_token(master, row.id, row.recovery_nonce, row.recovery_version)
        if not secrets.compare_digest(sha256(token.encode()).hexdigest(), row.token_hash):
            raise SyncError("SYNC_KEY_UNAVAILABLE", 503)
        return {"capability": _public_capability(row), "token": token}


def replace_capability(database, capability_id, payload, actor):
    """Atomically retire one key, preserving its source and supported views."""
    _actor(actor)
    value = parse_input(payload, CapabilityReplacement, maximum=8192)
    now = _now()
    with database.session() as session:
        _lock(session)
        _purge(session, now)
        previous = _owned_capability(session, capability_id, actor)
        if previous.replaced_by_id is not None:
            raise SyncError("SYNC_CAPABILITY_REPLACED", 409)
        alias = previous.source_account_alias
        if "source_account_alias" in value.model_fields_set:
            if (alias is not None or previous.source == "kivra") and value.source_account_alias != alias:
                raise SyncError("SYNC_SCOPE_CHANGE_DENIED")
            alias = value.source_account_alias
        if alias is None and previous.source != "kivra":
            raise SyncError("SYNC_SOURCE_ACCOUNT_REQUIRED")
        context = {
            "account_id": previous.account_id, "source": previous.source,
            "source_user_alias": previous.source_user_alias,
            "view_type": "invoices" if previous.source == "kivra" else "both",
            "source_account_alias": alias,
            "invoice_source_account_alias": None if previous.source == "kivra"
                else previous.source_account_alias if previous.view_type == "invoices"
                else previous.invoice_source_account_alias,
            "name": value.name if "name" in value.model_fields_set else previous.name,
        }
        _capacity(session, actor, now, replacing=previous)
        result = _new_capability(session, database, context, actor, now)
        previous.revoked_at = previous.revoked_at or now
        previous.replaced_by_id = result["capability"]["id"]
        return result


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
        row = _owned_capability(session, capability_id, actor)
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
    from .plan_admin import is_archived
    from .plan_transfer import routed_away
    if is_archived(session,capability.account_id):
        raise SyncError("PLAN_ARCHIVED",409)
    if routed_away(session,capability.account_id,capability.source):
        raise SyncError("PLAN_SOURCE_MOVED",409)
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


@dataclass(frozen=True)
class _EffectiveScope:
    id: str
    actor: str
    account_id: str
    source: str
    source_user_alias: str
    source_account_alias: str | None
    view_type: str


def _scope(capability, view_type, source_account_alias):
    if view_type not in {"invoices", "payments"} or (view_type == "payments" and source_account_alias is None):
        raise SyncError("SYNC_VIEW_MISMATCH")
    return _EffectiveScope(capability.id, capability.actor, capability.account_id,
                           capability.source, capability.source_user_alias, source_account_alias, view_type)


def _observation_scope(capability, observation):
    if observation.get("source") != capability.source:
        raise SyncError("SYNC_SOURCE_MISMATCH")
    if observation.get("schema_version") == PROVIDER_SCHEMA:
        view = observation["view_type"]
        if capability.view_type not in {view, "both"}:
            raise SyncError("SYNC_VIEW_MISMATCH")
        alias = (capability.invoice_source_account_alias
                 if view == "invoices" and capability.view_type == "both"
                 else capability.source_account_alias)
        return _scope(capability, view, alias)
    upcoming = observation.get("evidence_scope") in UPCOMING_EVIDENCE
    if upcoming and capability.view_type not in {"payments", "both"}:
        raise SyncError("SYNC_VIEW_MISMATCH")
    if capability.view_type == "both":
        # Version 3 identifies the upcoming payments view. Versions 1 and 2
        # retain the invoice reading used by the combined extension workflow.
        view = "payments" if upcoming else "invoices"
        alias = capability.source_account_alias if upcoming else capability.invoice_source_account_alias
    else:
        view, alias = capability.view_type, capability.source_account_alias
    return _scope(capability, view, alias)


def _draft_scope(draft, capability):
    if draft.resolved_view_type is None:
        # Old single-view drafts remain understandable after migration. Never
        # guess the type of a combined draft if its resolved context is absent.
        return _scope(capability, capability.view_type, capability.source_account_alias)
    return _scope(capability, draft.resolved_view_type, draft.resolved_source_account_alias)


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
                scope = _observation_scope(capability, observation)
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
                        resolved_view_type=scope.view_type,
                        resolved_source_account_alias=scope.source_account_alias,
                    )
                    session.add(draft)
                    automatically_import(session, scope, draft)
                    pending = session.scalar(actor_drafts.where(SyncDraft.status == "needs_review"))
                    if pending > MAX_PENDING_DRAFTS:
                        raise SyncError("SYNC_DRAFT_LIMIT", 429)
                    result = _upload_reply(draft, replayed=False)
                capability.last_used_at = now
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
    capability = _draft_scope(draft, capability)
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
        allowed = {"invoice", "payment"}
        if record_type not in allowed:
            raise SyncError("SYNC_VIEW_UNSUPPORTED")
        try:
            return _candidates_in_session(
                session, _draft_summary(draft, capability), record_type, maximum=MAX_SYNC_ROWS,
                allow_mailbox_links=True,
            )
        except ImportError as error:
            raise _review_error(error) from None


def _batch_id(draft):
    return "extension-v1-" + sha256(canonical_json([draft.capability_id, draft.upload_id]).encode()).hexdigest()


RELATION_ASSUMPTION = "User-reviewed invoice/payment relationship; the bank observation time and payment evidence are unchanged."


def _check_reverse_link(session, job, payment, invoice_id, invoice):
    if (not _reverse_payment_candidate(payment, job) or payment.conflicted
            or payment.data.get("match_state") == "needs_review"
            or invoice.get("account_id") != job["account_id"]
            or invoice.get("source_user_alias") != job["source_user_alias"]
            or invoice.get("data_classification") != "private"
            or not invoice.get("source_record_id")
            or invoice.get("currency") != payment.data.get("currency")
            or type(invoice.get("amount_minor")) is not int or invoice["amount_minor"] <= 0
            or invoice["amount_minor"] != payment.data.get("amount_minor")):
        raise ImportError("IMAGE_LINK_INVALID")
    link = {"source_record_id": invoice["source_record_id"], "source": invoice["source"],
            "source_user_alias": invoice["source_user_alias"]}
    if (payment.data.get("linked_invoice_id") not in {None, invoice_id}
            or payment.data.get("linked_invoice") not in (None, link)):
        raise ImportError("IMAGE_LINK_INVALID")
    if any(item.record_id != payment.record_id and item.data.get("linked_invoice_id") == invoice_id
           and item.data.get("payment_state") not in {"cancelled", "failed"}
           for item in session.scalars(select(CurrentRecord).where(
               CurrentRecord.account_id == job["account_id"], CurrentRecord.record_type == "payment"))):
        raise ImportError("IMAGE_LINK_INVALID")
    assumptions = payment.data.get("assumptions", [])
    if RELATION_ASSUMPTION not in assumptions and len(assumptions) >= 10:
        raise ImportError("IMAGE_LINK_INVALID")
    return link


def _plan_reverse_links(session, job, reverse_links, review_ids, planned_records):
    planned = {row["record_id"]: row for row in planned_records}
    result, used_payments = [], set()
    for client_id, payment_id in reverse_links.items():
        invoice_id = review_ids[client_id]
        invoice = planned.get(invoice_id)
        if invoice is None or invoice.get("import_action") == "older":
            current = session.get(CurrentRecord, invoice_id)
            if current is None or current.conflicted:
                raise ImportError("IMAGE_LINK_INVALID")
            invoice = current.data
        if invoice.get("import_action") == "conflicts" or payment_id in used_payments:
            raise ImportError("IMAGE_LINK_INVALID")
        payment = session.get(CurrentRecord, payment_id)
        link = _check_reverse_link(session, job, payment, invoice_id, invoice)
        result.append({"payment_id": payment_id, "invoice_id": invoice_id, "link": link,
                       "payment_hash": sha256(canonical_json(payment.data).encode()).hexdigest()})
        used_payments.add(payment_id)
    return result


def _commit_reverse_links(session, job, preview, result):
    """Apply only the saved personal review, without manufacturing a bank read."""
    changed = 0
    for relation in preview.plan.get("_sync_reverse_links", []):
        payment = session.get(CurrentRecord, relation["payment_id"])
        invoice = session.get(CurrentRecord, relation["invoice_id"])
        if (payment is None or invoice is None or invoice.conflicted
                or sha256(canonical_json(payment.data).encode()).hexdigest() != relation["payment_hash"]):
            raise ImportError("IMAGE_LINK_INVALID")
        link = _check_reverse_link(session, job, payment, invoice.record_id, invoice.data)
        if link != relation["link"]:
            raise ImportError("IMAGE_LINK_INVALID")
        if payment.data.get("linked_invoice_id") == invoice.record_id:
            continue
        value = deepcopy(payment.data)
        value.update(linked_invoice=link, linked_invoice_id=invoice.record_id, match_state="linked")
        assumptions = value.setdefault("assumptions", [])
        if RELATION_ASSUMPTION not in assumptions:
            assumptions.append(RELATION_ASSUMPTION)
        payment.data = value
        session.add(RecordObservation(record_id=payment.record_id, receipt_id=result["receipt_id"],
                                      observed_at=payment.observed_at, data=deepcopy(value)))
        changed += 1
    if changed:
        receipt = session.get(ImportReceipt, result["receipt_id"])
        receipt.counts = {**receipt.counts, "relationships": changed}
        result["counts"] = deepcopy(receipt.counts)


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
            job = _draft_summary(draft, capability)
            identity_aliases, reverse_links = {}, {}
            batch = _build_reviewed_batch(
                session, job, payload,
                batch_id=_batch_id(draft), captured_at=draft.observed_at, profile=SYNC_PROFILE,
                identity_aliases=identity_aliases, reverse_links=reverse_links,
            )
            for collection in batch["collections"]:
                collection.setdefault("warnings", []).extend(capture_coverage_warnings(draft.observation))
                if (draft.observation.get("schema_version") == PROVIDER_SCHEMA
                        and job["view_type"] == "payments"):
                    for record in collection["records"]:
                        if (record.get("payment_state") == "unknown"
                                or record.get("payment_state") != provider_status_from_label(record.get("status_original"))
                                or record.get("direction") != "out"):
                            raise ImportError("IMAGE_STATUS_EVIDENCE")
            if draft.observation.get("evidence_scope") in UPCOMING_EVIDENCE:
                reason, provenance = UPCOMING_EVIDENCE[draft.observation["evidence_scope"]]
                for collection in batch["collections"]:
                    collection["coverage"]["reason"] = reason
                    for record in collection["records"]:
                        assumptions = record.setdefault("assumptions", [])
                        if provenance not in assumptions:
                            assumptions.append(provenance)
            result = _preview_in_session(
                session, batch, capability.account_id, actor, confirm_account_mapping=True,
            )
            session.flush()
            draft.preview_id = result["preview_id"]
            regular = [line for line in reviewed.records if line.client_id not in identity_aliases]
            review_ids = {line.client_id: record["record_id"]
                          for line, record in zip(regular, result["records"], strict=True)}
            review_ids.update(identity_aliases)
            relations = _plan_reverse_links(session, job, reverse_links, review_ids, result["records"])
            preview = session.get(ImportPreview, result["preview_id"])
            if relations:
                preview.plan = {**preview.plan, "_sync_reverse_links": relations}
            draft.review_reasons = {**(draft.review_reasons or {}), "_review_ids": {
                str(index): review_ids[line.client_id]
                for index, line in zip(line_indices, reviewed.records, strict=True)
            }}
            result["reused_identities"] = len(identity_aliases)
            result["linked_payments"] = len(relations)
        except ImportError as error:
            _forget_preview(session, draft)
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
            _commit_reverse_links(session, _draft_summary(draft, capability), preview, result)
        except ImportError as error:
            raise _review_error(error) from None
        remember_review(session, _draft_scope(draft, capability), draft, preview)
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
