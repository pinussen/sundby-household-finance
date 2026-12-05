"""Atomic reviewed Amex import, independent of source arrival order.

A spending transaction has one logical identity and can retain both PDF
and CSV observations. Existing CSV transactions are recognized lazily.
Ambiguous cross-format matches are never inserted as new purchases.
"""
from collections import defaultdict
from datetime import date
from hashlib import sha256
import json
import re
import unicodedata

from sqlalchemy import select, update

from .amex_pdf import invoice_batch
from .import_models import ImportRevision, CurrentRecord
from .import_service import _preview_in_session, _commit_in_session
from .invoice_identity import canonical_invoices
from .models import Account
from .spending import (AmexSourceObservation, FinancialAccount, SpendingTransaction,
                       SpendingRule, _event)

TRANSPORTS={"amex-csv","amex-pdf"}
CARD=re.compile(r"Amex -([0-9]{5}) \(([a-f0-9]{16}|pdf)\)")


def _merchant(value):
    # No substring or fuzzy similarity. Formatting and accents alone
    # may differ, but merchant words/digits must still agree.
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in unicodedata.normalize("NFKD",value.casefold())
                if not unicodedata.combining(c))))


def _dates(obs):
    return {date.fromisoformat(obs["booked_on"])} | (
        {date.fromisoformat(obs["processed_on"])} if obs.get("processed_on") else set())


def _minor(row):
    return _event(row)[1]


def _signature(row):
    return (row["booked_on"],row.get("processed_on"),row["merchant"],_minor(row),row["type"])


def _strong(a,b):
    if _minor(a)!=_minor(b) or not (_dates(a)&_dates(b)):
        return False
    if a["type"]==b["type"]=="card_payment":
        return True
    x,y=_merchant(a["merchant"]),_merchant(b["merchant"])
    return bool(x and x==y)


def _possible(a,b):
    return (_minor(a)==_minor(b)
            and any(abs((x-y).days)<=7 for x in _dates(a) for y in _dates(b)))


def _from_observation(obs):
    return {"source_id":obs.source_id,"transport":obs.transport,
            "booked_on":obs.transaction_date.isoformat(),
            "processed_on":obs.processed_date.isoformat() if obs.processed_date else None,
            "merchant":obs.merchant,"amount":_amount(obs.amount_minor),
            "currency":"SEK","type":obs.event_type}


