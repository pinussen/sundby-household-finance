"""Read-model allocation of invoice obligations independent of intake plan.

Storage scopes and original bank evidence remain unchanged. A source
inbox is not evidence of the account that will pay. Only a confirmed
existing link or a unique full reference match to a signed/settled bank
payment can allocate an intake invoice to a plan.
"""
from collections import defaultdict, Counter
from copy import deepcopy
from datetime import date, timedelta
import unicodedata
import re
from .invoice_identity import canonical_invoices, _safe
from .bank_reconcile import _recipient_match, _usable

INBOX="unassigned"
BANKS={"seb","nordea"}
LINK_FIELDS=("linked_invoice_id","linked_payment_id","recurring_rule_id","linked_mandate_id")


def _intake(row):
    return (row.get("record_type")=="invoice" and row.get("data_classification")=="private"
            and (row.get("source") in {"kivra","amex-pdf"} or
                 row.get("source") in BANKS and str(row.get("source_record_id","")).startswith("local-extension-")))


def _payment(row):
    return (row.get("record_type")=="payment" and row.get("source") in BANKS
            and row.get("evidence_kind")=="bank_ui" and row.get("direction")=="out"
            and row.get("payment_state") in {"scheduled","booked"} and _usable(row)
            and not row.get("linked_invoice_id"))


def _reference(row):
    value=row.get("reference")
    return value if isinstance(value,str) and re.fullmatch(r"[0-9]{5,40}",value) else None


def _matches(invoice,payment):
    if (not _safe(invoice) or invoice.get("invoice_state")=="cancelled"
            or not _payment(payment)
            or not _reference(invoice) or _reference(invoice)!=_reference(payment)
            or invoice.get("amount_minor")!=payment.get("amount_minor")
            or invoice.get("currency")!=payment.get("currency")
            or invoice.get("source_user_alias")!=payment.get("source_user_alias")):
        return False
    if invoice.get("source") in BANKS and invoice["source"]!=payment["source"]:
        return False
    if not _recipient_match(invoice.get("counterparty"),payment.get("counterparty"),bank=payment["source"]):
        return False
    due=invoice.get("invoice_due_date") or invoice.get("bank_payment_date")
    day=payment.get("bank_payment_date")
    return bool(due and day and abs((date.fromisoformat(due)-date.fromisoformat(day)).days)<=7)


def _merchant_key(row):
    """Exact payer/source/name scope. Do not generalize numeric identifiers."""
    name=" ".join(unicodedata.normalize("NFKC",row.get("counterparty") or "").casefold().split())
    if len(name)<4 or name in {"okänd mottagare","unknown","okänd"}:
        return None
    if not row.get("source_user_alias"):return None
    return (row.get("source"),row["source_user_alias"],name)


def _learn(plans, invoices, related, as_of, verified_plans):
    """Require two distinct paid bills, not two observations of one bill.

    A conflicting past payment suppresses inference. Only existing explicit
    links to trusted booked bank transactions count; signed orders alone
    do not teach future account preference.
    """
    learned=defaultdict(list)
    for rid,(pid,invoice) in invoices.items():
        key=_merchant_key(invoice)
        if not key or not _safe(invoice) or invoice.get("invoice_state")=="cancelled":continue
        connected=[r for r in related[rid] if r.get("record_type")=="payment"]
        bookings=[r for r in related[rid] if r.get("record_type")=="booked_transaction"]
        for p in connected:
            bookings.extend(r for r in related[p["record_id"]] if r.get("record_type")=="booked_transaction")
        bookings={r["record_id"]:r for r in bookings}
        valid=[]
        for r in bookings.values():
            if (not _usable(r) or r.get("payment_state")!="booked" or r.get("direction")!="out"
                    or r.get("evidence_kind")!="statement_import"
                    or r.get("source") not in {"enable-banking-seb","enable-banking-nordea"}
                    or r.get("account_id")!=pid or r.get("amount_minor")!=invoice.get("amount_minor")):continue
            # Verify the booking belongs to the currently bound physical account.
            alias=verified_plans.get(pid)
            try:day=date.fromisoformat(r["booked_date"])
            except (KeyError,ValueError,TypeError):continue
            if as_of-timedelta(days=365)<=day<=as_of:
                verified=bool(alias and str(r.get("source_record_id","")).startswith(alias+":"))
                valid.append((day,verified))
        if len(valid)==1:
            day,verified=valid[0]
            learned[key].append((pid if verified else None,day,rid))
        elif valid:
            learned[key].append((None,max(d for d,_ in valid),rid))
    return learned


