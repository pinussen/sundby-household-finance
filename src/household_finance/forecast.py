"""Pure, conservative cash planning from explicitly linked observations.

This module never contacts a bank or a database. Amounts are integer minor
units, references remain text, and an unknown amount/date is not a zero cost.
Only the importer's explicit normalized links can join different observations.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .invoice_identity import canonical_invoices


STOCKHOLM = ZoneInfo("Europe/Stockholm")
LABELS = {
    "action_required": "Åtgärd krävs",
    "draft": "Förberedd – ej signerad",
    "scheduled": "Inlagd för betalning",
    "booked": "Genomförd",
    "failed": "Misslyckad",
    "status_unknown": "Betalningsstatus saknas",
    "needs_review": "Behöver kontrolleras",
    "cancelled": "Makulerad",
}


class ForecastError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _instant(value) -> datetime | None:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str) and "T" in value:
        try:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if result.tzinfo is None or result.utcoffset() is None:
        return None
    return result.astimezone(UTC)


def _day(value) -> date | None:
    instant = _instant(value)
    if instant:
        return instant.astimezone(STOCKHOLM).date()
    if type(value) is date:
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _amount(record) -> int | None:
    value = record.get("amount_minor")
    return value if type(value) is int else None


def _id(record) -> str:
    return str(record.get("record_id") or record.get("source_record_id") or "unknown")


def _trusted(record) -> bool:
    return not record.get("needs_review") and record.get("match_state") != "needs_review"


def _status_only_review(record) -> bool:
    """Missing bank status is not evidence of an identity/matching conflict."""
    return (bool(record.get("needs_review")) and bool(record.get("source_record_id"))
            and record.get("match_state") != "needs_review"
            and set(record.get("warnings", [])) == {"UNKNOWN_STATUS"})


def _coverage_detail(collection) -> str:
    """Separate known omissions from an observer that cannot certify a total.

    Browser observations have historically used partial even when every
    visible row was captured. That marker alone never proved missing rows.
    """
    coverage = collection.get("coverage", {})
    state = coverage.get("state", "unknown")
    if state == "failed":
        return "failed"
    flags = set(collection.get("warnings", []))
    rows, total = coverage.get("rows_observed"), coverage.get("displayed_total")
    known_omission = (coverage.get("pagination_state") == "partial"
                     or bool(flags & {"TRUNCATED", "ROWS_REJECTED", "IMPORT_REVIEW_PENDING"})
                     or type(rows) is int and type(total) is int and 0 <= rows < total)
    if known_omission:
        return "incomplete"
    if state == "complete":
        return "complete"
    if state == "partial" and "PARTIAL_EXTENSION_OBSERVATION" not in flags:
        return "incomplete"
    return "unverified"


def _when(record) -> tuple[date | None, datetime | None, str | None]:
    # A funding deadline is a cash requirement, not a fabricated debit time.
    for field in (
        "funds_required_by", "bank_debit_at", "expected_debit_date",
        "bank_payment_date", "invoice_due_date",
    ):
        value = record.get(field)
        if value is not None:
            return _day(value), _instant(value), field
    return None, None, None


def _sort_event(event):
    instant = _instant(event.get("at"))
    if instant:
        local = instant.astimezone(STOCKHOLM)
        order = local.hour * 3600 + local.minute * 60 + local.second
    else:
        # Unknown outflow may precede any known inflow; an unknown inflow may
        # arrive last. Two known instants retain their actual order.
        order = -1 if event["direction"] == "out" else 86401
    return (event["date"], order, event["direction"] != "out", event["event_id"])


def _scenario(events, start, as_of, end, buffer_minor, name):
    if start is None:
        return {
            "daily_forecast": [], "lowest_balance_minor": None,
            "end_balance_minor": None,
            "top_up": {"amount_minor": None, "required_by": None, "immediate": False},
        }
    selected = sorted((e for e in events if name in e["scenarios"]), key=_sort_event)
    grouped = defaultdict(list)
    for event in selected:
        grouped[event["date"]].append(event)
    current = lowest = start
    first_risk = as_of.isoformat() if start < buffer_minor else None
    immediate = start < buffer_minor
    daily = []
    for offset in range((end - as_of).days + 1):
        day = (as_of + timedelta(days=offset)).isoformat()
        day_minimum = current
        today_events = grouped[day]
        for event in today_events:
            amount = event["cautious_amount_minor"] if name == "cautious" else event["amount_minor"]
            current += amount if event["direction"] == "in" else -amount
            day_minimum = min(day_minimum, current)
            lowest = min(lowest, current)
            if first_risk is None and current < buffer_minor:
                first_risk = event.get("at") or day
                immediate = event["date"] == as_of.isoformat() and event["overdue"]
        daily.append({
            "date": day, "balance_minor": current, "minimum_minor": day_minimum,
            "event_ids": [e["event_id"] for e in today_events],
        })
    return {
        "daily_forecast": daily, "lowest_balance_minor": lowest,
        "end_balance_minor": current,
        "top_up": {
            "amount_minor": max(0, buffer_minor - lowest),
            "required_by": first_risk, "immediate": immediate,
        },
    }


def _payment_schedule(events, as_of, end, warnings, unknown):
    """Sum remaining outgoings without treating an unknown balance as zero."""
    grouped = defaultdict(list)
    for event in sorted(events, key=_sort_event):
        if (event["direction"] == "out" and "planned" in event["scenarios"]
                and event["kind"] != "balance_adjustment"):
            grouped[event["date"]].append(event)
    cumulative = estimated_total = 0
    daily = []
    for offset in range((end - as_of).days + 1):
        day = (as_of + timedelta(days=offset)).isoformat()
        selected = grouped[day]
        outgoing = sum(event["amount_minor"] for event in selected)
        estimated = sum(event["amount_minor"] for event in selected if event["estimated"])
        cumulative += outgoing
        estimated_total += estimated
        daily.append({
            "date": day, "outgoing_minor": outgoing,
            "cumulative_outgoing_minor": cumulative, "estimated_minor": estimated,
            "event_ids": [event["event_id"] for event in selected],
            "overdue_count": sum(event["overdue"] for event in selected),
        })
    relevant_warnings = [warning for warning in warnings
                         if warning["code"] != "BOOKED_BALANCE_MISSING"
                         and not (warning["code"] == "MISSING_COLLECTION"
                                  and warning.get("view_type") == "balances")]
    return {
        "daily": daily, "total_outgoing_minor": cumulative,
        "estimated_total_minor": estimated_total,
        "provisional": bool(relevant_warnings or unknown or estimated_total),
    }


def build_overview(
    records: list[dict], collections: list[dict], *, as_of: date,
    days: int = 30, buffer_minor: int = 200_000, max_age_hours: int = 48,
) -> dict:
    """Build the same read-only overview for SQLite and PostgreSQL data.

    ``as_of`` is the selected planning date. No past-date selection reconstructs
    deleted history: this function receives the importer's current observations.
    The date and any future observations are therefore always visible.
    """
    if (
        type(as_of) is not date or type(days) is not int or days not in {30, 60, 90}
        or type(buffer_minor) is not int or not 0 <= buffer_minor < 2**63
        or type(max_age_hours) is not int or not 1 <= max_age_hours <= 24 * 365
    ):
        raise ForecastError("INVALID_FORECAST_OPTIONS")
    end = as_of + timedelta(days=days)
    cutoff = datetime.combine(as_of, time.max, STOCKHOLM).astimezone(UTC)
    warnings, warning_keys, unknown, events = [], set(), [], []

    def warn(code, record=None, view_type=None):
        item = {"code": code}
        if record is not None:
            item["record_id"] = _id(record)
        if view_type:
            item["view_type"] = view_type
        key = tuple(sorted(item.items()))
        if key not in warning_keys:
            warning_keys.add(key)
            warnings.append(item)

    def unresolved(code, record):
        warn(code, record)
        key = (code, _id(record))
        if not any((v["code"], v["record_id"]) == key for v in unknown):
            unknown.append({
                "code": code, "record_id": _id(record),
                "record_type": record.get("record_type"),
                "counterparty": record.get("counterparty"),
                "amount_minor": _amount(record), "currency": record.get("currency", "SEK"),
            })

    def emit(record, amount=None, *, kind=None, suffix="", registered=False,
             planned=True, cautious=True, upper=None, event_day=None, event_at=None,
             estimated=False):
        value = _amount(record) if amount is None else amount
        if record.get("currency", "SEK") != "SEK":
            unresolved("UNSUPPORTED_CURRENCY", record)
            return
        if value is None:
            unresolved("AMOUNT_UNKNOWN", record)
            return
        if value <= 0:
            return
        original_day, original_at, date_field = _when(record)
        day = event_day or original_day
        instant = event_at if event_day is not None else original_at
        direction = record.get("direction", "out")
        if day is None:
            unresolved("DATE_UNKNOWN", record)
            if direction == "in":
                return  # A dateless expected deposit cannot fund a deadline.
            day, instant, planned, estimated = as_of, None, False, True
        overdue = day < as_of
        if overdue:
            warn("OVERDUE_EVENT", record)
            day, instant = as_of, None
        if day > end:
            return
        if date_field == "invoice_due_date" and event_day is None:
            warn("FUNDING_DEADLINE_UNKNOWN", record)
            estimated = True
        if record.get("derived_rule"):
            estimated = True
        if direction == "in" and record.get("evidence_kind") not in {"bank_ui", "statement_import"}:
            cautious = False
            warn("UNCERTAIN_INCOME", record)
        names = [name for name, include in (
            ("registered", registered and planned), ("planned", planned), ("cautious", cautious)
        ) if include]
        if not names:
            return
        events.append({
            "event_id": _id(record) + suffix,
            "record_id": _id(record), "kind": kind or record.get("record_type"),
            "label": record.get("counterparty") or "Kontohändelse",
            "amount_minor": value, "cautious_amount_minor": upper if upper is not None else value,
            "currency": "SEK", "direction": direction, "date": day.isoformat(),
            "at": instant.astimezone(STOCKHOLM).isoformat() if instant else None,
            "original_date": original_day.isoformat() if original_day else None,
            "estimated": estimated or record.get("evidence_kind") == "estimate" or bool(record.get("allocation_estimated")),
            "overdue": overdue, "scenarios": names,
        })

    # Preserve individual source freshness and limited coverage; never turn a
    # successful balance import into a statement that every bill is current.
    last_observations = []
    seen_views = set()
    for collection in collections:
        view = collection.get("view_type", "unknown")
        seen_views.add(view)
        observed = _instant(collection.get("observed_at"))
        coverage = collection.get("coverage", {})
        coverage_detail = _coverage_detail(collection)
        row_count = coverage.get("rows_observed")
        last_observations.append({
            "view_type": view, "source": collection.get("source"),
            "source_user_alias": collection.get("source_user_alias"),
            "observed_at": observed.isoformat() if observed else None,
            "coverage": coverage.get("state", "unknown"), "scope": collection.get("scope", {}),
            "coverage_detail": coverage_detail,
            "rows_observed": row_count if type(row_count) is int and row_count >= 0 else None,
        })
        if coverage_detail == "incomplete":
            warn("INCOMPLETE_COLLECTION", view_type=view)
        elif coverage_detail == "unverified":
            warn("COLLECTION_COVERAGE_UNVERIFIED", view_type=view)
        elif coverage_detail == "failed":
            warn("COLLECTION_READ_FAILED", view_type=view)
        if observed is None or cutoff - observed > timedelta(hours=max_age_hours):
            warn("STALE_COLLECTION", view_type=view)
        if observed and observed > cutoff:
            warn("FUTURE_OBSERVATION", view_type=view)
        limit = _day(collection.get("scope", {}).get("date_to"))
        if limit and limit < end:
            warn("COVERAGE_ENDS_BEFORE_HORIZON", view_type=view)
        first_day = _day(collection.get("scope", {}).get("date_from"))
        if first_day and first_day > as_of:
            warn("COVERAGE_STARTS_AFTER_PLAN", view_type=view)
        if collection.get("scope", {}).get("status_filter"):
            warn("FILTERED_COLLECTION", view_type=view)
    for view in {"balances", "invoices", "payments", "booked_transactions", "direct_debits"} - seen_views:
        warn("MISSING_COLLECTION", view_type=view)

    groups = defaultdict(list)
    by_id = {}
    # Work on copies: invalid relational evidence must never modify the stored
    # observations, nor settle an invoice in another currency/direction.
    for record in canonical_invoices(records):
        key = _id(record)
        by_id[key] = record
        groups[record.get("record_type")].append(record)
        if ((record.get("needs_review") or record.get("match_state") == "needs_review")
                and not _status_only_review(record)):
            warn("MATCH_REVIEW_REQUIRED", record)
        for code in record.get("warnings", []):
            if isinstance(code, str):
                # Invoice warnings are made specific below after considering
                # linked payment evidence, without repeating a generic label.
                if code == "UNKNOWN_STATUS" and record.get("record_type") == "invoice":
                    continue
                warn(code, record)
        observed = _instant(record.get("observed_at"))
        if observed and observed > cutoff:
            warn("FUTURE_OBSERVATION", record)
        if record.get("currency", "SEK") != "SEK":
            unresolved("UNSUPPORTED_CURRENCY", record)

    for record in by_id.values():
        for field, target_type in (
            ("linked_invoice_id", "invoice"), ("linked_payment_id", "payment"),
            ("recurring_rule_id", "recurring_rule"),
            ("linked_mandate_id", "direct_debit_mandate"),
        ):
            key = record.get(field)
            if not key:
                continue
            target = by_id.get(key)
            if target is None or target.get("record_type") != target_type:
                warn("LINK_TARGET_MISSING", record)
                record[field], record["needs_review"] = None, True
                continue
            direction_matches = target_type == "direct_debit_mandate" or (
                record.get("direction", "out") == target.get("direction", "out")
            )
            if record.get("currency", "SEK") != target.get("currency", "SEK") or not direction_matches:
                warn("LINK_CURRENCY_OR_DIRECTION_MISMATCH", record)
                record[field], record["needs_review"] = None, True
        payment = by_id.get(record.get("linked_payment_id"), {})
        if (record.get("linked_invoice_id") and payment.get("linked_invoice_id")
                and record["linked_invoice_id"] != payment["linked_invoice_id"]):
            warn("CONFLICTING_LINKS", record)
            record["linked_invoice_id"] = record["linked_payment_id"] = None
            record["needs_review"] = True

    def latest_balance(kind):
        candidates = [r for r in groups["balance"]
                      if r.get("balance_type") == kind and r.get("currency", "SEK") == "SEK"
                      and _amount(r) is not None and _instant(r.get("observed_at"))
                      and _instant(r["observed_at"]) <= cutoff
                      and (_instant(r.get("effective_at")) or _instant(r["observed_at"])) <= cutoff]
        return max(candidates, key=lambda r: (
            _instant(r.get("effective_at")) or _instant(r["observed_at"]),
            _instant(r["observed_at"]),
        ), default=None)

    booked_balance, available_balance = latest_balance("booked"), latest_balance("available")
    baseline = booked_balance or available_balance
    base_time = (_instant(baseline.get("effective_at")) or _instant(baseline.get("observed_at"))) if baseline else None
    start = _amount(baseline) if baseline else None
    if baseline is None:
        warn("BOOKED_BALANCE_MISSING")
    elif booked_balance is None:
        warn("AVAILABLE_BALANCE_ONLY")
    if base_time and cutoff - base_time > timedelta(hours=max_age_hours):
        warn("STALE_BALANCE", baseline)

    payments = { _id(p): p for p in groups["payment"] }
    settled_by_invoice, settled_by_payment = defaultdict(int), defaultdict(int)
    uncertain_settlement = set()
    actuals = list(groups["booked_transaction"])
    # A manually confirmed draft is additional evidence on the settled order.
    # Keep it independent if a later bank observation contradicts that link.
    from .bank_reconcile import same_payment_observations
    reviewed_drafts = {}
    claims = defaultdict(list)
    for tx in actuals:
        if tx.get("reviewed_draft_id"):
            claims[tx["reviewed_draft_id"]].append(tx)
    for draft_id, candidates in claims.items():
        tx = candidates[0]
        order_id = tx.get("linked_payment_id")
        draft = payments.get(draft_id)
        if (len(candidates) == 1 and same_payment_observations(tx, payments.get(order_id), draft)
                and _day(tx.get("booked_date")) <= as_of
                and not any(r is not tx and r.get("linked_payment_id") in {draft_id, order_id}
                            for r in by_id.values())):
            reviewed_drafts[order_id] = payments.pop(draft_id)
        else:
            warn("MATCH_REVIEW_REQUIRED", draft or tx)
    linked_payment_ids = {t.get("linked_payment_id") for t in actuals if t.get("linked_payment_id")}
    # A bank row explicitly marked executed is evidence too, but never count it
    # a second time when its separately observed transaction is linked.
    for payment in payments.values():
        if payment.get("payment_state") == "booked" and _id(payment) not in linked_payment_ids:
            actuals.append({**payment, "linked_payment_id": _id(payment)})

    # Booked history is separate from future cash events. It remains visible
    # after reconciliation, even when no invoice needs further action.
    payment_history=[]
    for transaction in actuals:
        payment=payments.get(transaction.get("linked_payment_id"),{})
        invoice_id=transaction.get("linked_invoice_id") or payment.get("linked_invoice_id")
        invoice=by_id.get(invoice_id,{})
        booked_day=_day(transaction.get("booked_date"))
        exact_time=_instant(transaction.get("effective_at")) or _instant(transaction.get("bank_debit_at"))
        if not booked_day and exact_time:
            booked_day=exact_time.astimezone(STOCKHOLM).date()
        if not booked_day and transaction.get("record_type")=="payment":
            booked_day=_day(transaction.get("bank_payment_date"))
        payment_history.append({"record_id":_id(transaction),
            "counterparty":transaction.get("counterparty"),"amount_minor":_amount(transaction),
            "currency":transaction.get("currency","SEK"),"direction":transaction.get("direction","out"),
            "date":booked_day.isoformat() if booked_day else None,
            "source":transaction.get("source"),"record_type":transaction.get("record_type"),
            "linked_invoice":bool(invoice),"linked_payment":bool(payment),
            "invoice_counterparty":invoice.get("counterparty"),
            "needs_review":not _trusted(transaction) or bool(booked_day and booked_day>as_of)})
    payment_history.sort(key=lambda r:(r["date"] or "",r["record_id"]),reverse=True)

    for transaction in actuals:
        value = _amount(transaction)
        if value is None or transaction.get("currency", "SEK") != "SEK":
            unresolved("AMOUNT_UNKNOWN" if value is None else "UNSUPPORTED_CURRENCY", transaction)
            continue
        instant = _instant(transaction.get("effective_at")) or _instant(transaction.get("bank_debit_at"))
        day = _day(transaction.get("booked_date")) or (instant.astimezone(STOCKHOLM).date() if instant else None)
        if day and day > as_of:
            unresolved("FUTURE_BOOKING", transaction)
            emit(transaction, kind="unverified_booking", event_day=day, event_at=instant)
            continue
        included = None
        if base_time and instant:
            included = instant <= base_time
        elif base_time and day:
            if day < base_time.astimezone(STOCKHOLM).date():
                included = True
            elif day > base_time.astimezone(STOCKHOLM).date():
                included = False
            elif (_instant(transaction.get("observed_at")) or cutoff) <= base_time:
                included = True
        payment_id = transaction.get("linked_payment_id")
        payment = payments.get(payment_id, {})
        invoice_id = transaction.get("linked_invoice_id") or payment.get("linked_invoice_id")
        if not _trusted(transaction) and invoice_id:
            uncertain_settlement.add(invoice_id)
        if transaction.get("direction", "out") == "out" and _trusted(transaction):
            if payment_id:
                settled_by_payment[payment_id] += value
            if invoice_id:
                settled_by_invoice[invoice_id] += value
        if baseline is None and day is not None and _trusted(transaction):
            # Dated execution evidence can settle a bill without a starting
            # balance. There is no balance to reconcile or adjust in this mode.
            continue
        if included is None:
            unresolved("BALANCE_RECONCILIATION_REQUIRED", transaction)
            if invoice_id:
                uncertain_settlement.add(invoice_id)
            if transaction.get("direction", "out") == "out":
                emit(transaction, kind="uncertain_booking", event_day=as_of, planned=False, estimated=True)
        elif not included:
            warn("BALANCE_RECONCILIATION_REQUIRED", transaction)
            emit(transaction, kind="balance_adjustment", event_day=as_of, registered=True)

    # Reservations are separate evidence of held funds, not proof of payment.
    reserved_by_payment, reserved_by_invoice = defaultdict(int), defaultdict(int)
    active_reservations = [r for r in groups["reservation"] if r.get("reservation_state") == "active"]
    for reservation in active_reservations:
        value = _amount(reservation)
        if value is None or reservation.get("currency", "SEK") != "SEK":
            unresolved("RESERVATION_AMOUNT_UNKNOWN", reservation)
            continue
        payment_id, invoice_id = reservation.get("linked_payment_id"), reservation.get("linked_invoice_id")
        if baseline is None and _trusted(reservation):
            target = payments.get(payment_id) if payment_id else by_id.get(invoice_id)
            settled = settled_by_payment[payment_id] if payment_id else settled_by_invoice[invoice_id]
            if target and _trusted(target) and _amount(target) is not None:
                remaining = max(0, _amount(target) - settled)
                if value > remaining:
                    warn("RESERVATION_AMOUNT_MISMATCH", reservation)
                    value = remaining
            if value == 0:
                continue
        if payment_id and _trusted(reservation):
            reserved_by_payment[payment_id] += value
        elif invoice_id and _trusted(reservation):
            reserved_by_invoice[invoice_id] += value
        included_in_available = not booked_balance and baseline and baseline.get("reservations_included") is True
        if not booked_balance and baseline and baseline.get("reservations_included") is None:
            warn("RESERVATIONS_UNRECONCILED", reservation)
        if not included_in_available:
            when, at, _ = _when(reservation)
            emit(reservation, value, event_day=when or as_of, event_at=at, estimated=when is None)
    if booked_balance and available_balance:
        difference = _amount(booked_balance) - _amount(available_balance)
        held = sum(_amount(r) or 0 for r in active_reservations if r.get("currency", "SEK") == "SEK")
        if difference and (available_balance.get("reservations_included") is not True or difference != held):
            warn("BALANCE_DIFFERENCE_UNRECONCILED", available_balance)

    # A fully covered actual bank debit resolves a missing status on an
    # order, but not any other disputed identity or link. Keep this a
    # projection: the observed bank label remains unchanged in storage.
    for payment in payments.values():
        value=_amount(payment)
        if (_status_only_review(payment) and payment.get("payment_state")=="unknown"
                and value is not None and value>0 and settled_by_payment[_id(payment)]==value
                and any(tx.get("linked_payment_id")==_id(payment) and _trusted(tx)
                        and tx.get("record_type")=="booked_transaction"
                        and tx.get("evidence_kind")=="statement_import"
                        and _day(tx.get("booked_date")) is not None
                        and _day(tx.get("booked_date"))<=as_of
                        and _amount(tx)==value for tx in actuals)):
            payment["needs_review"]=False
            warnings[:]=[warning for warning in warnings if not (
                warning.get("record_id")==_id(payment)
                and warning["code"] in {"UNKNOWN_STATUS","MATCH_REVIEW_REQUIRED"})]

    scheduled_by_invoice = defaultdict(int)
    linked_payments = defaultdict(list)
    for payment in payments.values():
        invoice_id = payment.get("linked_invoice_id")
        if invoice_id:
            linked_payments[invoice_id].append(payment)
        value = _amount(payment)
        state = payment.get("payment_state", "unknown")
        if value is None:
            unresolved("AMOUNT_UNKNOWN", payment)
            continue
        if payment.get("currency", "SEK") != "SEK":
            continue
        remaining = max(0, value - settled_by_payment[_id(payment)])
        if state == "scheduled":
            if invoice_id and payment.get("direction", "out") == "out" and _trusted(payment):
                scheduled_by_invoice[invoice_id] += remaining
            reserved = reserved_by_payment[_id(payment)]
            if reserved > remaining:
                warn("RESERVATION_AMOUNT_MISMATCH", payment)
            emit(payment, max(0, remaining - reserved), registered=payment.get("evidence_kind") == "bank_ui")
        elif state != "booked" and not invoice_id and remaining > 0:
            # An unlinked draft/failed order may be the only observation of a
            # household expense. Preserve it as a planning need, not as signed.
            warn("UNCONFIRMED_PAYMENT", payment)
            emit(payment, max(0, remaining - reserved_by_payment[_id(payment)]), estimated=True)

    invoice_rows = []
    for invoice in groups["invoice"]:
        key, value = _id(invoice), _amount(invoice)
        linked = linked_payments[key]
        settled, scheduled = settled_by_invoice[key], scheduled_by_invoice[key]
        state = invoice.get("invoice_state", "unknown")
        # Relational validation may have removed an invalid link on our copy
        # without changing the stored import warnings. Its conflict must not
        # become a harmless missing-status label, or be resolved by a different
        # payment merely covering the same amount.
        link_problem = any(warning.get("record_id") == key and warning["code"] in {
            "LINK_TARGET_MISSING", "LINK_CURRENCY_OR_DIRECTION_MISMATCH", "CONFLICTING_LINKS",
        } for warning in warnings)
        if state == "cancelled" and not _trusted(invoice):
            state = "unknown"
        status = "action_required"
        remaining = None if value is None else max(0, value - settled)
        unscheduled = None if remaining is None else max(0, remaining - scheduled)
        action = True
        if state == "cancelled":
            status, action = "cancelled", False
            if scheduled:
                warn("PAYMENT_FOR_CANCELLED_INVOICE", invoice)
                action = True
        elif value is None or invoice.get("currency", "SEK") != "SEK":
            status = "needs_review"
            unresolved("AMOUNT_UNKNOWN" if value is None else "UNSUPPORTED_CURRENCY", invoice)
        elif remaining == 0:
            status, action = "booked", False
            if state == "open":
                warn("INVOICE_STILL_OPEN", invoice)
                action = True
        elif unscheduled == 0:
            status, action = "scheduled", False
        elif any(p.get("payment_state") == "failed" for p in linked) or invoice.get("payment_state") == "failed":
            status = "failed"
        elif any(p.get("payment_state") == "draft" for p in linked) or invoice.get("payment_state") == "draft":
            status = "draft"
        # An unknown invoice label does not contradict a separately observed,
        # trusted signed order that covers its full remaining amount. Without
        # that order (or with only partial coverage), keep the review warning.
        if state in {"handled", "unknown"} and remaining != 0 and unscheduled != 0:
            status, action = "needs_review", True
            if state == "handled":
                warn("INVOICE_NOT_PROVEN_PAID", invoice)
        # Import marks an omitted invoice status for review. A separately
        # linked, trusted payment can answer that one question, but must never
        # resolve an identity conflict, a disputed link or a cancelled invoice.
        payment_resolves_missing_label = (
            status in {"scheduled", "booked"} and bool(linked or settled)
            and bool(invoice.get("source_record_id"))
            and invoice.get("invoice_state") != "cancelled"
            and invoice.get("payment_state") == "unknown"
            and invoice.get("match_state") != "needs_review"
            and set(invoice.get("warnings", [])) == {"UNKNOWN_STATUS"}
            and not link_problem
        )
        if (not _trusted(invoice) and not payment_resolves_missing_label
                or any(not _trusted(p) for p in linked)
                or key in uncertain_settlement):
            status, action = "needs_review", True
        elif payment_resolves_missing_label:
            warnings[:] = [warning for warning in warnings if not (
                warning.get("record_id") == key
                and warning["code"] in {"UNKNOWN_STATUS", "MATCH_REVIEW_REQUIRED"}
            )]
        if invoice.get("payment_state") in {"scheduled", "booked"} and not linked and not settled:
            status, action = "needs_review", True
            warn("PAYMENT_EVIDENCE_MISSING", invoice)
        specific_status_warning = any(warning.get("record_id") == key and warning["code"] in {
            "INVOICE_NOT_PROVEN_PAID", "PAYMENT_EVIDENCE_MISSING",
        } for warning in warnings)
        if status == "needs_review" and not specific_status_warning:
            if state == "unknown" or invoice.get("payment_state") == "unknown":
                warn("PAYMENT_STATUS_UNCONFIRMED", invoice)
            elif "UNKNOWN_STATUS" in invoice.get("warnings", []):
                warn("UNKNOWN_STATUS", invoice)
        # This normal intake state asks for a later bank-status observation,
        # not a manual identity decision. Keep its cost and action flag intact.
        if (status == "needs_review" and _status_only_review(invoice)
                and invoice.get("payment_state") == "unknown"
                and invoice.get("invoice_state", "unknown") in {"unknown", "open"}
                and value is not None and invoice.get("currency", "SEK") == "SEK"
                and _when(invoice)[0] is not None
                and not linked and not settled
                and not link_problem
                and key not in uncertain_settlement):
            status = "status_unknown"
        active = [p for p in linked if p.get("payment_state") == "scheduled" and
                  (_amount(p) or 0) > settled_by_payment[_id(p)]]
        if len(active) > 1 or (value is not None and settled + scheduled > value):
            warn("POSSIBLE_DOUBLE_PAYMENT", invoice)
            action = True
        if invoice.get("allocation_estimated"):
            warn("ESTIMATED_PAYMENT_ACCOUNT", invoice)
        if state != "cancelled" and value is not None and invoice.get("currency", "SEK") == "SEK":
            cash_need = max(0, value - settled - scheduled - reserved_by_invoice[key])
            emit(invoice, cash_need, kind="invoice_residual")
        row_warnings = [w["code"] for w in warnings if w.get("record_id") == key]
        # Keep observed due dates separate from bank payment dates. A linked
        # order may be dated differently from the original invoice; neither
        # the cash forecast nor a funding deadline is proof of the due date.
        payment_dates = set(invoice.get("bank_payment_dates_observed", []))
        if invoice.get("bank_payment_date"):
            payment_dates.add(invoice["bank_payment_date"])
        payment_dates.update(p["bank_payment_date"] for p in linked
                             if p.get("bank_payment_date") and p.get("payment_state") in {"draft", "scheduled", "booked"}
                             and _trusted(p))
        invoice_rows.append({
            "record_id": key, "counterparty": invoice.get("counterparty"),
            "amount_minor": value, "currency": invoice.get("currency", "SEK"),
            "reference": invoice.get("reference"), "invoice_due_date": invoice.get("invoice_due_date"),
            "sources": invoice.get("invoice_sources", [{"source": invoice.get("source"), "record_id": key}]),
            "bank_payment_dates": sorted(payment_dates),
            "funds_required_by": invoice.get("funds_required_by"),
            "observed_at": invoice.get("observed_at"), "source": invoice.get("source"),
            # Keep the actual observed label visible separately from the
            # derived, linked-payment conclusion. An invoice label alone does
            # not fabricate an order or a booked account transaction.
            "status_original": invoice.get("status_original"),
            "payment_state_observed": invoice.get("payment_state", "unknown"),
            "evidence_kind": invoice.get("evidence_kind"),
            "status": status, "label": LABELS[status], "action_required": action,
            "remaining_minor": remaining, "unscheduled_minor": unscheduled,
            "warnings": row_warnings,
        })

    replacement_periods = set()
    known_mandates = set()
    for debit in groups["direct_debit"]:
        if debit.get("linked_mandate_id"):
            known_mandates.add(debit["linked_mandate_id"])
        if (_trusted(debit) and debit.get("recurring_rule_id") and debit.get("period") and
                _amount(debit) is not None and _when(debit)[0] is not None and
                debit.get("currency", "SEK") == "SEK"):
            replacement_periods.add((debit["recurring_rule_id"], debit["period"]))
        payment = payments.get(debit.get("linked_payment_id"), {})
        value = _amount(debit)
        if payment and value is not None and _trusted(debit) and _trusted(payment):
            paid = settled_by_payment[_id(payment)]
            pending = max(0, (_amount(payment) or 0) - paid) if payment.get("payment_state") == "scheduled" else 0
            value = max(0, value - paid - pending)
        if debit.get("payment_state") == "booked":
            if not payment or not settled_by_payment[_id(payment)]:
                unresolved("BALANCE_RECONCILIATION_REQUIRED", debit)
                emit(debit, value, planned=False, estimated=True)
            continue
        if debit.get("payment_state") not in {"scheduled"}:
            warn("UNCONFIRMED_DIRECT_DEBIT", debit)
        emit(debit, value, registered=debit.get("payment_state") == "scheduled" and debit.get("evidence_kind") == "bank_ui")

    for rule in groups["recurring_rule"]:
        if rule.get("linked_mandate_id"):
            known_mandates.add(rule["linked_mandate_id"])
        start_date, end_date = _day(rule.get("start_date")), _day(rule.get("end_date"))
        day_number = rule.get("day_of_month")
        if not start_date or type(day_number) is not int or not 1 <= day_number <= 31:
            unresolved("RULE_DATE_UNKNOWN", rule)
            continue
        if _amount(rule) is None:
            unresolved("AMOUNT_UNKNOWN", rule)
            continue
        year, month = as_of.year, as_of.month
        while date(year, month, 1) <= end:
            day = date(year, month, min(day_number, calendar.monthrange(year, month)[1]))
            period = f"{year:04d}-{month:02d}"
            if (as_of <= day <= end and day >= start_date and (end_date is None or day <= end_date)
                    and (_id(rule), period) not in replacement_periods):
                emit(rule, kind="recurring_estimate", suffix=":" + period,
                     event_day=day, estimated=True,
                     upper=rule.get("amount_upper_minor") if rule.get("direction") == "out" else None)
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    for mandate in groups["direct_debit_mandate"]:
        if mandate.get("mandate_state") != "cancelled" and _id(mandate) not in known_mandates:
            unresolved("DIRECT_DEBIT_AMOUNT_UNKNOWN", mandate)

    scenarios = {name: _scenario(events, start, as_of, end, buffer_minor, name)
                 for name in ("registered", "planned", "cautious")}
    from .bill_status import build_status_rows
    status_rows=build_status_rows(invoice_rows,payments,actuals,events,unknown,warnings,by_id,settled_by_payment,as_of,reviewed_drafts)
    return {
        "status_rows":status_rows,
        "as_of": as_of.isoformat(), "days": days, "end_date": end.isoformat(),
        "view_mode": "payments_only" if start is None else "balance",
        "payment_schedule": _payment_schedule(events, as_of, end, warnings, unknown) if start is None else None,
        "buffer_minor": buffer_minor,
        "balance": {
            "amount_minor": start, "balance_type": baseline.get("balance_type") if baseline else None,
            "observed_at": baseline.get("observed_at") if baseline else None,
            "effective_at": baseline.get("effective_at") if baseline else None,
            "source":baseline.get("source") if baseline else None,
            "source_record_id":baseline.get("source_record_id") if baseline else None,
            "available_minor": _amount(available_balance) if available_balance else None,
        },
        "invoices": invoice_rows, "events": sorted(events, key=_sort_event),
        "payment_history":payment_history,
        **scenarios["planned"], "scenarios": scenarios,
        "warnings": warnings, "unknown_items": unknown,
        "last_observations": last_observations, "provisional": bool(warnings or unknown),
        "scope_note": "Prognosen omfattar importerade och manuellt angivna uppgifter; fullständig bank- eller hushållstäckning är inte garanterad.",
    }
