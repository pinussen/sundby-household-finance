"""Historical cash flows for physical bank accounts; never a bill-plan sum."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import re
from sqlalchemy import select
from .spending import FinancialAccount, FinancialBalance, FinancialCoverage, SpendingTransaction, LearnedSpendingRule, _learned_key, _automatic
from .spending_evidence import evidence_for_month, display_alias
from .import_models import RecordObservation, CurrentRecord

LOCAL=ZoneInfo("Europe/Stockholm")
BANK_ALIAS=re.compile(r"(?:seb|nordea)-bank-[a-f0-9]{32}")


def record_sync(database,batches,snapshots,start,end):
    """Called only after successful transaction and plan balance imports."""
    with database.session() as db:
        accounts={a.alias:a for a in db.scalars(select(FinancialAccount))}
        for payload,report in batches:
            a=accounts[payload["account"]["alias"]]
            if a.kind!="bank":continue
            db.add(FinancialCoverage(account_id=a.id,start_on=start,end_on=end,
                observed_at=datetime.now(timezone.utc),accepted=report["accepted"],
                skipped=report["skipped_or_duplicate"]))
        for alias,row in snapshots:
            a=accounts[alias]
            observed=datetime.fromisoformat(row["observed_at"])
            exists=db.scalar(select(FinancialBalance).where(FinancialBalance.account_id==a.id,
                FinancialBalance.observed_at==observed,FinancialBalance.balance_type==row["balance_type"]))
            if not exists:
                db.add(FinancialBalance(account_id=a.id,observed_at=observed,
                    effective_at=datetime.fromisoformat(row["effective_at"]) if row.get("effective_at") else None,
                    balance_type=row["balance_type"],amount_minor=row["amount_minor"]))


def _day(instant):
    return instant.astimezone(LOCAL).date()


def _snapshots(db,accounts,end):
    by_alias={a.alias:a.id for a in accounts}
    result=defaultdict(dict)
    def add(aid,observed,effective,amount):
        if observed is None or _day(observed)>end:return
        instant=effective or observed
        day=_day(instant)
        if day>end:return
        previous=result[aid].get(day)
        candidate=(instant,observed,amount)
        if not previous or candidate[:2]>previous[:2]:
            result[aid][day]=candidate
        elif candidate[:2]==previous[:2] and candidate[2]!=previous[2]:
            result[aid][day]=(instant,observed,None)
    for row in db.scalars(select(FinancialBalance).where(FinancialBalance.balance_type=="booked")):
        if row.account_id in by_alias.values():
            add(row.account_id,row.observed_at,row.effective_at,row.amount_minor)
    # Existing immutable import observations can contain older snapshots
    # for real bank accounts. Never reuse arbitrary manual plan balances.
    for obs in db.scalars(select(RecordObservation).join(CurrentRecord,
                RecordObservation.record_id==CurrentRecord.record_id).where(CurrentRecord.record_type=="balance")):
        row=obs.data
        source=row.get("source","")
        if source not in {"enable-banking-seb","enable-banking-nordea"} or row.get("balance_type")!="booked":continue
        ref=row.get("source_record_id","")
        if not ref.endswith(":booked"):continue
        alias=ref.removesuffix(":booked")
        if alias not in by_alias or not alias.startswith(source.removeprefix("enable-banking-")+"-"):continue
        try:
            amount=row["amount_minor"]
            if type(amount) is not int:continue
            add(by_alias[alias],datetime.fromisoformat(row["observed_at"]),
                datetime.fromisoformat(row["effective_at"]) if row.get("effective_at") else None,amount)
        except (KeyError,ValueError,TypeError):continue
    return result


def _series(snapshots,coverage,flows,start,end):
    """Only reconstruct between consistent observed anchors, never infer
    an opening balance or extrapolate an incomplete statement window."""
    points={}
    for day,(_,_,amount) in snapshots.items():
        if amount is not None:points[day]=(amount,"observed")
    covered=set()
    for window in coverage:
        if window.skipped:continue
        # The current day of a fetch can be partial.
        first=max(start,window.start_on)
        last=min(end,window.end_on-timedelta(days=1))
        if last>=first:
            covered.update(first+timedelta(days=i) for i in range((last-first).days+1))
    anchors=sorted(d for d in points if start<=d<=end)
    for left,right in zip(anchors,anchors[1:]):
        if (right-left).days<2:continue
        # Both endpoints must reconcile using daily booked flows, and
        # there must be coverage for all days in the interval.
        days=[left+timedelta(days=i) for i in range(1,(right-left).days+1)]
        if not all(d in covered for d in days):continue
        if points[left][0]+sum(flows.get(d,0) for d in days)!=points[right][0]:continue
        value=points[left][0]
        for day in days[:-1]:
            value+=flows.get(day,0)
            points[day]=(value,"reconstructed")
    return points


def _empty_month():
    return {"incoming_minor":0,"outgoing_minor":0,"transfer_in_minor":0,"transfer_out_minor":0,
            "unknown_in_minor":0,"unknown_out_minor":0,"paired_in_minor":0,"paired_out_minor":0,
            "transaction_count":0}


def _paired_transfers(entries):
    """Suggest pairs only for already classified transfers on distinct bank
    accounts, equal absolute amounts/currency, within one calendar day.
    A mutual unique candidate is required. This is a read-model estimate,
    not proof of ownership or a persistent classification.
    """
    by_amount=defaultdict(list)
    for tx,event in entries:
        if event=="transfer":
            by_amount[(tx.currency,abs(tx.amount_minor))].append(tx)
    candidates=defaultdict(set)
    for group in by_amount.values():
        incoming=[tx for tx in group if tx.amount_minor>0]
        outgoing=[tx for tx in group if tx.amount_minor<0]
        for debit in outgoing:
            for credit in incoming:
                if debit.account_id!=credit.account_id and abs((debit.booked_on-credit.booked_on).days)<=1:
                    candidates[debit.id].add(credit.id)
                    candidates[credit.id].add(debit.id)
    return {rid:next(iter(peers)) for rid,peers in candidates.items() if len(peers)==1
            and candidates[next(iter(peers))]=={rid}}


def _sum_points(accounts,key):
    result=[]
    if not accounts:return result
    for series in zip(*(a[key] for a in accounts)):
        complete=all(p["amount_minor"] is not None for p in series)
        result.append({"date":series[0]["date"],
            "amount_minor":sum(p["amount_minor"] for p in series) if complete else None,
            "kind":("forecast" if key=="forecast" else
                "reconstructed" if any(p["kind"]=="reconstructed" for p in series) else "observed") if complete else "missing",
            "covered_accounts":sum(p["amount_minor"] is not None for p in series)})
    return result


def _net_points(timeline,flows,account_ids):
    cumulative=0
    points=[]
    for d in timeline:
        value=sum(flows[aid].get(d,0) for aid in account_ids)
        cumulative+=value
        points.append({"date":d.isoformat(),"net_minor":value,"amount_minor":cumulative,"kind":"flow"})
    return points


def _bank_accounts(db):
    return [a for a in db.scalars(select(FinancialAccount).where(FinancialAccount.kind=="bank",
            FinancialAccount.currency=="SEK").order_by(FinancialAccount.alias)) if BANK_ALIAS.fullmatch(a.alias)]


def _flow_data(db, accounts, start, end):
    ids = [a.id for a in accounts]
    rows=db.execute(select(SpendingTransaction,FinancialAccount).join(FinancialAccount)
        .where(SpendingTransaction.account_id.in_(ids),SpendingTransaction.transport=="enable-banking",
            SpendingTransaction.booked_on>=start,SpendingTransaction.booked_on<=end)
        .limit(100001)).all()
    if len(rows)>100000:raise ValueError("SPENDING_REPORT_TOO_LARGE")
    evidence,labels=evidence_for_month(db,rows,accounts)
    learned={(r.account_id,r.merchant_key,r.direction):r for r in db.scalars(select(LearnedSpendingRule))}
    classified=[]
    for tx,_ in rows:
        auto,_=_automatic(tx,evidence.get(tx.id),learned.get(_learned_key(tx)))
        classified.append((tx,tx.manual_event_type or auto))
    paired=_paired_transfers(classified)
    # Repeated provider references on different accounts can be legitimate.
    # Report them for diagnosis, never delete on hash equality alone.
    reference_accounts=defaultdict(set)
    for tx,event in classified:
        reference_accounts[(tx.source_id,tx.currency,tx.amount_minor,tx.booked_on)].add(tx.account_id)
    return classified, paired, reference_accounts, evidence, labels


def flow_transactions(database, end, days, month, account_id=None, offset=0, match_filter="all"):
    """Page the exact rows used by the chart. Pair before filtering the displayed month or account."""
    start = end - timedelta(days=days - 1)
    with database.session() as db:
        accounts = _bank_accounts(db)
        classified, partners, references, evidence, labels = _flow_data(db, accounts, start, end)
        names = {a.id: labels.get(a.id, display_alias(a.alias)) for a in accounts}
        by_id = {tx.id: tx for tx, _ in classified}
        def has_shared_reference(tx):
            return len(references[(tx.source_id, tx.currency, tx.amount_minor, tx.booked_on)]) > 1

        selected = []
        for tx, event in classified:
            if month and tx.booked_on.strftime("%Y-%m") != month or account_id and tx.account_id != account_id:
                continue
            if match_filter == "shared" and not has_shared_reference(tx):
                continue
            if match_filter == "paired" and tx.id not in partners:
                continue
            if match_filter == "unpaired" and (tx.id in partners or event not in {"transfer", "unknown"}):
                continue
            selected.append((tx, event))
        selected.sort(key=lambda row: (row[0].booked_on, row[0].id), reverse=True)
        rows = []
        for tx, event in selected[offset:offset + 50]:
            peer = by_id.get(partners.get(tx.id))
            match = evidence.get(tx.id)
            rows.append({
                "id": tx.id, "date": tx.booked_on.isoformat(), "account": names[tx.account_id],
                "merchant": tx.merchant, "amount_minor": tx.amount_minor, "event_type": event,
                "peer": {"id": peer.id, "date": peer.booked_on.isoformat(),
                         "account": names[peer.account_id], "merchant": peer.merchant,
                         "amount_minor": peer.amount_minor} if peer else None,
                "shared_reference": has_shared_reference(tx),
                "settlement": {key: match[key] for key in ("invoice", "payment", "counterparty", "plan", "reference", "due_date")} if match else None,
            })
        return {"rows": rows, "total": len(selected)}


def history_report(database,end,days,*,forecasts=None,unassigned=0,needs=None):
    start=end-timedelta(days=days-1)
    timeline=[start+timedelta(days=i) for i in range(days)]
    with database.session() as db:
        accounts=_bank_accounts(db)
        ids=[a.id for a in accounts]
        snapshots=_snapshots(db,accounts,end)
        coverage=defaultdict(list)
        for row in db.scalars(select(FinancialCoverage).where(FinancialCoverage.account_id.in_(ids),
                FinancialCoverage.end_on>=start)):
            coverage[row.account_id].append(row)
        classified,paired,reference_accounts,_,labels=_flow_data(db,accounts,start,end)
        flows=defaultdict(lambda:defaultdict(int))
        months=defaultdict(_empty_month)
        account_months=defaultdict(lambda:defaultdict(_empty_month))
        shared_references=sum(len(v)>1 for v in reference_accounts.values())
        for tx,event in classified:
            flows[tx.account_id][tx.booked_on]+=tx.amount_minor
            month=tx.booked_on.strftime("%Y-%m")
            incoming=tx.amount_minor>0
            suffix="in" if incoming else "out"
            for row in (months[month],account_months[tx.account_id][month]):
                row["transaction_count"]+=1
                row["incoming_minor" if incoming else "outgoing_minor"]+=abs(tx.amount_minor)
                if event=="transfer":row["transfer_"+suffix+"_minor"]+=abs(tx.amount_minor)
                if event=="unknown":row["unknown_"+suffix+"_minor"]+=abs(tx.amount_minor)
                if tx.id in paired:row["paired_"+suffix+"_minor"]+=abs(tx.amount_minor)
        reports=[]
        forecasts=forecasts or {}
        for a in accounts:
            points=_series(snapshots[a.id],coverage[a.id],flows[a.id],start,end)
            history=[{"date":d.isoformat(),"amount_minor":points[d][0] if d in points else None,
                      "kind":points[d][1] if d in points else "missing"} for d in timeline]
            anchor=snapshots[a.id].get(end)
            future=_forecast_points(history[-1],forecasts.get(a.alias),end,alias=a.alias,snapshot=anchor)
            reports.append({"id":a.id,"label":labels.get(a.id,display_alias(a.alias)),
                            "points":history,"forecast":future,
                            "net_points":_net_points(timeline,flows,[a.id]),
                            "months":[{"month":m,**v} for m,v in sorted(account_months[a.id].items())]})
        total=_sum_points(reports,"points") or [{"date":d.isoformat(),"amount_minor":None,"kind":"missing","covered_accounts":0} for d in timeline]
        total_forecast=_sum_points(reports,"forecast") or [{"date":(end+timedelta(days=i+1)).isoformat(),
                            "amount_minor":None,"kind":"missing"} for i in range(30)]
        usable=[a for a in reports if any(p["amount_minor"] is not None for p in a["forecast"])]
        subset={"account_ids":[a["id"] for a in usable],"labels":[a["label"] for a in usable],
                "points":_sum_points(usable,"points"),"forecast":_sum_points(usable,"forecast")}
        return {"from":start.isoformat(),"to":end.isoformat(),"accounts":reports,"total":total,
            "forecast":total_forecast,"forecast_subset":subset,"unassigned_count":unassigned,
            "net_points":_net_points(timeline,flows,ids),"needs":needs or [],
            "shared_reference_groups":shared_references,"paired_transfer_count":len(paired)//2,
            "months":[{"month":month,**values} for month,values in sorted(months.items())],
            "scope_note":"Importerade SEK-bankkonton. Kreditkort ingår inte. Bruttoflöden är inte samma sak som inkomster och konsumtion; klassificerade överföringar visas separat. Täckningen kan vara ofullständig."}


def _forecast_points(anchor,view,end,*,alias=None,snapshot=None):
    """Continue only from a matching, same-day observed booked balance.

    Unbound accounts or missing balances remain unknown, not flat forecasts.
    Forecasts are scenarios, never historical measurements.
    """
    balance=(view or {}).get("balance") or {}
    usable=(anchor.get("kind")=="observed" and anchor.get("amount_minor") is not None
            and balance.get("balance_type")=="booked"
            and anchor["amount_minor"]==balance.get("amount_minor"))
    if usable:
        try:
            stamp=datetime.fromisoformat(balance.get("effective_at") or balance["observed_at"])
            usable=_day(stamp)==end
            if alias is not None:
                expected="enable-banking-"+alias.split("-",1)[0]
                usable=(usable and balance.get("source")==expected
                        and balance.get("source_record_id")==alias+":booked"
                        and snapshot is not None and stamp==snapshot[0]
                        and datetime.fromisoformat(balance["observed_at"])==snapshot[1])
        except (KeyError,ValueError,TypeError):
            usable=False
    series={p["date"]:p["balance_minor"] for p in (view or {}).get("daily_forecast",[])} if usable else {}
    result=[]
    for i in range(1,31):
        day=(end+timedelta(days=i)).isoformat()
        amount=series.get(day)
        result.append({"date":day,"amount_minor":amount,
                       "kind":"forecast" if amount is not None else "missing"})
    return result
