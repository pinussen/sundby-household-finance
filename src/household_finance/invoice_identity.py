"""Logical invoice identities over immutable source observations.

Do not rewrite source IDs: existing payment links must remain resolvable.
Only uniquely compatible observations in the same explicitly selected
plan may share a logical invoice. Ambiguous or conflicting evidence stays
separate and is flagged. This projection is independent of import order.
"""
from collections import defaultdict
from copy import deepcopy
import re
import unicodedata

BANKS={"seb","nordea"}
SOURCES=BANKS|{"kivra","amex-pdf"}


def _name(value):
    return " ".join(unicodedata.normalize("NFKC",value or "").casefold().split())


def _amex(value):
    return bool(re.fullmatch(r"american express(?: [0-9]{4}/[0-9]{2,6})?",_name(value)))


def _ref(value):
    return value if isinstance(value,str) and re.fullmatch(r"[0-9]{5,40}",value) else None


def _safe(row):
    return (row.get("source") in SOURCES and row.get("data_classification")=="private"
            and bool(row.get("account_id") and row.get("record_id") and row.get("source_record_id"))
            and row.get("currency")=="SEK" and type(row.get("amount_minor")) is int
            and row["amount_minor"]>0 and not row.get("conflicted")
            and row.get("match_state")!="needs_review"
            and not (set(row.get("warnings",[]))-{"UNKNOWN_STATUS"})
            and (not row.get("needs_review") or set(row.get("warnings",[]))=={"UNKNOWN_STATUS"}))


def _compatible(a,b):
    if (not _safe(a) or not _safe(b) or a["source"]==b["source"]
            or a["account_id"]!=b["account_id"] or a["amount_minor"]!=b["amount_minor"]
            or a.get("invoice_state")=="cancelled" or b.get("invoice_state")=="cancelled"):
        return False
    ad,bd=a.get("invoice_due_date"),b.get("invoice_due_date")
    if ad and bd and ad!=bd:
        return False
    ar,br=_ref(a.get("reference")),_ref(b.get("reference"))
    if ar and br and ar!=br:
        return False
    an,bn=_name(a.get("counterparty")),_name(b.get("counterparty"))
    same_issuer=bool(an and an==bn and an!="okänd mottagare")
    amex_pair=(_amex(an) and _amex(bn) and "amex-pdf" in {a["source"],b["source"]}
               and bool({a["source"],b["source"]}&BANKS))
    if ar and ar==br and (same_issuer or amex_pair):
        return True
    # Without a shared OCR, only a known issuer-document/bank pair with
    # exact due date and full amount is eligible. A bank payment date is
    # not a due date. No general fuzzy amount-only matching.
    return bool(amex_pair and ad and ad==bd and not (ar and br))


def canonical_invoices(records):
    rows=[deepcopy(row) for row in records]
    invoices={r["record_id"]:r for r in rows if r.get("record_type")=="invoice"
              and r.get("record_id")}
    buckets=defaultdict(list)
    for rid,row in invoices.items():
        if _safe(row):
            buckets[(row["account_id"],row["amount_minor"])].append(rid)
    edges=defaultdict(set)
    for ids in buckets.values():
        for n,i in enumerate(ids):
            for k in ids[n+1:]:
                if _compatible(invoices[i],invoices[k]):
                    edges[i].add(k);edges[k].add(i)
    aliases,merged,seen={}, {},set()
    for start in sorted(edges):
        if start in seen:continue
        group=set();todo=[start]
        while todo:
            i=todo.pop()
            if i in group:continue
            group.add(i);todo.extend(edges[i]-group)
        seen.update(group)
        candidates=[invoices[i] for i in sorted(group)]
        # No transitive guessing: all pairs must agree, no multiple
        # records from the same source, and no competing invoice.
        if (len({r["source"] for r in candidates})!=len(candidates)
                or any(not _compatible(a,b) for n,a in enumerate(candidates) for b in candidates[n+1:])):
            for r in candidates:
                r["warnings"]=sorted(set(r.get("warnings",[]))|{"INVOICE_IDENTITY_AMBIGUOUS"})
                r["needs_review"]=True
            continue
        # Bank observations own payment status. Issuer documents can
        # supply missing OCR/due date, never overwrite a bank status.
        bank=[r for r in candidates if r["source"] in BANKS]
        chosen=max(bank or candidates,key=lambda r:(r.get("observed_at") or "",r["record_id"]))
        canonical=deepcopy(chosen)
        for field in ("reference","invoice_due_date"):
            if not canonical.get(field):
                values={r[field] for r in candidates if r.get(field)}
                if len(values)==1:canonical[field]=values.pop()
        canonical["invoice_sources"]=[{"source":r["source"],"record_id":r["record_id"],
            "observed_at":r.get("observed_at")} for r in candidates]
        canonical["bank_payment_dates_observed"]=sorted({r["bank_payment_date"] for r in candidates if r.get("bank_payment_date")})
        merged[chosen["record_id"]]=canonical
        aliases.update({i:chosen["record_id"] for i in group})
    result=[]
    for row in rows:
        rid=row.get("record_id")
        if rid in aliases:
            if aliases[rid]!=rid:continue
            row=merged[rid]
        if row.get("linked_invoice_id") in aliases:
            row["linked_invoice_id"]=aliases[row["linked_invoice_id"]]
        result.append(row)
    return result
