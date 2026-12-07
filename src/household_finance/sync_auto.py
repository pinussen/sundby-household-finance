"""Private, scoped recognition of browser observations.

A visible-field fingerprint is a heuristic, never a bank identifier. Equal rows
are a multiset: absence does not delete an obligation, prove settlement, or reset
its occurrence counter. Financial state uses explicit evidence and its own time.
"""

from collections import defaultdict
from copy import deepcopy
from datetime import date
from hashlib import sha256
import unicodedata

from sqlalchemy import select

from .import_models import CollectionObservation, CurrentRecord, RecordObservation
from .import_schema import InvoiceRecord, PaymentRecord, canonical_json
from .import_service import _commit_in_session, _preview_in_session, record_identity
from .models import Account
from .sync_models import SyncMatch
from .sync_relations import mailbox_alias_ids, mailbox_counterpart
from .sync_schema import UPCOMING_EVIDENCE


AUTO_PARSER_VERSION = "extension-auto-v1"
AUTO_ID_PREFIX = "local-extension-auto-v1:"
NEARBY_DAYS = 7
COUNTS = ("new", "updated", "unchanged", "needs_review")


def _digest(value):
    return sha256(canonical_json(value).encode()).hexdigest()


def _normal(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").split()).casefold()


def scope_key(capability):
    return _digest([capability.source, capability.source_user_alias,
                    capability.account_id, capability.source_account_alias, capability.view_type])


def row_identity(row, currency):
    return {"payee": _normal(row.get("counterparty")), "amount": row.get("amount_minor"),
            "currency": row.get("currency") or currency, "date": row.get("displayed_date"),
            "reference": _normal(row.get("reference")) or None}


def fingerprint(identity):
    return _digest(identity)


def _dates(record):
    return {record.get(name) for name in ("invoice_due_date", "bank_payment_date", "expected_debit_date", "_match_date")
            if record.get(name)}


def _matching_data(row, memory_by_record):
    """Remember displayed identity without inventing a date's financial meaning."""
    data = deepcopy(row.data)
    memories = memory_by_record.get(row.record_id, [])
    if memories:
        recent = max(memories, key=lambda item: item.last_seen_at).identity
        if not _dates(data):
            data["_match_date"] = recent["date"]
        references = [item for item in memories if item.identity.get("reference")]
        if not data.get("reference") and references:
            data["reference"] = max(references, key=lambda item: item.last_seen_at).identity["reference"]
    return data


def _same_party(identity, record):
    return identity["payee"] == _normal(record.get("counterparty")) and identity["currency"] == record.get("currency")


def _same_cash_date(identity, record):
    """Different names can describe the same cost; this is only a review cue."""
    return bool(identity["date"] and identity["date"] in _dates(record)
                and identity["currency"] == record.get("currency")
                and identity["amount"] == str(record.get("amount_minor")))


def _strong(identity, record):
    return bool(identity["reference"] and _same_party(identity, record)
                and identity["date"] and identity["date"] in _dates(record)
                and identity["reference"] == _normal(record.get("reference")))


def _exact(identity, record):
    if not _same_party(identity, record) or identity["amount"] != str(record.get("amount_minor")):
        return False
    reference = _normal(record.get("reference")) or None
    if identity["reference"] and reference and identity["reference"] != reference:
        return False
    return bool(identity["date"] and identity["date"] in _dates(record))


def _near(identity, record):
    if not _same_party(identity, record):
        return False
    # Distinct explicit invoice references distinguish similar obligations.
    reference = _normal(record.get("reference")) or None
    if identity["reference"] and reference and identity["reference"] != reference:
        return False
    dates = _dates(record)
    if identity["date"] in dates:
        return True
    if identity["amount"] != str(record.get("amount_minor")):
        return False
    if not dates or not identity["date"]:
        return True
    return any(abs((date.fromisoformat(identity["date"]) - date.fromisoformat(day)).days) <= NEARBY_DAYS
               for day in dates)


def _belongs(row, capability, kind):
    return (row.account_id == capability.account_id and row.record_type == kind
            and row.data.get("source") == capability.source
            and row.data.get("source_user_alias") == capability.source_user_alias
            and bool(row.data.get("source_record_id"))
            and (kind != "payment" or row.data.get("direction") == "out"))


def _within_source_scope(session, rows, capability, memory_by_record):
    """Bootstrap old imports only when their source-account scope is known.

    A financial row has no source-account field. Its matching memory or its
    original collection supplies that context; matching visible money alone
    must not merge two different debit accounts.
    """
    scope = scope_key(capability)
    legacy_ids = [row.record_id for row in rows if not memory_by_record.get(row.record_id)]
    aliases = defaultdict(set)
    if legacy_ids:
        observations = session.execute(select(RecordObservation.record_id, CollectionObservation.data).join(
            CollectionObservation, RecordObservation.receipt_id == CollectionObservation.receipt_id,
        ).where(RecordObservation.record_id.in_(legacy_ids)))
        for record_id, collection in observations:
            if (collection.get("source") == capability.source
                    and collection.get("source_user_alias") == capability.source_user_alias
                    and collection.get("view_type") == capability.view_type):
                aliases[record_id].add(collection.get("scope", {}).get("source_account_alias"))
    matching, ambiguous = [], []
    for row in rows:
        memories = memory_by_record.get(row.record_id, [])
        if memories:
            if any(memory.scope_hash == scope for memory in memories):
                matching.append(row)
        elif aliases[row.record_id] == {capability.source_account_alias}:
            matching.append(row)
        elif len(aliases[row.record_id]) != 1:
            ambiguous.append(row)
    return matching, ambiguous


def _raw(record, kind):
    model = InvoiceRecord if kind == "invoice" else PaymentRecord
    return {name: deepcopy(record[name]) for name in model.model_fields if name in record}


def _new_record(row, identity, capability, source_id, observed_at):
    kind = "invoice" if capability.view_type == "invoices" else "payment"
    value = {"record_type": kind, "source_record_id": source_id,
             "observed_at": observed_at.isoformat(),
             "evidence_kind": "issuer_document" if capability.source == "kivra" else "bank_ui",
             "counterparty": row["counterparty"], "amount_minor": int(identity["amount"]),
             "currency": identity["currency"], "reference": row.get("reference"),
             "payment_state": row["payment_state"], "status_original": row["status_original"],
             "assumptions": ["Local visible-field matching; this is not a bank-issued identifier."]}
    if row["currency"] is None:
        value["assumptions"].append("Missing bank currency uses the configured plan currency.")
    if kind == "invoice":
        value["invoice_state"] = "unknown"
    else:
        value["direction"] = "out"
    if row["displayed_date"] is not None and row["date_kind"] != "unknown":
        value[row["date_kind"]] = row["displayed_date"]
    return value


def _updated_record(row, identity, current, observed_at, *, strong):
    value = _raw(current.data, current.record_type)
    if observed_at < current.observed_at:
        return value, None
    previous = current.data.get("payment_state", "unknown")
    state = row["payment_state"]
    if state != "unknown" and state != previous:
        if previous == "booked" or observed_at <= current.observed_at:
            return None, "AMBIGUOUS_STATUS"
        value["payment_state"] = state
        value["status_original"] = row["status_original"]
        value["evidence_kind"] = "bank_ui"
    # A reference corroborates an edited invoice on the same billing date. A
    # stored fingerprint keeps earlier reviewed corrections rather than undoing them.
    if strong:
        changed_amount = int(identity["amount"]) != current.data.get("amount_minor")
        if changed_amount and (previous == "booked" or previous != "unknown" and state == "unknown"):
            return None, "CHANGED_FIELDS"
        value["amount_minor"] = int(identity["amount"])
        if row["displayed_date"] is not None and row["date_kind"] != "unknown":
            value[row["date_kind"]] = row["displayed_date"]
    if not _dates(current.data) and row["displayed_date"] is not None and row["date_kind"] != "unknown":
        if previous != "unknown" and state == "unknown":
            return None, "CHANGED_FIELDS"
        value[row["date_kind"]] = row["displayed_date"]
    if not value.get("reference") and row.get("reference") and previous == "unknown":
        value["reference"] = row["reference"]
    if value != _raw(current.data, current.record_type):
        if previous != "unknown" and state == "unknown":
            return None, "CHANGED_FIELDS"
        if observed_at <= current.observed_at:
            return None, "AMBIGUOUS_STATUS"
        value["observed_at"] = observed_at.isoformat()
    return value, None


def _link_payment(value, record_id, identity, invoices, payments, used_links, match_data):
    if value.get("linked_invoice"):
        return None
    matches = [invoice for invoice in invoices if not invoice.conflicted
               and (_strong(identity, match_data[invoice.record_id]) or _exact(identity, match_data[invoice.record_id]))]
    if not matches:
        # Do not combine a payment with a vaguely similar invoice automatically.
        return "CROSS_VIEW_AMBIGUOUS" if any(
            _near(identity, match_data[item.record_id]) or _same_cash_date(identity, match_data[item.record_id])
            for item in invoices
        ) else None
    if len(matches) != 1:
        return "CROSS_VIEW_AMBIGUOUS"
    target = matches[0]
    if target.record_id in used_links or any(
        item.data.get("linked_invoice_id") == target.record_id
        and item.record_id != record_id
        and item.data.get("payment_state") not in {"cancelled", "failed"}
        for item in payments
    ):
        return "CROSS_VIEW_AMBIGUOUS"
    if value.get("amount_minor") != target.data.get("amount_minor"):
        return "CROSS_VIEW_AMBIGUOUS"
    value["linked_invoice"] = {"source_record_id": target.data["source_record_id"],
                               "source": target.data["source"],
                               "source_user_alias": target.data["source_user_alias"]}
    value["match_state"] = "linked"
    used_links.add(target.record_id)
    return None


def _remember(session, scope, identity, occurrence, record_id, observed_at, source=None):
    key = (scope, fingerprint(identity), occurrence)
    previous = session.get(SyncMatch, key)
    if previous is None:
        session.add(SyncMatch(scope_hash=scope, fingerprint=key[1], occurrence=occurrence,
                              record_id=record_id, identity=identity, last_seen_at=observed_at,
                              observation_source=source))
    else:
        if observed_at > previous.last_seen_at:
            # Keep exact manual decisions, including which of two equal rows it was.
            previous.last_seen_at = observed_at
        if previous.observation_source is None:
            previous.observation_source = source


def capture_coverage_warnings(observation):
    """Keep concrete omissions distinct from an unverified visible list."""
    warnings, diagnostics = observation.get("warnings", []), observation.get("diagnostics", {})
    result = []
    if "TRUNCATED" in warnings or diagnostics.get("truncated"):
        result.append("TRUNCATED")
    if "ROWS_REJECTED" in warnings or diagnostics.get("rejected_rows", 0) > 0:
        result.append("ROWS_REJECTED")
    return result


def _batch(capability, draft, records, *, fallback_currency, pending_review=False):
    warnings = ["PARTIAL_EXTENSION_OBSERVATION", "LOCAL_FINGERPRINT_IDENTITY"]
    warnings.extend(capture_coverage_warnings(draft.observation))
    if pending_review:
        warnings.append("IMPORT_REVIEW_PENDING")
    if fallback_currency:
        warnings.append("PLAN_CURRENCY_ASSUMED")
    return {"schema_version": "1", "batch_id": "extension-auto-v1-" + draft.id,
            "source": capability.source, "source_user_alias": capability.source_user_alias,
            "captured_at": draft.observed_at.isoformat(), "parser_version": AUTO_PARSER_VERSION,
            "data_classification": "private", "collections": [{
                "view_type": capability.view_type, "observed_at": draft.observed_at.isoformat(),
                "scope": {"source_account_alias": capability.source_account_alias},
                "coverage": {"state": "partial", "rows_observed": len(records),
                             "displayed_total": None, "pagination_state": "unknown",
                             "reason": UPCOMING_EVIDENCE[draft.observation["evidence_scope"]][0] if draft.observation.get("evidence_scope") in UPCOMING_EVIDENCE
                             else "Visible rows only; absence never proves payment or deletion."},
                "records": records, "warnings": warnings}]}


def automatically_import(session, capability, draft):
    """Consume safe rows and leave only ambiguous/incomplete rows for review."""
    account = session.get(Account, capability.account_id)
    currency = account.currency
    kind = "invoice" if capability.view_type == "invoices" else "payment"
    scope = scope_key(capability)
    existing = [row for row in session.scalars(select(CurrentRecord).where(
        CurrentRecord.account_id == capability.account_id, CurrentRecord.record_type == kind
    )) if _belongs(row, capability, kind)]
    mailbox_ids = mailbox_alias_ids(session, capability.account_id)
    def counterpart(row, record_type):
        return mailbox_counterpart(row, account_id=capability.account_id, source=capability.source,
                                   source_user_alias=capability.source_user_alias, record_type=record_type,
                                   alias_ids=mailbox_ids)

    plan_invoices = list(session.scalars(select(CurrentRecord).where(
        CurrentRecord.account_id == capability.account_id, CurrentRecord.record_type == "invoice"
    )))
    invoices = [row for row in plan_invoices
                if _belongs(row, capability, "invoice") or counterpart(row, "invoice")] if kind == "payment" else []
    foreign_invoices = [row for row in plan_invoices if counterpart(row, "invoice")] if kind == "invoice" else []
    plan_payments = list(session.scalars(select(CurrentRecord).where(
        CurrentRecord.account_id == capability.account_id, CurrentRecord.record_type == "payment"
    )))
    earlier_payments = [row for row in plan_payments
        if (_belongs(row, capability, "payment") or counterpart(row, "payment"))
        and not row.data.get("linked_invoice_id")
        and row.data.get("payment_state") != "cancelled"] if kind == "invoice" else []
    all_existing = plan_payments
    related = existing + invoices + earlier_payments + foreign_invoices
    memory_by_record = defaultdict(list)
    for memory in session.scalars(select(SyncMatch).where(SyncMatch.record_id.in_(
        [row.record_id for row in related]
    ))):
        memory_by_record[memory.record_id].append(memory)
    match_data = {row.record_id: _matching_data(row, memory_by_record)
                  for row in related}
    existing, ambiguous_scope = _within_source_scope(session, existing, capability, memory_by_record)
    by_id = {row.record_id: row for row in existing}
    foreign_by_id = {row.record_id: row for row in foreign_invoices}
    memories = defaultdict(list)
    aliases = defaultdict(list)
    for memory in session.scalars(select(SyncMatch).where(SyncMatch.scope_hash == scope)
                                   .order_by(SyncMatch.occurrence)):
        if memory.record_id in by_id:
            memories[memory.fingerprint].append(memory)
        elif memory.record_id in foreign_by_id:
            aliases[memory.fingerprint].append(memory)
    grouped, identities = defaultdict(list), {}
    for row in draft.observation["records"]:
        identity = row_identity(row, currency)
        mark = fingerprint(identity)
        identities[mark] = identity
        grouped[mark].append(row)
    refs = defaultdict(set)
    for mark, identity in identities.items():
        if identity["reference"]:
            refs[(identity["payee"], identity["currency"], identity["reference"], identity["date"])].add(mark)
    candidate_groups = defaultdict(set)
    for mark, identity in identities.items():
        for item in existing:
            if (_strong(identity, match_data[item.record_id]) or _exact(identity, match_data[item.record_id])
                    or any(memory.record_id == item.record_id for memory in memories[mark])):
                candidate_groups[item.record_id].add(mark)
    summary = dict.fromkeys(COUNTS, 0)
    reasons, remaining, records, remembered = {}, [], [], []
    used, used_links = set(), set()

    def review(rows, reason):
        remaining.extend(rows)
        for row in rows:
            reasons[str(row["row_index"])] = reason
        summary["needs_review"] += len(rows)

    for mark, rows in grouped.items():
        identity = identities[mark]
        if not identity["payee"] or identity["amount"] is None or not identity["date"]:
            review(rows, "MISSING_FIELDS")
            continue
        if identity["currency"] != currency:
            review(rows, "UNSUPPORTED_CURRENCY")
            continue
        if aliases[mark]:
            remembered_aliases = aliases[mark]
            if (len(rows) > len(remembered_aliases)
                    or any(foreign_by_id[item.record_id].conflicted for item in remembered_aliases)):
                review(rows, "CROSS_SOURCE_DUPLICATE")
                continue
            for occurrence, _row in enumerate(rows, 1):
                alias = next((item for item in remembered_aliases if item.occurrence == occurrence), None)
                if alias is None:
                    break
            else:
                for occurrence, _row in enumerate(rows, 1):
                    alias = next(item for item in remembered_aliases if item.occurrence == occurrence)
                    remembered.append((identity, occurrence, alias.record_id))
                summary["unchanged"] += len(rows)
                continue
            review(rows, "CROSS_SOURCE_DUPLICATE")
            continue
        if kind == "invoice" and not memories[mark] and any(
            _strong(identity, match_data[item.record_id]) or _exact(identity, match_data[item.record_id])
            or _near(identity, match_data[item.record_id]) or _same_cash_date(identity, match_data[item.record_id])
            for item in foreign_invoices
        ):
            # Two inboxes can display one invoice. A person chooses which
            # existing identity to reuse; never create a second cost silently.
            review(rows, "CROSS_SOURCE_DUPLICATE")
            continue
        if any(_strong(identity, match_data[item.record_id]) or _exact(identity, match_data[item.record_id])
               or _near(identity, match_data[item.record_id]) for item in ambiguous_scope):
            review(rows, "AMBIGUOUS_MATCH")
            continue
        ref_key = (identity["payee"], identity["currency"], identity["reference"], identity["date"])
        if identity["reference"] and len(refs[ref_key]) > 1:
            review(rows, "AMBIGUOUS_MATCH")
            continue
        remembered_rows = [by_id[memory.record_id] for memory in memories[mark]]
        pool = list({item.record_id: item for item in remembered_rows}.values())
        strong = [item for item in existing if _strong(identity, match_data[item.record_id])]
        exact = [item for item in existing if _exact(identity, match_data[item.record_id])]
        for item in sorted(strong or exact, key=lambda row: row.record_id):
            if item.record_id not in {candidate.record_id for candidate in pool}:
                pool.append(item)
        if any(item.conflicted or item.record_id in used or len(candidate_groups[item.record_id]) > 1 for item in pool):
            review(rows, "AMBIGUOUS_MATCH")
            continue
        if any(item.data.get("data_classification") != "private" for item in pool):
            review(rows, "IMPORT_CONFLICT")
            continue
        states = {row["payment_state"] for row in rows}
        old_states = {item.data.get("payment_state", "unknown") for item in pool}
        # Assigning two indistinguishable siblings to different known states is
        # not justified by their incidental order in the DOM.
        if pool and (len(rows) > 1 or len(pool) > 1) and (len(states) > 1 or len(old_states) > 1):
            review(rows, "AMBIGUOUS_STATUS")
            continue
        if len(strong) > 1 and not all(_exact(identity, match_data[item.record_id]) for item in strong):
            review(rows, "AMBIGUOUS_MATCH")
            continue
        if not pool and any(_near(identity, match_data[item.record_id]) for item in existing):
            review(rows, "CHANGED_FIELDS")
            continue
        if not pool and any(_strong(identity, match_data[item.record_id])
                            or _exact(identity, match_data[item.record_id])
                            or _near(identity, match_data[item.record_id])
                            or _same_cash_date(identity, match_data[item.record_id]) for item in earlier_payments):
            # Reverse association needs an explicit choice. Keep the existing
            # payment as the cost rather than adding an unlinked second cost.
            review(rows, "CROSS_VIEW_AMBIGUOUS")
            continue
        group_records, group_memory, group_used, group_links = [], [], set(), set(used_links)
        group_summary = dict.fromkeys(COUNTS, 0)
        failure = None
        for index, row in enumerate(rows):
            occurrence = index + 1
            previous = pool[index] if index < len(pool) else None
            if previous is None:
                source_id = AUTO_ID_PREFIX + _digest([scope, mark, occurrence])
                value = _new_record(row, identity, capability, source_id, draft.observed_at)
                record_id = record_identity(capability.source, capability.source_user_alias,
                                            capability.account_id, kind, source_id)
                action = "new"
            else:
                record_id = previous.record_id
                value, failure = _updated_record(row, identity, previous, draft.observed_at,
                                                  strong=_strong(identity, match_data[previous.record_id]))
                if failure:
                    break
                action = "updated" if value != _raw(previous.data, kind) else "unchanged"
            if kind == "payment" and (previous is None or draft.observed_at > previous.observed_at):
                failure = _link_payment(value, record_id, identity, invoices, all_existing, group_links, match_data)
                if failure:
                    break
                if previous is not None and value != _raw(previous.data, kind):
                    if previous.data.get("payment_state", "unknown") != "unknown" and row["payment_state"] == "unknown":
                        failure = "CHANGED_FIELDS"
                        break
                    action = "updated"
                    value["observed_at"] = draft.observed_at.isoformat()
            if draft.observation.get("evidence_scope") in UPCOMING_EVIDENCE and action != "unchanged":
                provenance = UPCOMING_EVIDENCE[draft.observation["evidence_scope"]][1]
                assumptions = value.setdefault("assumptions", [])
                if provenance not in assumptions:
                    if len(assumptions) >= 10:
                        failure = "IMPORT_CONFLICT"
                        break
                    assumptions.append(provenance)
            if previous is None or draft.observed_at >= previous.observed_at:
                group_records.append(value)
            group_memory.append((identity, occurrence, record_id))
            group_used.add(record_id)
            group_summary[action] += 1
        if failure:
            review(rows, failure)
            continue
        records.extend(group_records)
        remembered.extend(group_memory)
        used.update(group_used)
        used_links = group_links
        for key in COUNTS:
            summary[key] += group_summary[key]
    if records:
        batch = _batch(capability, draft, records, pending_review=bool(remaining), fallback_currency=any(
            row["currency"] is None for row in draft.observation["records"]
        ))
        preview = _preview_in_session(session, batch, capability.account_id, capability.actor,
                                      confirm_account_mapping=True)
        session.flush()
        receipt = _commit_in_session(session, preview["preview_id"], capability.actor,
                                     skip_unchanged_history=True)
        draft.receipt_id = receipt["receipt_id"]
    for identity, occurrence, record_id in remembered:
        _remember(session, scope, identity, occurrence, record_id, draft.observed_at, capability.source)
    draft.summary = {**summary, "reply_version": 1 if draft.observation["schema_version"] == "sundby-seb-read-v1" else 2}
    draft.review_reasons = reasons or None
    if remaining:
        observation = deepcopy(draft.observation)
        observation["records"] = sorted(remaining, key=lambda row: row["row_index"])
        observation["coverage"]["rows_observed"] = len(remaining)
        observation["diagnostics"]["recognized_rows"] = len(remaining)
        draft.observation = observation
    else:
        draft.status, draft.observation = "committed", None


def remember_review(session, capability, draft, preview):
    """Remember explicit decisions for the raw row, including manual corrections."""
    if not draft.observation:
        return
    currency = session.get(Account, capability.account_id).currency
    scope = scope_key(capability)
    # The review's client IDs keep original row indices, even after safe rows
    # have been removed. New IDs are reproducible from the reviewed batch.
    raw_rows = {row["row_index"]: row for row in draft.observation["records"]}
    # Match output to its raw row through the saved manual review mapping.
    links = (draft.review_reasons or {}).get("_review_ids", {})
    by_id = {row["record_id"]: row for row in preview.plan["records"]}
    mailbox_ids = mailbox_alias_ids(session, capability.account_id)
    for index_text, record_id in links.items():
        row = raw_rows.get(int(index_text))
        record = by_id.get(record_id)
        if record is None and capability.view_type == "invoices":
            target = session.get(CurrentRecord, record_id)
            if (mailbox_counterpart(target, account_id=capability.account_id, source=capability.source,
                                    source_user_alias=capability.source_user_alias, record_type="invoice",
                                    alias_ids=mailbox_ids)
                    and not target.conflicted):
                record = target.data
        if row is None or record is None:
            continue
        identity = row_identity(row, currency)
        if not identity["payee"] or identity["amount"] is None or not identity["date"]:
            continue
        mark = fingerprint(identity)
        siblings = [item for item in draft.observation["records"] if fingerprint(row_identity(item, currency)) == mark]
        occurrence = next(i for i, item in enumerate(siblings, 1) if item["row_index"] == row["row_index"])
        key = (scope, mark, occurrence)
        previous = session.get(SyncMatch, key)
        if previous is not None:
            previous.record_id = record_id
            previous.last_seen_at = max(previous.last_seen_at, draft.observed_at)
            previous.observation_source = capability.source
        else:
            _remember(session, scope, identity, occurrence, record_id, draft.observed_at, capability.source)
