"""Unified status projection: only validated explicit relationships combine rows."""
from collections import defaultdict

from .forecast import _id,_amount,_day,_when,_trusted,LABELS


def build_status_rows(invoice_rows,payments,actuals,events,unknown,warnings,by_id,
                      settled_by_payment,as_of,reviewed_drafts):
    result=[]
    index={}
    def add(row):
        result.append(row)
        index[row["record_id"]]=row
        return row

    def evidence(row,kind=None):
        day=_day(row.get("booked_date")) or _when(row)[0]
        return {"record_id":_id(row),"record_type":kind or row.get("record_type"),
                "source":row.get("source"),"counterparty":row.get("counterparty"),
                "amount_minor":_amount(row),"currency":row.get("currency","SEK"),
                "date":day.isoformat() if day else None,"payment_state":row.get("payment_state"),
                "reference":row.get("reference"),"observed_at":row.get("observed_at"),
                "status_original":row.get("status_original")}

    for invoice in invoice_rows:
        row=add({**invoice,"kind":"invoice","evidence":[],
                 "direction":"out","booked_dates":[]})
        for item in invoice.get("sources",[]):
            row["evidence"].append({"record_type":"invoice",**item})
    # A reviewed booked transaction may be the explicit bridge between
    # a previously unlinked order and a later invoice. Combine the two
    # display rows only when the bridge is trusted and fully covers both.
    bridges=defaultdict(set)
    for tx in actuals:
        pid,iid=tx.get("linked_payment_id"),tx.get("linked_invoice_id")
        payment=payments.get(pid)
        invoice=by_id.get(iid)
        day=_day(tx.get("booked_date"))
        if (payment and invoice and iid in index and not payment.get("linked_invoice_id")
                and _trusted(tx) and _trusted(payment) and day and day<=as_of
                and tx.get("direction")=="out"
                and _amount(tx)==_amount(payment)==_amount(invoice)
                and _amount(tx) is not None and _amount(tx)>0
                and tx.get("currency","SEK")==payment.get("currency","SEK")==invoice.get("currency","SEK")):
            bridges[pid].add(iid)
    for payment in payments.values():
        rid=_id(payment)
        bridge=bridges.get(rid,set())
        target=index.get(payment.get("linked_invoice_id") or (next(iter(bridge)) if len(bridge)==1 else None))
        # Keep a disputed link visible as separate evidence, not a hidden
        # outgoing payment. The existing forecast remains conservative.
        if target is not None and _trusted(payment):
            target["evidence"].append(evidence(payment))
            index[rid]=target
            continue
        state=payment.get("payment_state","unknown")
        amount=_amount(payment)
        settled=settled_by_payment[rid]
        if not _trusted(payment):
            state="needs_review"
        elif state=="booked" or (amount is not None and amount>0 and settled>=amount):
            state="booked"
        elif state not in LABELS:
            state="status_unknown"
        booked=state=="booked"
        day=_when(payment)[0]
        add({"record_id":rid,"kind":"payment","counterparty":payment.get("counterparty"),
            "amount_minor":amount,"currency":payment.get("currency","SEK"),
            "direction":payment.get("direction","out"),"source":payment.get("source"),
            "reference":payment.get("reference"),"bank_payment_dates":[day.isoformat()] if day else [],
            "booked_dates":[],"status":state,"label":LABELS[state],
            "action_required":state not in {"scheduled","booked","cancelled"},
            "remaining_minor":None if amount is None else 0 if booked else max(0,amount-settled),
            "evidence":[evidence(payment)],"warnings":[]})
    for order_id, draft in reviewed_drafts.items():
        index[order_id]["evidence"].append(evidence(draft))
    for tx in actuals:
        rid=_id(tx)
        parent=index.get(tx.get("linked_payment_id")) or index.get(tx.get("linked_invoice_id"))
        entry=evidence(tx,"booked_transaction")
        booked_day=entry["date"]
        safe=(_trusted(tx) and booked_day is not None and booked_day<=as_of.isoformat())
        if parent is not None and safe:
            if not any(x.get("record_id")==rid and x.get("record_type")=="booked_transaction" for x in parent["evidence"]):
                parent["evidence"].append(entry)
            if booked_day not in parent["booked_dates"]:parent["booked_dates"].append(booked_day)
            index[rid]=parent
            continue
        if rid in index:
            index[rid]["action_required"]=True
            index[rid]["status"]="needs_review";index[rid]["label"]=LABELS["needs_review"]
            continue
        add({"record_id":rid,"kind":"booked_transaction","counterparty":tx.get("counterparty"),
             "amount_minor":_amount(tx),"currency":tx.get("currency","SEK"),"direction":tx.get("direction","out"),
             "source":tx.get("source"),"reference":tx.get("reference"),"booked_dates":[booked_day] if booked_day else [],
             "bank_payment_dates":[],"status":"booked" if safe else "needs_review",
             "label":LABELS["booked" if safe else "needs_review"],"action_required":not safe,
             "remaining_minor":0 if safe else None,"evidence":[entry],"warnings":[]})
    for event in events:
        # Recurring estimates are separate occurrences even if they share a rule ID.
        rid=event["record_id"]
        parent=index.get(rid) if event["kind"]!="recurring_estimate" else None
        if parent is not None:
            parent.setdefault("forecast_events",[]).append(event)
            continue
        key=event["event_id"]
        row=add({"record_id":key,"kind":event["kind"],"counterparty":event["label"],
            "amount_minor":event["amount_minor"],"currency":event["currency"],"direction":event["direction"],
            "bank_payment_dates":[event["date"]],"booked_dates":[],"source":by_id.get(rid,{}).get("source"),
            "status":"status_unknown" if event["estimated"] else "scheduled",
            "label":"Uppskattat betalningsbehov" if event["estimated"] else "Planerad kontohändelse",
            "action_required":bool(event["estimated"]),"remaining_minor":event["amount_minor"],
            "evidence":[],"warnings":[],"forecast_events":[event]})
        index.setdefault(rid,row)
    for item in unknown:
        rid=item["record_id"]
        row=index.get(rid)
        if row is None:
            row=add({"record_id":rid,"kind":item["record_type"],"counterparty":item.get("counterparty"),
                "amount_minor":item.get("amount_minor"),"currency":item.get("currency","SEK"),
                "bank_payment_dates":[],"booked_dates":[],"status":"needs_review",
                "label":LABELS["needs_review"],"action_required":True,"evidence":[],"warnings":[]})
        if item["code"] not in row["warnings"]:row["warnings"].append(item["code"])
        row["action_required"]=True
    for warning in warnings:
        row=index.get(warning.get("record_id"))
        if row is not None and warning["code"] not in row["warnings"]:row["warnings"].append(warning["code"])
    return result
