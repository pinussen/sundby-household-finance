"""Reviewed, atomic imports with one contract for SQLite and PostgreSQL."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import select, update

from .database import Database, DatabaseError
from .import_models import (
    CollectionObservation, CurrentRecord, ImportPreview, ImportReceipt,
    ImportRevision, RecordObservation,
)
from .import_schema import ImportError, canonical_json, parse_import
from .models import Account


PREVIEW_LIFETIME = timedelta(minutes=30)
LINK_TYPES = {
    "linked_invoice": ("invoice", "linked_invoice_id"),
    "linked_payment": ("payment", "linked_payment_id"),
    "recurring_rule": ("recurring_rule", "recurring_rule_id"),
    "linked_mandate": ("direct_debit_mandate", "linked_mandate_id"),
}


def _hash(value) -> str:
    return sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _instant(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def record_identity(source, source_user_alias, account_id, record_type, source_record_id):
    """Invoice inboxes are personal; account events are shared across observers."""
    namespace = source_user_alias if record_type == "invoice" else account_id
    return _hash([source, namespace, record_type, source_record_id])


def _actor(actor):
    if not isinstance(actor, str) or not actor.strip() or len(actor) > 100 or "\x00" in actor:
        raise ImportError("INVALID_ACTOR")


def _receipt_query(batch):
    return select(ImportReceipt).where(
        ImportReceipt.source == batch["source"], ImportReceipt.batch_id == batch["batch_id"]
    )


def _matching_receipt(receipt, digest, account_id):
    if receipt is None:
        return
    if receipt.payload_hash != digest or receipt.account_id != account_id:
        raise ImportError("BATCH_CONFLICT")


def _receipt_result(receipt, *, replayed):
    return {
        "receipt_id": receipt.id, "source": receipt.source, "batch_id": receipt.batch_id,
        "account_id": receipt.account_id, "revision": receipt.revision,
        "counts": deepcopy(receipt.counts), "replayed": replayed,
    }


def _semantic_record(record):
    result = deepcopy(record)
    if record["record_type"] != "invoice":
        result.pop("source_user_alias", None)
    # These describe the reviewed change, not the resulting relationship.
    result.pop("clear_links", None)
    result["warnings"] = [
        warning for warning in result["warnings"]
        if warning not in {"LINK_CHANGED", "LINK_CLEARED"}
    ]
    return result


def _normalise(batch, account_id):
    records = []
    collections = []
    for ci, collection in enumerate(batch["collections"]):
        information = {key: deepcopy(value) for key, value in collection.items() if key != "records"}
        information.update({
            "source": batch["source"], "source_user_alias": batch["source_user_alias"],
            "account_id": account_id, "data_classification": batch["data_classification"],
        })
        collections.append(information)
        for ri, raw in enumerate(collection["records"]):
            record = deepcopy(raw)
            stable = raw["source_record_id"]
            identity = stable if stable is not None else ["unresolved", batch["batch_id"], ci, ri]
            record.update({
                "record_id": record_identity(
                    batch["source"], batch["source_user_alias"], account_id,
                    raw["record_type"], identity,
                ),
                "source": batch["source"], "source_user_alias": batch["source_user_alias"],
                "account_id": account_id, "data_classification": batch["data_classification"],
                "needs_review": stable is None or raw["match_state"] == "needs_review",
                "warnings": ["MISSING_STABLE_ID"] if stable is None else [],
            })
            if record["currency"] != "SEK":
                record["warnings"].append("UNSUPPORTED_CURRENCY")
                record["needs_review"] = True
            if "amount_minor" in record and record["amount_minor"] is None:
                record["warnings"].append("UNKNOWN_AMOUNT")
            if record.get("invoice_state") == "unknown" or record.get("payment_state") == "unknown":
                record["warnings"].append("UNKNOWN_STATUS")
                record["needs_review"] = True
            if record["clear_links"]:
                record["warnings"].append("LINK_CLEARED")
            for link_name, (target_type, normalized_name) in LINK_TYPES.items():
                record[normalized_name] = None
                link = raw.get(link_name)
                if not link:
                    continue
                if record["match_state"] != "linked":
                    record["warnings"].append("LINK_REQUIRES_REVIEW")
                    record["needs_review"] = True
                    continue
                record[normalized_name] = record_identity(
                    link.get("source") or batch["source"],
                    link.get("source_user_alias") or batch["source_user_alias"],
                    account_id, target_type, link["source_record_id"],
                )
            records.append(record)
    identities = [record["record_id"] for record in records]
    if len(set(identities)) != len(identities):
        raise ImportError("DUPLICATE_RECORD")
    return records, collections


def _retain_links(record, previous):
    """A later bank observation is not a decision to unlink prior evidence."""
    inherited = False
    for name, (_, field) in LINK_TYPES.items():
        if name not in record or name in record["clear_links"]:
            continue
        if record[name] is not None:
            if previous.data.get(name) and previous.data[name] != record[name]:
                record["warnings"].append("LINK_CHANGED")
            continue
        old_link, old_id = previous.data.get(name), previous.data.get(field)
        if old_link is None and old_id is None:
            continue
        record[name], record[field] = deepcopy(old_link), old_id
        inherited = True
        # An omitted field must not silently resolve an earlier disputed link.
        if (not old_id or previous.conflicted or previous.data.get("needs_review")
                or previous.data.get("match_state") == "needs_review"):
            record["needs_review"] = True
            record["warnings"].append("LINK_REQUIRES_REVIEW")
    if inherited and record["match_state"] == "unmatched" and not record["clear_links"]:
        record["match_state"] = previous.data.get("match_state", "unmatched")
    record["warnings"] = list(dict.fromkeys(record["warnings"]))


def _plan(session, batch, account, confirmed_mapping, *, cross_plan_invoices=frozenset(), reviewed_drafts=None):
    scoped_accounts = {
        collection["scope"]["source_account_alias"] for collection in batch["collections"]
        if collection["scope"]["source_account_alias"] is not None
    }
    if len(scoped_accounts) > 1:
        raise ImportError("MULTIPLE_ACCOUNT_SCOPES")
    if scoped_accounts:
        # Account-event identities share the local plan and source namespace.
        # A later batch must not silently map a different source account there.
        for previous in session.scalars(
            select(CollectionObservation.data).where(
                CollectionObservation.account_id == account.id
            )
        ):
            previous_alias = previous.get("scope", {}).get("source_account_alias")
            if (
                previous.get("source") == batch["source"]
                and previous_alias is not None
                and previous_alias not in scoped_accounts
            ):
                raise ImportError("SOURCE_ACCOUNT_SCOPE_CONFLICT")
    mapping_needed = any(
        collection["scope"]["source_account_alias"] != account.alias
        for collection in batch["collections"]
    )
    if mapping_needed and confirmed_mapping is not True:
        raise ImportError("ACCOUNT_MAPPING_CONFIRMATION_REQUIRED")
    records, collections = _normalise(batch, account.id)
    ids = [record["record_id"] for record in records]
    link_ids = {
        record.get(field) for record in records for _, field in LINK_TYPES.values()
        if record.get(field)
    }
    all_ids = set(ids) | link_ids
    current = {
        row.record_id: row for row in session.scalars(
            select(CurrentRecord).where(CurrentRecord.record_id.in_(all_ids))
        )
    } if all_ids else {}
    for record in records:
        previous = current.get(record["record_id"])
        if previous is not None and _instant(record["observed_at"]) >= previous.observed_at:
            _retain_links(record, previous)
            # This association comes only from a server-generated bank review option.
            # Preserve it across later observations; projections recheck its evidence.
            prior_draft = previous.data.get("reviewed_draft_id")
            if record.get("linked_payment_id") != previous.data.get("linked_payment_id"):
                prior_draft = None
            selected = (reviewed_drafts or {}).get(record["source_record_id"])
            if selected and prior_draft and selected != prior_draft:
                raise ImportError("PREVIEW_STALE")
            if selected or prior_draft:
                record["reviewed_draft_id"] = selected or prior_draft
    retained_ids = {
        record.get(field) for record in records for _, field in LINK_TYPES.values()
        if record.get(field)
    } - all_ids
    if retained_ids:
        current.update({
            row.record_id: row for row in session.scalars(
                select(CurrentRecord).where(CurrentRecord.record_id.in_(retained_ids))
            )
        })
    for row in current.values():
        if row.account_id==account.id:
            continue
        if (row.record_id not in cross_plan_invoices or row.record_type!="invoice"
                or row.record_id in ids or row.conflicted
                or any(record["record_type"]!="booked_transaction"
                       for record in records if record.get("linked_invoice_id")==row.record_id)
                or not any(record.get("linked_invoice_id")==row.record_id for record in records)):
            raise ImportError("ACCOUNT_CONFLICT")
    known = set(current) | set(ids)
    counts = Counter({"new": 0, "updated": 0, "unchanged": 0, "older": 0, "conflicts": 0})
    warnings = {"ACCOUNT_MAPPING_CONFIRMED"} if mapping_needed else set()
    for record in records:
        for _, field in LINK_TYPES.values():
            if record.get(field) and record[field] not in known:
                record[field] = None
                record["needs_review"] = True
                record["warnings"].append("UNRESOLVED_LINK")
        previous = current.get(record["record_id"])
        if previous is None:
            action = "new"
        else:
            observed_at = _instant(record["observed_at"])
            if observed_at > previous.observed_at:
                action = "updated"
            elif observed_at < previous.observed_at:
                action = "older"
            elif _semantic_record(record) == _semantic_record(previous.data):
                action = "unchanged"
            else:
                action = "conflicts"
                warnings.add("OBSERVATION_CONFLICT")
        counts[action] += 1
        record["import_action"] = action
        warnings.update(record["warnings"])
    for collection in collections:
        warnings.update(collection["warnings"])
        if collection["coverage"]["state"] != "complete":
            warnings.add("INCOMPLETE_COLLECTION")
    counts["records"] = len(records)
    counts["collections"] = len(collections)
    return {"records": records, "collections": collections, "counts": dict(counts), "warnings": sorted(warnings)}


def preview_import(
    database: Database, payload: dict | bytes | str, account_id: str, actor: str,
    *, confirm_account_mapping: bool = False,
) -> dict:
    """Save a private preview, not financial records; the selected account is explicit."""
    with database.session() as session:
        return _preview_in_session(
            session, payload, account_id, actor,
            confirm_account_mapping=confirm_account_mapping,
        )


def _preview_in_session(
    session, payload, account_id, actor, *, confirm_account_mapping=False,
    cross_plan_invoices=frozenset(), reviewed_drafts=None,
):
    """Reuse import planning inside a caller's atomic review transaction."""
    _actor(actor)
    batch = parse_import(payload).model_dump(mode="json")
    digest = _hash(batch)
    now = datetime.now(UTC)
    account = session.get(Account, account_id)
    if account is None:
        raise ImportError("ACCOUNT_NOT_FOUND")
    from .plan_admin import is_archived
    from .plan_transfer import routed_away
    if is_archived(session,account_id):
        raise ImportError("PLAN_ARCHIVED")
    if routed_away(session,account_id,batch["source"]):
        raise ImportError("PLAN_SOURCE_MOVED")
    existing_receipt = session.scalar(_receipt_query(batch))
    _matching_receipt(existing_receipt, digest, account_id)
    revision = session.get(ImportRevision, 1)
    if revision is None:
        raise ImportError("IMPORT_SCHEMA_NOT_READY")
    if cross_plan_invoices and (batch["parser_version"]!="enable-banking-reconcile-web-v1"
            or not actor.startswith("bank-review:") or batch["source"] not in {"enable-banking-seb","enable-banking-nordea"}):
        raise ImportError("ACCOUNT_CONFLICT")
    plan = _plan(session, batch, account, confirm_account_mapping,cross_plan_invoices=cross_plan_invoices,
                 reviewed_drafts=reviewed_drafts)
    preview = ImportPreview(
        id=str(uuid4()), account_id=account_id, actor=actor, payload_hash=digest,
        revision=revision.revision, payload=batch, plan=plan, created_at=now,
        expires_at=now + PREVIEW_LIFETIME,
    )
    session.add(preview)
    return {
        "preview_id": preview.id, "payload_hash": digest,
        "account_id": account_id, "account_alias": account.alias,
        "revision": preview.revision, "expires_at": preview.expires_at.isoformat(),
        "already_imported": existing_receipt is not None,
        "receipt": _receipt_result(existing_receipt, replayed=True) if existing_receipt else None,
        **deepcopy(plan),
    }


