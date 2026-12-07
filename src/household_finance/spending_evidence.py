"""Read-only spending enrichment from confirmed bank reconciliation.

Only the exact bank account + provider entry identity may join the two
views. Never infer a settlement by matching amount and date alone.
Classifying an invoice as settled does not establish that its full
payment is consumption (loans, investments, and credit card bills).
"""
from collections import defaultdict
import re
import unicodedata

from sqlalchemy import select
from .import_models import CurrentRecord
from .models import Account
from .invoice_identity import canonical_invoices


def _name(value):
    return " ".join(unicodedata.normalize("NFKC",value or "").casefold().split())


def _trusted(row, *, invoice=False):
    return (row.get("data_classification")=="private" and not row.get("conflicted")
            and row.get("match_state")!="needs_review" and row.get("source_record_id")
            and row.get("currency")=="SEK"
            and (not row.get("needs_review") or
                 invoice and set(row.get("warnings",[]))=={"UNKNOWN_STATUS"}))


def _known_kind(name):
    """Bounded, conservative household counterparty rules, not fuzzy names."""
    name=_name(name)
    if re.fullmatch(r"american express(?: [0-9]{4}/[0-9]{2,6})?",name):
        return "card_payment", "Kreditkort"
    if re.fullmatch(r"lån [0-9]{6,20}",name):
        return None, "Lån"
    if re.fullmatch(r"prezero recycling ab(?:\s*(?:\|\s*|\s+)bg(?:\s+[0-9]{3,4}-[0-9]{4})?)?",name):
        return "purchase","Avfall och återvinning"
    if re.fullmatch(r"folksam(?: ömsesidig sakförsäkring)?",name):
        return "purchase","Försäkring"
    return None,None


def _bank_alias(alias):
    match=re.fullmatch(r"(seb|nordea)-(bank|card)-([a-f0-9]{32,64})",alias)
    if not match:
        return None
    return match[1],match[2],match[3]


def evidence_for_month(session, spending_rows, accounts):
    needed={}
    for tx,acct in spending_rows:
        bank=_bank_alias(acct.alias)
        if tx.transport=="enable-banking" and bank and bank[1]=="bank" and tx.amount_minor<0:
            needed[("enable-banking-"+bank[0],acct.alias+":"+tx.source_id)]=(tx,acct)
    result,labels={},{}
    if not needed:
        return result,labels
    # Retain exact identity and plan provenance; never pick a duplicate
    # source entry mapped to more than one plan.
    matches=defaultdict(list)
    plan_ids=set()
    for rec in session.scalars(select(CurrentRecord).where(CurrentRecord.record_type=="booked_transaction")):
        row=rec.data
        key=(row.get("source"),row.get("source_record_id"))
        if key in needed:
            matches[key].append({**row,"conflicted":rec.conflicted})
            plan_ids.add(rec.account_id)
    if not plan_ids:
        return result,labels
    current=defaultdict(list)
    for rec in session.scalars(select(CurrentRecord).where(CurrentRecord.account_id.in_(plan_ids),
                        CurrentRecord.record_type.in_(["invoice","payment","booked_transaction"]))):
        current[rec.account_id].append({**rec.data,"conflicted":rec.conflicted})
    normalized={plan:{r["record_id"]:r for r in canonical_invoices(rows)}
                for plan,rows in current.items()}
    plan_names={p.id:p.alias for p in session.scalars(select(Account).where(Account.id.in_(plan_ids)))}
    account_plans=defaultdict(set)
    for key, candidates in matches.items():
        tx,acct=needed[key]
        if len(candidates)!=1:
            continue
        row=candidates[0]
        if (not _trusted(row) or row.get("source_user_alias")!="local-enable-banking-reconcile"
            or row.get("evidence_kind")!="statement_import" or row.get("direction")!="out"
            or row.get("payment_state")!="booked" or row.get("amount_minor")!=-tx.amount_minor
            or row.get("booked_date")!=tx.booked_on.isoformat() or row.get("currency")!=tx.currency):
            continue
        plan=row["account_id"]
        records=normalized[plan]
        # Use the projected booking so invoice aliases are redirected.
        row=records.get(row["record_id"],row)
        payment=records.get(row.get("linked_payment_id"))
        invoice=records.get(row.get("linked_invoice_id"))
        if payment:
            if (not _trusted(payment) or payment.get("direction")!="out"
                or payment.get("amount_minor")!=row["amount_minor"]
                or payment.get("payment_state") in {"cancelled","failed"}
                or (payment.get("payment_state")=="draft" and
                    (payment.get("source")!="nordea" or payment.get("evidence_kind")!="bank_ui"))
                or payment.get("source")!=key[0].removeprefix("enable-banking-")):
                continue
            linked=payment.get("linked_invoice_id")
            if linked and invoice and linked!=invoice["record_id"]:
                continue
            if linked and not invoice:
                invoice=records.get(linked)
                if invoice is None:
                    continue
        if row.get("linked_payment_id") and not payment:
            continue
        if row.get("linked_invoice_id") and not invoice:
            continue
        if invoice and (not _trusted(invoice,invoice=True)
                        or invoice.get("invoice_state")=="cancelled"
                        or invoice.get("amount_minor")!=row["amount_minor"]):
            continue
        if not (payment or invoice):
            continue
        account_plans[acct.id].add(plan)
        parties=[r.get("counterparty") for r in (row,payment,invoice) if r]
        parties.append(tx.merchant)
        decisions={_known_kind(name) for name in parties}-{(None,None)}
        kind,category=next(iter(decisions)) if len(decisions)==1 else (None,None)
        result[tx.id]={"plan":plan_names.get(plan),"invoice":bool(invoice),"payment":bool(payment),
                       "counterparty":(invoice or payment).get("counterparty"),
                       "reference":(invoice or payment).get("reference"),
                       "due_date":invoice.get("invoice_due_date") if invoice else None,
                       "event_type":kind,"category":category}
    for acct in accounts:
        bank=_bank_alias(acct.alias)
        if bank:
            short=bank[0].upper() if bank[0]=="seb" else "Nordea"
            kind="Konto" if bank[1]=="bank" else "Kort"
            plans=account_plans.get(acct.id,set())
            plan=plan_names.get(next(iter(plans))) if len(plans)==1 else None
            labels[acct.id]=short+" · "+(plan or kind+" "+bank[2][-4:])
    return result,labels


def display_alias(alias):
    bank=_bank_alias(alias)
    if not bank:
        return alias
    return ("SEB" if bank[0]=="seb" else "Nordea")+" · "+("Konto" if bank[1]=="bank" else "Kort")+" "+bank[2][-4:]
