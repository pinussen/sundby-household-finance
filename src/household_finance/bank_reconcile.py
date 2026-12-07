"""Conservative first-pass reconciliation, separate from unattended sync.

Only a reviewed, revision-bound import can create settlement evidence.
No raw provider response, arbitrary remittance or account identifier is printed.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import re
import unicodedata
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .enable_banking import adapt_transactions
from .invoice_identity import canonical_invoices
from .import_models import CurrentRecord, ImportPreview, ImportRevision
from .import_service import _preview_in_session, _commit_in_session, record_identity
from .models import Account

SOURCE = "enable-banking-seb"
ACTOR = "local-enable-banking-reconcile"
PARSER = "enable-banking-reconcile-v1"
STOCKHOLM = ZoneInfo("Europe/Stockholm")


def _name(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())


def _nordea_recipient(value):
    """Recognize the explicit debit-account prefix in Nordea's payment list.

    Keep the account identifier separately to detect contradictory prefixes.
    Never strip arbitrary leading numbers or free-form payment descriptions.
    """
    match=re.fullmatch(r"konto\s*:\s*personkonto\s+([0-9]{6}-[0-9]{4})\.\s+(.+)",value)
    return (match[2].strip(),match[1]) if match else (value,None)


# Narrow, explicit display-name equivalents, not substring or fuzzy matching.
_NORDEA_NAMES={
    "trygg hansa":"trygg hansa",
    "trygg-hansa":"trygg hansa",
    "trygg-hansa försäkring filial":"trygg hansa",
    "etc elhandeln i stockholm":"etc elhandeln i stockholm",
    "etc el - elhandeln i stockholm ab":"etc elhandeln i stockholm",
}


def _recipient_match(left, right, *, bank=None):
    """Recognize only bounded formatting/truncation variants.

    Preserve loan numbers and explicit bankgiro identifiers. Never use
    edit-distance, generic prefix matching or strip arbitrary digits.
    """
    left, right = _name(left), _name(right)
    if not left or not right or "okänd mottagare" in (left,right):
        return None
    if left == right:
        return "recipient_date"

    if bank=="nordea":
        a,account_a=_nordea_recipient(left)
        b,account_b=_nordea_recipient(right)
        if account_a and account_b and account_a!=account_b:
            return None
        a,b=_NORDEA_NAMES.get(a,a),_NORDEA_NAMES.get(b,b)
        if a==b and len(a)>=5 and a!="okänd mottagare":
            return "recipient_nordea"

    def bankgiro(value):
        # Bank UI sometimes appends "|bg 123-4567" while statement
        # only contains " BG". Require the explicit terminal marker.
        match = re.fullmatch(r"(.+?)\s*(?:\|\s*|\s+)bg(?:\s+([0-9]{3,4})-([0-9]{4}))?",value)
        if not match:
            return value, None
        return match[1].strip(), (match[2]+match[3] if match[2] else None)

    a, ag = bankgiro(left)
    b, bg = bankgiro(right)
    if a == b and len(a) >= 5 and not (ag and bg and ag != bg):
        return "recipient_bankgiro"

    # Amex statement may truncate the numeric suffix of a displayed
    # payment recipient. The prefix must be long, structured and
    # the company name identical; do not generalize to other names.
    def amex(value):
        return re.fullmatch(r"american express ([0-9]{4}/[0-9]{2,6})",value)
    x,y=amex(left),amex(right)
    if x and y:
        short,long=sorted((x[1],y[1]),key=len)
        if long.startswith(short) and 0<len(long)-len(short)<=2:
            return "recipient_truncated"
    return None


def _loan_number(value):
    recipient,_=_nordea_recipient(_name(value))
    match = re.fullmatch(r"lån ([0-9]{6,20})",recipient)
    return match[1] if match else None


def _different_loans(left, right):
    a,b=_loan_number(left),_loan_number(right)
    return bool(a and b and a!=b)


def _booking_day_matches(day, scheduled):
    delta = (day-scheduled).days
    if 0 <= delta <= 3:
        return True
    # A payment due on Saturday/Sunday may be booked on the preceding
    # Friday. Do not extend the early window to ordinary weekdays.
    if scheduled.weekday() in (5,6):
        return day == scheduled-timedelta(days=scheduled.weekday()-4)
    return False


def _ref(value):
    return value if isinstance(value, str) and re.fullmatch(r"[0-9]{2,40}", value) else None


def _dates(record):
    return [date.fromisoformat(record[field]) for field in ("bank_payment_date", "invoice_due_date")
            if record.get(field)]


def _near(record, day, days):
    return any(abs((day - candidate).days) <= days for candidate in _dates(record))


def _usable(record):
    return (not record.get("conflicted") and record.get("data_classification") == "private"
            and bool(record.get("source_record_id")) and record.get("currency") == "SEK"
            and record.get("match_state") != "needs_review"
            and (not record.get("needs_review") or
                 record["record_type"] == "invoice" and set(record.get("warnings", [])) == {"UNKNOWN_STATUS"}))


def _status_only_unknown_order(record):
    return (record.get("record_type")=="payment" and record.get("payment_state") in {"unknown","not_scheduled"}
        and record.get("evidence_kind")=="bank_ui" and record.get("direction")=="out"
        and record.get("data_classification")=="private" and record.get("currency")=="SEK"
        and bool(record.get("source_record_id")) and not record.get("conflicted")
        and record.get("match_state")!="needs_review"
        and set(record.get("warnings",[])) <= {"UNKNOWN_STATUS"}
        and (not record.get("needs_review") or set(record.get("warnings",[]))=={"UNKNOWN_STATUS"}))


def _draft_debits(rows, payments, today):
    """Possible statement debits per usable Nordea draft on the bound account."""
    drafts = defaultdict(list)
    candidates = defaultdict(set)
    for payment in payments:
        if (payment.get("source") == "nordea" and payment.get("payment_state") == "draft"
                and payment.get("evidence_kind") == "bank_ui" and payment.get("bank_payment_date")
                and _usable(payment)):
            drafts[(payment.get("amount_minor"), payment["currency"])].append(payment)
    if not drafts:
        return candidates
    for row in rows:
        amount = -int(Decimal(row["amount"]) * 100)
        day = date.fromisoformat(row["booked_on"])
        if amount <= 0 or day > today:
            continue
        ref = _ref(row.get("payment_reference"))
        for payment in drafts.get((amount, row["currency"]), ()):
            if not _booking_day_matches(day, date.fromisoformat(payment["bank_payment_date"])):
                continue
            other_ref = _ref(payment.get("reference"))
            if ref and other_ref and other_ref != ref:
                continue
            if (ref and ref == other_ref or
                    _recipient_match(row["merchant"], payment.get("counterparty"), bank="nordea")):
                candidates[payment["record_id"]].add(row["source_id"])
    return candidates


def same_payment_observations(booking, order, draft):
    """Recheck a reviewed association against the current source observations."""
    if not order or not draft or not all(_usable(r) for r in (booking, order, draft)):
        return False
    if (booking.get("source") != "enable-banking-nordea" or booking.get("source_user_alias") != ACTOR
            or booking.get("record_type") != "booked_transaction" or booking.get("evidence_kind") != "statement_import"
            or booking.get("payment_state") != "booked" or not booking.get("booked_date")
            or order.get("payment_state") not in {"scheduled", "booked"} or draft.get("payment_state") != "draft"
            or draft.get("linked_invoice_id") or not booking.get("account_id")
            or booking.get("linked_payment_id") != order["record_id"]):
        return False
    booked = date.fromisoformat(booking["booked_date"])
    for target in (order, draft):
        if (target.get("account_id") != booking["account_id"] or target.get("source") != "nordea"
                or target.get("record_type") != "payment" or target.get("evidence_kind") != "bank_ui"
                or not target.get("bank_payment_date")
                or not _booking_day_matches(booked, date.fromisoformat(target["bank_payment_date"]))
                or not _recipient_match(booking.get("counterparty"), target.get("counterparty"), bank="nordea")):
            return False
    rows = (booking, order, draft)
    return (all(r.get("direction") == "out" for r in rows) and (booking.get("amount_minor") or 0) > 0
            and len({r.get("amount_minor") for r in rows}) == 1
            and len({ref for r in rows if (ref := _ref(r.get("reference")))}) <= 1
            and bool(_recipient_match(order.get("counterparty"), draft.get("counterparty"), bank="nordea")))


def _link(record):
    return {"source_record_id":record["source_record_id"], "source":record["source"],
            "source_user_alias":record["source_user_alias"]}


def _source_id(alias, row):
    return alias + ":" + row["source_id"]


def match_bookings(rows, current, *, alias, plan_id, observed, bank="seb", review=None,
                   reserved_targets=frozenset(), foreign_bookings=frozenset()):
    """Return only unique full matches; reject collisions on either side.

    Strong invoice evidence requires reference, amount and a close date.
    A signed payment from the same bank can alternatively match a known recipient variant,
    amount and compatible booking date. An unsigned Nordea order requires an
    independent booked debit and an explicit choice in the manual review.
    """
    if bank not in {"seb","nordea"}:
        raise ValueError("BANKING_WRONG_PROVIDER")
    source = "enable-banking-"+bank
    current = canonical_invoices(current)
    by_id = {r["record_id"]:r for r in current}
    payments = [r for r in current if r["record_type"] == "payment"
                and r.get("direction") == "out"]
    invoices = [r for r in current if r["record_type"] == "invoice"]
    booked = [r for r in current if r["record_type"] == "booked_transaction"]
    occupied = set(reserved_targets)
    for invoice in invoices:
        if any(s["record_id"] in occupied for s in invoice.get("invoice_sources",[])):
            occupied.add(invoice["record_id"])
    for r in booked:
        for field in ("linked_payment_id", "linked_invoice_id", "reviewed_draft_id"):
            if r.get(field):
                occupied.add(r[field])
        target = by_id.get(r.get("linked_payment_id"), {})
        if target.get("linked_invoice_id"):
            occupied.add(target["linked_invoice_id"])
    # A bank order labelled executed is not a second actual booking.
    # Nordea may list an executed order before the independent statement
    # entry is reviewed. Permit enriching it if no booking already links it.
    booked_order_ids={p["record_id"] for p in payments if p.get("payment_state")=="booked"}
    executed_without_entry={p["record_id"] for p in payments if bank=="nordea"
        and p["record_id"] in booked_order_ids and p["record_id"] not in occupied
        and p.get("source")==bank and _usable(p)
        and (not p.get("linked_invoice_id") or sum(q.get("linked_invoice_id")==p["linked_invoice_id"]
             for q in payments if q.get("payment_state") not in {"cancelled","failed"})==1)}
    for payment in payments:
        if payment["record_id"] in booked_order_ids-executed_without_entry:
            occupied.add(payment["record_id"])
            if payment.get("linked_invoice_id"):
                occupied.add(payment["linked_invoice_id"])
    counts = Counter({"matched_payment":0, "matched_invoice":0, "already_imported":0,
                      "needs_review":0, "unmatched":0, "ignored_incoming":0})
    draft_debits = _draft_debits(rows, payments, observed.astimezone(STOCKHOLM).date()) if review is not None and bank == "nordea" else {}
    proposals = []
    for row in rows:
        minor = int(Decimal(row["amount"]) * 100)
        if minor >= 0:
            counts["ignored_incoming"] += 1
            continue
        amount = -minor
        day = date.fromisoformat(row["booked_on"])
        entry = {"transaction":{"counterparty":row["merchant"],"amount_minor":amount,
                                "currency":row["currency"],"booked_date":day.isoformat(),
                                "reference":_ref(row.get("payment_reference"))},
                 "status":"needs_review","reason":"uncertain","candidates":[],"options":[]}
        if review is not None:
            review.append(entry)
        if day > observed.astimezone(STOCKHOLM).date():
            entry["reason"] = "future_booking"
            counts["needs_review"] += 1
            continue
        reference = _ref(row.get("payment_reference"))
        source_id = _source_id(alias, row)
        rid = record_identity(source, ACTOR, plan_id, "booked_transaction", source_id)
        if (source,source_id) in foreign_bookings:
            entry["reason"]="booking_in_other_plan"
            counts["needs_review"]+=1
            continue
        def same_amount(record):
            return record.get("amount_minor")==amount and record.get("currency")==row["currency"]

        def ref_match(record):
            return bool(reference and reference == _ref(record.get("reference")))

        def name_match(record):
            return _recipient_match(row["merchant"],record.get("counterparty"),
                                    bank="nordea" if bank==record.get("source")=="nordea" else None)

        def ref_conflict(record):
            return bool(reference and _ref(record.get("reference")) and not ref_match(record))

        def display(target):
            return {key:target.get(key) for key in ("record_type","source","counterparty",
                "amount_minor","currency","reference","bank_payment_date","invoice_due_date",
                "payment_state","invoice_state","account_id","status_original","evidence_kind")}

        def make_record(payment, invoice):
            record = {"record_type":"booked_transaction","source_record_id":source_id,
                      "observed_at":observed.isoformat(),"evidence_kind":"statement_import",
                      "counterparty":row["merchant"],"amount_minor":amount,"currency":row["currency"],
                      "reference":reference,"direction":"out","payment_state":"booked",
                      "booked_date":day.isoformat(),"match_state":"linked"}
            if payment:
                record["linked_payment"] = _link(payment)
            if invoice:
                record["linked_invoice"] = _link(invoice)
            return record

        def option(payment, invoice):
            targets = [r for r in (payment,invoice) if r is not None]
            ids = sorted(r["record_id"] for r in targets)
            return {"targets":ids,"record":make_record(payment,invoice),
                    "matches":[display(r) for r in targets],
                    "evidence":"reference" if any(ref_match(r) for r in targets)
                      else next((match for r in targets if (match:=name_match(r))),"amount_date")}

        existing = by_id.get(rid)
        if existing:
            key = (existing.get("amount_minor"),existing.get("booked_date"),existing.get("currency"),
                   existing.get("direction"))
            same = key == (amount, day.isoformat(), row["currency"], "out")
            old_reference = _ref(existing.get("reference"))
            entry["status"] = ("already_imported" if same and not existing.get("conflicted")
                               and not (old_reference and reference and old_reference != reference)
                               else "needs_review")
            entry["reason"] = "existing_booking"
            # An independently reviewed debit may already be linked to an
            # order, but the invoice only arrived later (possibly in another
            # inbox). Enrich that same booking, never insert a second debit.
            old_order=by_id.get(existing.get("linked_payment_id"))
            old_invoice = by_id.get(existing.get("linked_invoice_id") or
                                    (old_order or {}).get("linked_invoice_id"))
            prior_draft = by_id.get(existing.get("reviewed_draft_id"))
            entry["linked"] = [display(target) for target in (old_order, old_invoice, prior_draft) if target]
            if (review is not None and bank == "nordea" and old_order and not existing.get("reviewed_draft_id")
                    and entry["status"] == "already_imported" and existing.get("account_id") == plan_id):
                # The independent debit is already settled. A draft from another bank view
                # can be attached as an observation of that order, never as another debit.
                peers = [p for p in payments if p is not old_order and same_amount(p) and _near(p, day, 7)
                         and p.get("payment_state") not in {"failed","cancelled"} and (name_match(p) or ref_match(p))]
                if len(peers) == 1:
                    draft = peers[0]
                    if (draft["record_id"] not in occupied and not ref_conflict(draft) and not ref_conflict(old_order)
                            and draft_debits.get(draft["record_id"]) == {row["source_id"]}
                            and same_payment_observations(existing, old_order, draft)
                            and not any(r is not existing and r.get("linked_payment_id") in
                                        {draft["record_id"], old_order["record_id"]} for r in current)):
                        record = make_record(old_order, None)
                        record["reference"] = reference or old_reference
                        if existing.get("linked_invoice"):
                            record["linked_invoice"] = existing["linked_invoice"]
                        choice = {"record":record, "update_existing":True, "reviewed_draft_id":draft["record_id"],
                                  "targets":[old_order["record_id"], draft["record_id"]],
                                  "matches":[display(draft)], "evidence":"same_payment_draft"}
                        entry.update(status="needs_review", reason="same_payment_draft",
                                     options=[choice], candidates=[display(draft)])
            # The reverse arrival order: the statement debit was settled against its
            # invoice before a corresponding unsigned order could be attached.
            if (review is not None and bank == "nordea" and entry["status"] == "already_imported"
                    and existing.get("evidence_kind") == "statement_import" and _usable(existing)
                    and existing.get("source") == source and existing.get("source_user_alias") == ACTOR
                    and existing.get("payment_state") == "booked" and not existing.get("linked_payment_id")
                    and old_invoice and _usable(old_invoice) and same_amount(old_invoice)
                    and old_invoice.get("invoice_state") != "cancelled"):
                reference = reference or old_reference
                plausible = [p for p in payments if same_amount(p) and _near(p, day, 7)
                             and p.get("payment_state") not in {"failed", "cancelled"}
                             and (ref_match(p) or name_match(p))]
                if len(plausible) == 1:
                    order = plausible[0]
                    invoice_id = old_invoice["record_id"]
                    if (draft_debits.get(order["record_id"]) == {row["source_id"]}
                            and order["record_id"] not in occupied and invoice_id not in reserved_targets
                            and len({ref for target in (order, old_invoice) if (ref := _ref(target.get("reference")))}) <= 1
                            and not ref_conflict(order) and not ref_conflict(old_invoice)
                            and not _different_loans(row["merchant"], order.get("counterparty"))
                            and order.get("linked_invoice_id") in (None, invoice_id)
                            and not any(p is not order and p.get("linked_invoice_id") == invoice_id
                                        and p.get("payment_state") not in {"failed", "cancelled"} for p in payments)
                            and not any(b is not existing and b.get("linked_invoice_id") == invoice_id for b in booked)):
                        choice = option(order, old_invoice)
                        choice["record"]["linked_invoice"] = existing.get("linked_invoice") or _link(old_invoice)
                        choice["update_existing"] = True
                        entry.update(status="needs_review", reason="existing_booking_order",
                                     options=[choice], candidates=[display(order)])
            if (review is not None and entry["status"]=="already_imported"
                    and _usable(existing) and existing.get("source")==source
                    and existing.get("source_user_alias")==ACTOR
                    and not existing.get("linked_invoice_id")
                    and (not existing.get("linked_payment_id") or
                         old_order and not old_order.get("linked_invoice_id") and _usable(old_order)
                         and old_order.get("source")==bank and old_order.get("amount_minor")==amount)):
                effective_ref=reference or old_reference
                candidates=[]
                for invoice in invoices:
                    if (invoice["record_id"] in occupied or not _usable(invoice)
                        or invoice.get("source") not in {bank,"kivra","amex-pdf"}
                        or invoice.get("invoice_state")=="cancelled" or invoice.get("amount_minor")!=amount
                        or invoice.get("currency")!=row["currency"] or not _near(invoice,day,7)
                        or any(p.get("linked_invoice_id")==invoice["record_id"]
                               and p.get("payment_state") not in {"cancelled","failed"} for p in payments)):
                        continue
                    target_ref=_ref(invoice.get("reference"))
                    ref_ok=bool(effective_ref and effective_ref==target_ref)
                    if effective_ref and target_ref and not ref_ok:continue
                    name_ok=_recipient_match(row["merchant"],invoice.get("counterparty"),bank=bank)
                    if not (ref_ok or name_ok):continue
                    record={"record_type":"booked_transaction","source_record_id":source_id,
                        "observed_at":observed.isoformat(),"evidence_kind":"statement_import",
                        "counterparty":row["merchant"],"amount_minor":amount,"currency":row["currency"],
                        "reference":effective_ref,"direction":"out","payment_state":"booked",
                        "booked_date":day.isoformat(),"match_state":"linked","linked_invoice":_link(invoice)}
                    targets=[invoice["record_id"]]
                    if old_order:
                        record["linked_payment"]=_link(old_order);targets.append(old_order["record_id"])
                    option={"targets":targets,"record":record,"update_existing":True,
                        "matches":[{k:invoice.get(k) for k in ("record_type","source","counterparty",
                            "amount_minor","currency","reference","invoice_due_date","payment_state","invoice_state","account_id")}],
                        "evidence":"reference" if ref_ok else name_ok}
                    candidates.append(option)
                if candidates:
                    entry["status"]="needs_review"
                    entry["reason"]="existing_booking_invoice"
                    entry["candidates"]=[c["matches"][0] for c in candidates[:25]]
                    entry["candidates_truncated"]=len(candidates)>25
                    if len(candidates)<=25:entry["options"]=candidates
                    if len(candidates)==1 and candidates[0]["evidence"]=="reference":
                        option=candidates[0]
                        proposals.append((set(option["targets"]),option["record"],"matched_invoice",entry,option))
                        continue
            counts[entry["status"]] += 1
            continue
        # An independently imported booking with the same cash evidence
        # could be the same transaction. Do not introduce a second settlement.
        if any(r.get("amount_minor")==amount and r.get("booked_date")==day.isoformat()
               and r.get("direction")=="out" and r.get("currency")==row["currency"]
               and not (r.get("source")==source and r.get("source_user_alias")==ACTOR
                        and (_different_loans(row["merchant"],r.get("counterparty"))
                             or (str(r.get("source_record_id","")).startswith(alias+":")
                                 and r["source_record_id"]!=source_id)))
               for r in booked):
            entry["reason"] = "possible_duplicate"
            counts["needs_review"] += 1
            continue

        nearby_payments = [p for p in payments if same_amount(p) and _near(p,day,7)
                           and p.get("payment_state") not in {"cancelled","failed"}]
        # Include plausible but untrusted/other-bank candidates when deciding
        # ambiguity; they must not be silently ignored to manufacture a match.
        plausible_payments = [p for p in nearby_payments if ref_match(p) or name_match(p)]
        eligible_payments = [p for p in plausible_payments if p.get("source")==bank
            and (p.get("payment_state")=="scheduled" or p["record_id"] in executed_without_entry)
            and _usable(p) and not ref_conflict(p)
            and (ref_match(p) or (p.get("bank_payment_date") and
                 _booking_day_matches(day,date.fromisoformat(p["bank_payment_date"]))))]
        nearby_invoices = [i for i in invoices if same_amount(i) and _near(i,day,7)
                           and i.get("invoice_state")!="cancelled"]
        plausible_invoices = [i for i in nearby_invoices if ref_match(i) or name_match(i)]
        eligible_invoices = [i for i in plausible_invoices if i.get("source") in {bank,"kivra","amex-pdf"}
                             and _usable(i) and ref_match(i)]
        if review is not None:
            entry["candidates"] = [display(p) for p in (nearby_payments+nearby_invoices)[:25]]
            entry["candidates_truncated"] = len(nearby_payments)+len(nearby_invoices)>25
            manual = []
            def blocked_payment(p):
                if p.get("source")!=bank:return "other_bank"
                if p["record_id"] in occupied:return "already_settled"
                manual_unknown=(bank=="nordea" and _status_only_unknown_order(p)
                    and (name_match(p) or ref_match(p)) and p.get("bank_payment_date")
                    and _booking_day_matches(day,date.fromisoformat(p["bank_payment_date"])))
                if p.get("payment_state") == "draft":
                    if ref_conflict(p):return "reference_conflict"
                    debits = draft_debits.get(p["record_id"], set())
                    if row["source_id"] not in debits:return "unsigned_order"
                    if len(debits) > 1:return "multiple_bookings"
                    if len(plausible_payments) != 1:return "multiple_plausible_orders"
                    if len(plausible_invoices) > 1:return "invoice_link_review"
                elif p.get("payment_state")!="scheduled" and p["record_id"] not in executed_without_entry and not manual_unknown:
                    return "unsigned_order"
                if not _usable(p) and not manual_unknown:return "untrusted_order"
                if ref_conflict(p):return "reference_conflict"
                if _different_loans(row["merchant"],p.get("counterparty")):return "different_loan"
                if p.get("linked_invoice_id"):
                    target=by_id.get(p["linked_invoice_id"])
                    if not target:return "linked_invoice_missing"
                    if target["record_id"] in occupied:return "already_settled"
                    if not _usable(target) or target.get("invoice_state")=="cancelled":return "linked_invoice_review"
                    if not same_amount(target) or ref_conflict(target):return "linked_invoice_conflict"
                return None
            for candidate,p in zip(entry["candidates"],nearby_payments):
                candidate["blocked_reason"]=blocked_payment(p)
            # A human may confirm the correct same-amount/date candidate
            # even if the bank abbreviates its recipient. Still require the
            # same plan/bank, usable records, no conflicting OCR and no
            # duplicate settlement or unaccounted linked payment.
            for p in nearby_payments:
                if blocked_payment(p):
                    continue
                if p["record_id"] in executed_without_entry and not (ref_match(p) or name_match(p)):
                    continue
                linked=p.get("linked_invoice_id")
                if linked:
                    i=by_id.get(linked)
                    if (not i or i["record_type"]!="invoice" or not _usable(i)
                            or i.get("invoice_state")=="cancelled" or not same_amount(i)
                            or ref_conflict(i) or linked in occupied):
                        continue
                    manual.append(option(p,i))
                elif plausible_invoices:
                    for i in plausible_invoices:
                        if (i.get("source") in {bank,"kivra","amex-pdf"} and _usable(i)
                                and not ref_conflict(i) and i["record_id"] not in occupied
                                and not any(q.get("linked_invoice_id")==i["record_id"] for q in payments
                                            if q["record_id"]!=p["record_id"]
                                            and q.get("payment_state") not in {"cancelled","failed"})):
                            manual.append(option(p,i))
                else:
                    # Known different recipients with an equal amount are
                    # not a reason to block a strong payment match.
                    if not nearby_invoices or (name_match(p) and all(
                            i.get("counterparty") and not name_match(i) and not ref_match(i)
                            for i in nearby_invoices)):
                        manual.append(option(p,None))
            if not nearby_payments or not plausible_payments:
                for i in nearby_invoices:
                    if (i.get("source") in {bank,"kivra","amex-pdf"} and _usable(i)
                            and (not nearby_payments or (name_match(i) and ref_match(i)))
                            and not ref_conflict(i) and i["record_id"] not in occupied
                            and not any(p.get("linked_invoice_id")==i["record_id"] for p in payments
                                        if p.get("payment_state") not in {"cancelled","failed"})):
                        manual.append(option(None,i))
            if len(manual)<=25 and not entry["candidates_truncated"]:
                entry["options"]=manual
            entry["reason"]="candidate_review" if entry["options"] else "no_safe_candidate"
            if not entry["options"] and len(entry["candidates"])==1:
                entry["reason"]=entry["candidates"][0].get("blocked_reason") or entry["reason"]

        payment = invoice = None
        if len(eligible_payments)==1 and len(plausible_payments)==1:
            payment = eligible_payments[0]
            linked = payment.get("linked_invoice_id")
            if linked:
                invoice = by_id.get(linked)
                if (not invoice or invoice["record_type"]!="invoice" or not _usable(invoice)
                        or invoice.get("invoice_state")=="cancelled" or ref_conflict(invoice)
                        or invoice.get("amount_minor")!=amount
                        or any(i["record_id"]!=linked for i in plausible_invoices)):
                    counts["needs_review"] += 1
                    continue
            elif plausible_invoices:
                # A uniquely identified signed order and an equally unique
                # same-recipient, same-amount invoice can be offered for review.
                # Without OCR the user must still confirm the invoice link.
                if len(plausible_invoices)!=1 or len(eligible_invoices)!=1:
                    entry["reason"]="invoice_link_review"
                    counts["needs_review"] += 1
                    continue
                invoice = eligible_invoices[0]
                if any(p.get("linked_invoice_id")==invoice["record_id"] for p in payments
                       if p["record_id"]!=payment["record_id"] and p.get("payment_state") not in {"cancelled","failed"}):
                    counts["needs_review"] += 1
                    continue
        elif (len(eligible_invoices)==1 and len(plausible_invoices)==1
              and (not nearby_payments or (not plausible_payments and name_match(eligible_invoices[0])))
              and not any(p.get("linked_invoice_id")==eligible_invoices[0]["record_id"]
                          for p in payments if p.get("payment_state") not in {"cancelled","failed"})):
            invoice = eligible_invoices[0]
        else:
            if len(plausible_payments)>1:
                entry["reason"]="multiple_plausible_orders"
            elif len(plausible_payments)==1 and not eligible_payments and entry["reason"]=="candidate_review":
                entry["reason"]=("review_booked_draft" if plausible_payments[0].get("payment_state")=="draft"
                                     else "booking_date_or_status")
            entry["status"]="needs_review" if nearby_payments or plausible_invoices or entry["options"] else "unmatched"
            counts["needs_review" if nearby_payments or plausible_invoices else "unmatched"] += 1
            continue
        targets = {r["record_id"] for r in (payment, invoice) if r is not None}
        if targets & occupied:
            entry["reason"]="already_settled"
            counts["needs_review"] += 1
            continue
        proposed = option(payment,invoice)
        record = proposed["record"]
        proposals.append((targets,record,"matched_payment" if payment else "matched_invoice",entry,proposed))
    target_counts = Counter(target for targets, _, _, _, _ in proposals for target in targets)
    records = []
    for targets, record, kind, entry, proposed in proposals:
        if any(target_counts[target]>1 for target in targets):
            entry["reason"]="multiple_bookings"
            counts["needs_review"] += 1
            continue
        entry["status"]=kind
        entry["reason"]=proposed["evidence"]
        entry["options"]=[proposed]
        counts[kind] += 1
        records.append(record)
    return records, dict(counts)


def _bound_account(session, plan_id):
    if session is None:
        raise ValueError("BANKING_CONNECT_REQUIRED")
    aliases = [alias for alias, target in session.get("balance_bindings",{}).items() if target==plan_id]
    accounts = [a for a in session["accounts"] if a["alias"] in aliases and a["kind"]=="bank"]
    if len(aliases)!=1 or len(accounts)!=1:
        raise ValueError("BANKING_RECONCILE_BINDING_REQUIRED")
    return accounts[0]


def reconcile_account(client, database, session, plan_alias, *, days=90, prepare=False):
    """Read-only default. --prepare saves an expiring local import preview."""
    with database.session() as db:
        plan = db.scalar(select(Account).where(Account.alias==plan_alias))
        if plan is None:
            raise ValueError("BANKING_BALANCE_PLAN_MISSING")
        plan_id = plan.id
    account = _bound_account(session,plan_id)
    now = datetime.now(timezone.utc)
    if datetime.fromisoformat(session["valid_until"]) <= now:
        raise ValueError("BANKING_SESSION_EXPIRED")
    today = now.astimezone(STOCKHOLM).date()
    raw = client.transactions(account,date_from=today-timedelta(days=days),date_to=today)
    payload = adapt_transactions(raw,alias=account["alias"],kind=account["kind"],currency=account["currency"])
    observed = datetime.now(timezone.utc)
    with database.session() as db:
        revision = db.get(ImportRevision,1).revision
        current = [{**r.data,"conflicted":r.conflicted} for r in db.scalars(
            select(CurrentRecord).where(CurrentRecord.account_id==plan_id))]
        records,counts = match_bookings(payload["transactions"],current,alias=account["alias"],
                                       plan_id=plan_id,observed=observed,bank=session.get("bank","seb"))
        report = {"result":"BANKING_RECONCILE_PREVIEW","fetched":len(raw),
                  "accepted":len(payload["transactions"]),"references":sum(bool(r.get("payment_reference")) for r in payload["transactions"]),
                  **counts,"preview_id":None}
        if prepare and records:
            # One bounded batch. Do not silently truncate eligible matches.
            if len(records)>2000:
                raise ValueError("BANKING_RECONCILE_TOO_MANY")
            stamp = observed.isoformat()
            batch = {"schema_version":"1","batch_id":"enable-banking-reconcile-"+str(uuid4()),
                     "source":"enable-banking-"+session.get("bank","seb"),"source_user_alias":ACTOR,"captured_at":stamp,
                     "parser_version":PARSER,"data_classification":"private","collections":[{
                         "view_type":"booked_transactions","observed_at":stamp,
                         "scope":{"source_account_alias":account["alias"]},
                         "coverage":{"state":"partial","rows_observed":len(records),
                                     "displayed_total":None,"pagination_state":"unknown",
                                     "reason":"Only uniquely matched booked entries; not a full statement."},
                         "records":records}]}
            preview = _preview_in_session(db,batch,plan_id,ACTOR,confirm_account_mapping=True)
            if preview["revision"]!=revision or preview["counts"]["new"]!=len(records):
                raise ValueError("BANKING_RECONCILE_STALE")
            report["preview_id"] = preview["preview_id"]
        return report


def commit_reconciliation(database, preview_id, session):
    """Commit exactly the separately prepared, still-current preview."""
    with database.session() as db:
        preview = db.get(ImportPreview,preview_id)
        if (preview is None or preview.actor!=ACTOR or preview.payload.get("parser_version")!=PARSER
                or session is None or preview.payload.get("source")!="enable-banking-"+session.get("bank","seb")):
            raise ValueError("BANKING_RECONCILE_PREVIEW_INVALID")
        account = _bound_account(session,preview.account_id)
        if any(c["scope"]["source_account_alias"]!=account["alias"] for c in preview.payload["collections"]):
            raise ValueError("BANKING_RECONCILE_BINDING_CHANGED")
        receipt = _commit_in_session(db,preview_id,ACTOR)
        return {"result":"BANKING_RECONCILE_COMMITTED","counts":receipt["counts"],"replayed":receipt["replayed"]}