def _commit_once(database, preview_id, actor):
    with database.session() as session:
        return _commit_in_session(session, preview_id, actor)


def _commit_in_session(session, preview_id, actor, *, skip_unchanged_history=False):
    """Apply a saved preview within the caller's existing atomic transaction."""
    preview = session.get(ImportPreview, preview_id)
    if preview is None or preview.actor != actor:
        raise ImportError("PREVIEW_NOT_FOUND")
    batch = preview.payload
    if _hash(batch) != preview.payload_hash:
        raise ImportError("PREVIEW_CONTENT_CHANGED")
    existing_receipt = session.scalar(_receipt_query(batch))
    _matching_receipt(existing_receipt, preview.payload_hash, preview.account_id)
    if existing_receipt is not None:
        return _receipt_result(existing_receipt, replayed=True)
    if preview.expires_at < datetime.now(UTC):
        raise ImportError("PREVIEW_EXPIRED")
    changed = session.execute(
        update(ImportRevision).where(
            ImportRevision.id == 1, ImportRevision.revision == preview.revision
        ).values(revision=ImportRevision.revision + 1)
    )
    if changed.rowcount != 1:
        # Another same-batch commit may have completed while CAS waited.
        existing_receipt = session.scalar(_receipt_query(batch))
        _matching_receipt(existing_receipt, preview.payload_hash, preview.account_id)
        if existing_receipt is not None:
            return _receipt_result(existing_receipt, replayed=True)
        raise ImportError("PREVIEW_STALE")
    from .plan_admin import is_archived
    from .plan_transfer import routed_away
    if is_archived(session,preview.account_id):
        raise ImportError("PLAN_ARCHIVED")
    if routed_away(session,preview.account_id,batch["source"]):
        raise ImportError("PLAN_SOURCE_MOVED")
    receipt = ImportReceipt(
        id=str(uuid4()), source=batch["source"], batch_id=batch["batch_id"],
        payload_hash=preview.payload_hash, account_id=preview.account_id,
        actor=actor, revision=preview.revision + 1,
        counts=deepcopy(preview.plan["counts"]),
    )
    session.add(receipt)
    session.flush()
    observations = []
    for planned in preview.plan["records"]:
        record = deepcopy(planned)
        action = record.pop("import_action")
        observed_at = _instant(record["observed_at"])
        current = session.get(CurrentRecord, record["record_id"])
        if action == "new":
            current = CurrentRecord(
                record_id=record["record_id"], account_id=preview.account_id,
                record_type=record["record_type"], observed_at=observed_at,
                data=record, conflicted=False,
            )
            session.add(current)
        elif action == "updated":
            current.observed_at = observed_at
            current.data = record
            current.conflicted = False
        elif action == "conflicts":
            current.conflicted = True
        if not (skip_unchanged_history and action in {"unchanged", "older"}):
            observations.append(RecordObservation(
                record_id=record["record_id"], receipt_id=receipt.id,
                observed_at=observed_at, data=record,
            ))
    # New records must exist before their immutable observations are added.
    session.flush()
    session.add_all(observations)
    for collection in preview.plan["collections"]:
        scope_key = _hash([
            collection["source"], collection["source_user_alias"], preview.account_id,
            collection["view_type"], collection["scope"],
        ])
        session.add(CollectionObservation(
            receipt_id=receipt.id, account_id=preview.account_id, scope_key=scope_key,
            observed_at=_instant(collection["observed_at"]), data=deepcopy(collection),
        ))
    return _receipt_result(receipt, replayed=False)