def _amount(value):
    return ("-" if value<0 else "")+str(abs(value)//100)+"."+str(abs(value)%100).zfill(2)


def _from_legacy(tx):
    return {"source_id":tx.source_id,"transport":tx.transport,
            "booked_on":tx.booked_on.isoformat(),"processed_on":None,
            "merchant":tx.merchant,"amount":_amount(tx.amount_minor),
            "currency":tx.currency,"type":tx.event_type}


def _payloads(statement):
    cards=defaultdict(list)
    for row in statement["rows"]:
        cards[row["card"]].append({k:v for k,v in row.items() if k!="card"})
    return [{"version":1,"transport":"amex-pdf","account":{"alias":f"Amex -{card} (pdf)",
             "kind":"card","currency":"SEK"},"transactions":rows} for card,rows in sorted(cards.items())]


def _find_account(session,payload):
    alias=payload["account"]["alias"]
    match=CARD.fullmatch(alias)
    if not match:
        raise ValueError("AMEX_CARD_INVALID")
    accounts=[a for a in session.scalars(select(FinancialAccount).where(
        FinancialAccount.alias.like(f"Amex -{match[1]} (%)")))
        if CARD.fullmatch(a.alias)]
    if len(accounts)>1:
        raise ValueError("AMEX_CARD_AMBIGUOUS")
    acct=accounts[0] if accounts else None
    if acct and (acct.kind!="card" or acct.currency!="SEK"
        or (payload["transport"]=="amex-csv" and acct.alias!=alias and not acct.alias.endswith("(pdf)"))):
        raise ValueError("AMEX_CARD_AMBIGUOUS")
    return acct


def _card_plan(session,payload):
    transport=payload["transport"]
    if transport not in TRANSPORTS:
        raise ValueError("AMEX_FORMAT_INVALID")
    acct=_find_account(session,payload)
    existing={}
    persisted={}
    observations=defaultdict(list)
    if acct:
        existing={tx.id:tx for tx in session.scalars(select(SpendingTransaction).where(
            SpendingTransaction.account_id==acct.id))}
        for obs in session.scalars(select(AmexSourceObservation).where(
            AmexSourceObservation.account_id==acct.id)):
            if obs.transaction_id not in existing:
                raise ValueError("AMEX_SOURCE_INVALID")
            observations[obs.transaction_id].append(_from_observation(obs))
            persisted[(obs.transport,obs.source_id)]=obs.transaction_id
        for tx in existing.values():
            if tx.transport not in TRANSPORTS:
                raise ValueError("AMEX_CARD_AMBIGUOUS")
            if not observations[tx.id]:
                observations[tx.id].append(_from_legacy(tx))
    by_source={}
    for txid,views in observations.items():
        for view in views:
            key=(view["transport"],view["source_id"])
            if key in by_source and by_source[key][0]!=txid:
                raise ValueError("AMEX_SOURCE_INVALID")
            by_source[key]=(txid,view)
    rows=[]
    claimed=set()
    seen=set()
    # Resolve exact source identities first, so another distinct row
    # cannot consume a previously linked canonical transaction.
    for raw in payload["transactions"]:
        row={**raw,"transport":transport}
        if row["source_id"] in seen:
            raise ValueError("AMEX_REFERENCE_CONFLICT")
        seen.add(row["source_id"])
        direct=by_source.get((transport,row["source_id"]))
        if direct:
            txid,view=direct
            if _signature(view)!=_signature(row):
                raise ValueError("AMEX_REFERENCE_CONFLICT")
            if txid in claimed:
                raise ValueError("AMEX_REFERENCE_CONFLICT")
            claimed.add(txid)
            rows.append({"row":row,"action":"unchanged","target":txid})
        else:
            rows.append({"row":row,"action":"pending","target":None})
    for item in rows:
        if item["action"]!="pending":
            continue
        row=item["row"]
        # Other-source observations of the same card are potential
        # duplicates. Different known CSV references remain distinct.
        plausible={}
        for txid,views in observations.items():
            foreign=[v for v in views if v["transport"]!=transport]
            if not foreign:
                # A different PDF statement should not silently repeat
                # a purchase from another statement with overlapping dates.
                if transport=="amex-pdf" and any(_strong(row,v) for v in views):
                    plausible[txid]=False
                continue
            if any(_possible(row,v) for v in foreign):
                plausible[txid]=(any(_strong(row,v) for v in foreign)
                    and not any(v["transport"]==transport for v in views) and txid not in claimed)
        if not plausible:
            item["action"]="new"
        elif len(plausible)==1 and next(iter(plausible.values())):
            txid=next(iter(plausible))
            item.update(action="linked",target=txid)
            claimed.add(txid)
        else:
            item["action"]="conflict"
            item["candidates"]=[{"date":existing[i].booked_on.isoformat(),
                  "merchant":existing[i].merchant,"amount_minor":existing[i].amount_minor}
                  for i in sorted(plausible)[:10]]
    # Detect multiple new source rows which could target the same existing
    # purchase; do not make a choice merely because the CSV row came first.
    for item in rows:
        if item["action"]!="linked":
            continue
        if any(other is not item and other["action"]=="conflict"
               and any(_possible(other["row"],v) for v in observations[item["target"]] if v["transport"]!=transport)
               for other in rows):
            item["action"]="conflict"
    alias=acct.alias if acct else payload["account"]["alias"]
    if transport=="amex-csv" and alias.endswith("(pdf)"):
        alias=payload["account"]["alias"]
    return {"account":acct,"alias":alias,"existing":existing,"observations":observations,
            "persisted":persisted,"rows":rows}


def _public(plans):
    rows=[]
    for plan in plans:
        for item in plan["rows"]:
            row=item["row"]
            rows.append({"account":plan["alias"],"date":row["booked_on"],
                "processed_date":row.get("processed_on"),"merchant":row["merchant"],
                "amount_minor":_minor(row),"currency":"SEK","type":row["type"],
                "action":item["action"],"candidates":item.get("candidates",[])})
    counts={key:sum(r["action"]==key for r in rows) for key in ("new","linked","unchanged","conflict")}
    fingerprint=sha256(json.dumps([[p["alias"],p["account"].id if p["account"] else None,
        [(i["row"]["source_id"],i["action"],i["target"]) for i in p["rows"]]]
        for p in plans],ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    return {"rows":rows,"counts":counts,"fingerprint":fingerprint}


def _observe(session,account,tx,row):
    session.add(AmexSourceObservation(account_id=account.id,transaction_id=tx.id,
        source_id=row["source_id"],transport=row["transport"],
        transaction_date=date.fromisoformat(row["booked_on"]),
        processed_date=date.fromisoformat(row["processed_on"]) if row.get("processed_on") else None,
        merchant=row["merchant"],amount_minor=_minor(row),event_type=row["type"]))


def _apply(session,plans):
    rules=list(session.scalars(select(SpendingRule)))
    for plan in plans:
        account=plan["account"]
        if account is None:
            account=FinancialAccount(alias=plan["alias"],kind="card",currency="SEK")
            session.add(account);session.flush()
        elif account.alias!=plan["alias"]:
            account.alias=plan["alias"]
        for item in plan["rows"]:
            row=item["row"]
            tx=plan["existing"].get(item["target"])
            if item["action"]=="new":
                tx=SpendingTransaction(account_id=account.id,source_id=row["source_id"],
                    transport=row["transport"],booked_on=date.fromisoformat(row["booked_on"]),
                    merchant=row["merchant"],amount_minor=_minor(row),currency="SEK",
                    event_type=row["type"],category=next((r.category for r in rules
                        if r.merchant_pattern.casefold() in row["merchant"].casefold()),None))
                session.add(tx);session.flush()
            elif item["action"] in {"linked","unchanged"}:
                for prior in plan["observations"][tx.id]:
                    key=(prior["transport"],prior["source_id"])
                    if key not in plan["persisted"]:
                        _observe(session,account,tx,prior)
                        plan["persisted"][key]=tx.id
                if item["action"]=="linked" and row["transport"]=="amex-csv":
                    # CSV has a stable provider reference and richer
                    # merchant data. Keep the logical transaction ID and
                    # user classification; converge regardless of order.
                    tx.source_id=row["source_id"]
                    tx.transport="amex-csv"
                    tx.booked_on=date.fromisoformat(row["booked_on"])
                    tx.merchant=row["merchant"]
                    if row["type"]!="unknown" or tx.event_type=="unknown":
                        tx.event_type=row["type"]
                    if tx.manual_category is None:
                        tx.category=next((r.category for r in rules if r.merchant_pattern.casefold() in row["merchant"].casefold()),None)
                elif item["action"]=="linked" and tx.event_type=="unknown" and row["type"]!="unknown":
                    tx.event_type=row["type"]
            else:
                raise ValueError("AMEX_OVERLAP_REVIEW_REQUIRED")
            key=(row["transport"],row["source_id"])
            if key not in plan["persisted"]:
                _observe(session,account,tx,row)
                plan["persisted"][key]=tx.id


def _lock(session):
    # Same DB row used by financial imports; serializes Amex writes and
    # prevents two simultaneous uploads planning against absent rows.
    result=session.execute(update(ImportRevision).where(ImportRevision.id==1)
                           .values(revision=ImportRevision.revision))
    if result.rowcount!=1:
        raise ValueError("AMEX_SCHEMA_NOT_READY")


def preview_csv(database,payload):
    with database.session() as session:
        return _public([_card_plan(session,payload)])


def commit_csv(database,payload,expected):
    with database.session() as session:
        _lock(session)
        plans=[_card_plan(session,payload)]
        report=_public(plans)
        if report["counts"]["conflict"]:
            raise ValueError("AMEX_OVERLAP_REVIEW_REQUIRED")
        if expected!=report["fingerprint"]:
            raise ValueError("AMEX_PREVIEW_STALE")
        _apply(session,plans)
        return {"inserted":report["counts"]["new"],"linked":report["counts"]["linked"],
                "unchanged":report["counts"]["unchanged"],"updated":0}


def _invoice_report(session,statement,plan_id):
    if not plan_id:
        return {"action":"not_selected","sources":[]}
    if session.get(Account,plan_id) is None:
        raise ValueError("AMEX_PLAN_INVALID")
    batch=invoice_batch(statement)
    if not batch["collections"][0]["records"]:
        return {"action":"no_amount_due","sources":[]}
    from .import_service import _normalise
    from .import_schema import parse_import
    records,_=_normalise(parse_import(batch).model_dump(mode="json"),plan_id)
    doc=records[0]
    current=[{**r.data,"conflicted":r.conflicted} for r in session.scalars(
        select(CurrentRecord).where(CurrentRecord.account_id==plan_id,CurrentRecord.record_type=="invoice"))]
    prior=next((r for r in current if r["record_id"]==doc["record_id"]),None)
    if prior and any(prior.get(k)!=doc.get(k) for k in ("amount_minor","reference","invoice_due_date")):
        raise ValueError("AMEX_REFERENCE_CONFLICT")
    combined=canonical_invoices([r for r in current if r["record_id"]!=doc["record_id"]]+[doc])
    for row in combined:
        sources=row.get("invoice_sources",[])
        if any(s["record_id"]==doc["record_id"] for s in sources):
            return {"action":"linked","sources":sources}
    # If the document appears to overlap a bank invoice but its due date
    # or reference is absent/contradictory, do not add another obligation.
    for r in current:
        if r["record_id"]==doc["record_id"]:
            continue
        if r.get("source") in {"seb","nordea","kivra"} and r.get("amount_minor")==doc["amount_minor"]:
            if re.match(r"american express\b",r.get("counterparty") or "",re.I):
                dates=[r.get("invoice_due_date"),r.get("bank_payment_date")]
                if any(d and abs((date.fromisoformat(d)-date.fromisoformat(statement["due"])).days)<=7 for d in dates):
                    return {"action":"conflict","sources":[]}
    return {"action":"unchanged" if prior else "new","sources":[]}


def _pdf_plan(session,statement,plan_id):
    plans=[_card_plan(session,p) for p in _payloads(statement)]
    report=_public(plans)
    bill=_invoice_report(session,statement,plan_id)
    report["invoice"]=bill
    report["fingerprint"]=sha256(json.dumps([report["fingerprint"],plan_id,bill],sort_keys=True,
                                            separators=(",",":")).encode()).hexdigest()
    report["statement"]={key:statement[key] for key in ("issue_date","start","end","due",
                    "balance_minor","previous_minor","payments_minor","purchases_minor")}
    return plans,report


def preview_pdf(database,statement,plan_id):
    with database.session() as session:
        return _pdf_plan(session,statement,plan_id)[1]


def commit_pdf(database,statement,plan_id,actor,expected):
    with database.session() as session:
        _lock(session)
        plans,report=_pdf_plan(session,statement,plan_id)
        if report["counts"]["conflict"] or report["invoice"]["action"]=="conflict":
            raise ValueError("AMEX_OVERLAP_REVIEW_REQUIRED")
        if expected!=report["fingerprint"]:
            raise ValueError("AMEX_PREVIEW_STALE")
        if plan_id and statement["balance_minor"]>0:
            saved=_preview_in_session(session,invoice_batch(statement),plan_id,actor,confirm_account_mapping=True)
            _commit_in_session(session,saved["preview_id"],actor)
        _apply(session,plans)
        return {"inserted":report["counts"]["new"],"linked":report["counts"]["linked"],
                "unchanged":report["counts"]["unchanged"],"invoice":report["invoice"]["action"]}