def project(plans, *, as_of=None, verified_plans=None):
    """Return copied plan bundles and a virtual, unallocated invoice inbox.

    Do not move stored records, mint synthetic payment evidence or silently
    rewrite existing reviewed links. Projection is recomputed each read.
    """
    result={pid:{**bundle,"records":canonical_invoices(bundle["records"])} for pid,bundle in plans.items()}
    invoices={}
    related=defaultdict(list)
    payments=[]
    for pid,bundle in result.items():
        for row in bundle["records"]:
            if row.get("record_type")=="invoice":invoices[row["record_id"]]=(pid,row)
            for field in LINK_FIELDS:
                if row.get(field):related[row[field]].append(row)
            if _payment(row):payments.append((pid,row))
    # A user-reviewed foreign invoice link is explicit account evidence.
    # Move only the read model, preserving the original Edge inbox identity.
    for rid,(pid,invoice) in list(invoices.items()):
        if not _intake(invoice):continue
        connected=related[rid]
        if not connected or any(invoice.get(k) for k in LINK_FIELDS):continue
        targets={r.get("account_id") for r in connected}
        if len(targets)!=1 or pid in targets:continue
        target=next(iter(targets))
        if target not in result:continue
        # A confirmed historical link survives consent expiry or rebinding.
        # The private, revision-bound bank review verified the physical
        # account when it created this exact booked entry.
        if not all(r.get("record_type")=="booked_transaction"
                and r.get("source") in {"enable-banking-seb","enable-banking-nordea"}
                and r.get("source_user_alias")=="local-enable-banking-reconcile"
                and r.get("evidence_kind")=="statement_import" and r.get("payment_state")=="booked"
                and r.get("match_state")=="linked" and r.get("direction")=="out"
                and r.get("amount_minor")==invoice.get("amount_minor")
                and _usable(r) and re.fullmatch(r"(?:seb|nordea)-bank-[a-f0-9]{32}:.+",str(r.get("source_record_id","")))
                and str(r["source_record_id"]).startswith(r["source"].removeprefix("enable-banking-")+"-")
                for r in connected):continue
        if len(connected)!=1:continue
        moved={**invoice,"account_id":target}
        result[pid]["records"]=[r for r in result[pid]["records"] if r["record_id"]!=rid]
        result[target]["records"].append(moved)
        invoices[rid]=(target,moved)
    learned=_learn(result,invoices,related,as_of,verified_plans or {}) if as_of else {}
    candidates={}
    for rid,(pid,invoice) in invoices.items():
        if not _intake(invoice) or related[rid] or any(invoice.get(k) for k in LINK_FIELDS):continue
        candidates[rid]=[(target,p) for target,p in payments if _matches(invoice,p)]
    usage=Counter(p["record_id"] for matches in candidates.values() for _,p in matches)
    inbox=[]
    assignments={}
    for rid,(pid,row) in invoices.items():
        if not _intake(row):
            continue
        if related[rid] or any(row.get(k) for k in LINK_FIELDS):
            # Preserve the complete graph if anything is already linked.
            # Only trusted debit evidence warrants the confirmed label.
            confirmed=any(r.get("direction","out")=="out" and r.get("payment_state") in {"scheduled","booked"}
                and r.get("record_type") in {"payment","booked_transaction"} and _usable(r) for r in related[rid])
            assignments[rid]={"kind":"confirmed" if confirmed else "review","plan_id":pid}
            continue
        matches=candidates.get(rid,[])
        if len(matches)==1 and usage[matches[0][1]["record_id"]]==1:
            target,payment=matches[0]
            moved={**row,"account_id":target}
            payment["linked_invoice_id"]=rid
            payment["match_state"]="linked"
            result[pid]["records"]=[r for r in result[pid]["records"] if r["record_id"]!=rid]
            result[target]["records"].append(moved)
            assignments[rid]={"kind":"reference_match","plan_id":target}
            continue
        # Learn only from two separate booking dates and one verified debit
        # plan. A real match above always wins. No synthetic payment is added.
        history=learned.get(_merchant_key(row),[])
        if (not matches and _safe(row) and row.get("invoice_state")!="cancelled"
                and len({d for _,d,_ in history})>=2 and len({p for p,_,_ in history})==1
                and all(p is not None for p,_,_ in history)
                and not row.get("bank_payment_date")
                and row.get("payment_state") in {None,"unknown","not_scheduled"}
                and not any(p.get("amount_minor")==row.get("amount_minor") and
                    _recipient_match(row.get("counterparty"),p.get("counterparty"),bank=p.get("source"))
                    for _,p in payments)):
            target=history[0][0]
            moved={**row,"account_id":target,"allocation_estimated":True}
            result[pid]["records"]=[r for r in result[pid]["records"] if r["record_id"]!=rid]
            result[target]["records"].append(moved)
            assignments[rid]={"kind":"learned","plan_id":target,"evidence_count":len(history)}
            continue
        # The original intake scope remains in storage for Edge identity
        # and re-imports, but is no longer a debit-account forecast.
        result[pid]["records"]=[r for r in result[pid]["records"] if r["record_id"]!=rid]
        inbox.append({**row,"account_id":INBOX})
        assignments[rid]={"kind":"unassigned","plan_id":None,"intake_plan_id":pid}
    return result,inbox,assignments


def mark_overview(overview,assignments):
    for key in ("invoices","status_rows"):
        for invoice in overview.get(key,[]):
            assignment=assignments.get(invoice["record_id"])
            if assignment:invoice["allocation"]=assignment
    return overview