def commit_import(database: Database, preview_id: str, actor: str) -> dict:
    """Commit exactly the saved preview; no caller-supplied replacement payload."""
    _actor(actor)
    if not isinstance(preview_id, str) or len(preview_id) != 36:
        raise ImportError("PREVIEW_NOT_FOUND")
    try:
        return _commit_once(database, preview_id, actor)
    except DatabaseError:
        # On SQLite a concurrent writer can win after a read transaction starts.
        # A new read reconciles an already committed retry; it never repeats a
        # possibly successful mutation blindly or switches database engines.
        with database.session() as session:
            preview = session.get(ImportPreview, preview_id)
            if preview is not None and preview.actor == actor:
                receipt = session.scalar(_receipt_query(preview.payload))
                _matching_receipt(receipt, preview.payload_hash, preview.account_id)
                if receipt is not None:
                    return _receipt_result(receipt, replayed=True)
        raise ImportError("IMPORT_RETRY_REQUIRED") from None


def load_account_data(database: Database, account_id: str) -> dict:
    """Return latest records and source coverage; missing rows never delete costs."""
    with database.session() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise ImportError("ACCOUNT_NOT_FOUND")
        revision = session.get(ImportRevision, 1)
        if revision is None:
            raise ImportError("IMPORT_SCHEMA_NOT_READY")
        records = []
        for row in session.scalars(
            select(CurrentRecord).where(CurrentRecord.account_id == account_id)
            .order_by(CurrentRecord.record_id)
        ):
            record = deepcopy(row.data)
            if row.conflicted:
                record["needs_review"] = True
                record["warnings"] = sorted(set(record["warnings"]) | {"OBSERVATION_CONFLICT"})
            records.append(record)
        latest = {}
        rows = session.execute(
            select(CollectionObservation, ImportReceipt.revision)
            .join(ImportReceipt, CollectionObservation.receipt_id == ImportReceipt.id)
            .where(CollectionObservation.account_id == account_id)
            .order_by(CollectionObservation.observed_at, ImportReceipt.revision)
        )
        for row, _receipt_revision in rows:
            collection = deepcopy(row.data)
            collection["account_id"]=row.account_id
            previous = latest.get(row.scope_key)
            if (
                previous is not None
                and _instant(previous["observed_at"]) == row.observed_at
                and previous != collection
            ):
                collection["coverage"]["state"] = "unknown"
                collection["warnings"] = sorted(
                    set(collection["warnings"]) | {"COLLECTION_OBSERVATION_CONFLICT"}
                )
            latest[row.scope_key] = collection
        collections = list(latest.values())
        return {
            "account_id": account.id, "account_alias": account.alias,
            "currency": account.currency, "revision": revision.revision,
            "records": records, "collections": collections,
            "synthetic_only": bool(records) and all(
                item.get("data_classification") == "synthetic"
                for item in [*records, *collections]
            ),
        }
