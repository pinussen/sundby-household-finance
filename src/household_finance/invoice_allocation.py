"""Read-model allocation of invoice obligations independent of intake plan.

Storage scopes and original bank evidence remain unchanged. A source
inbox is not evidence of the account that will pay. Only a confirmed
existing link or a unique full reference match to a signed/settled bank
payment can allocate an intake invoice to a plan.
"""
from collections import defaultdict, Counter
from copy import deepcopy
from datetime import date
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


def project(plans):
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
        # The original intake scope remains in storage for Edge identity
        # and re-imports, but is no longer a debit-account forecast.
        result[pid]["records"]=[r for r in result[pid]["records"] if r["record_id"]!=rid]
        inbox.append({**row,"account_id":INBOX})
        assignments[rid]={"kind":"unassigned","plan_id":None,"intake_plan_id":pid}
    return result,inbox,assignments


def mark_overview(overview,assignments):
    for invoice in overview.get("invoices",[]):
        assignment=assignments.get(invoice["record_id"])
        if assignment:invoice["allocation"]=assignment
    return overview
