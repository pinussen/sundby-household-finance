from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
import pytest

from household_finance.invoice_allocation import project
from household_finance.forecast import build_overview
from household_finance.financial_history import history_report, _series
from household_finance.spending import import_booked,FinancialAccount,FinancialBalance,FinancialCoverage
from sqlalchemy import select

DAY=date(2030,11,25)

def invoice(**extra):
    return {"record_id":"invoice","source_record_id":"local-extension-auto-v1:invented",
        "record_type":"invoice","source":"nordea","source_user_alias":"invented-member",
        "data_classification":"private","account_id":"inbox-plan","counterparty":"Invented Shop",
        "amount_minor":10000,"currency":"SEK","reference":"123456789",
        "invoice_due_date":"2030-11-27","invoice_state":"unknown","payment_state":"unknown",
        "needs_review":True,"warnings":["UNKNOWN_STATUS"],**extra}

def payment(**extra):
    return {"record_id":"payment","source_record_id":"invented-order","record_type":"payment",
        "source":"nordea","source_user_alias":"invented-member","data_classification":"private",
        "account_id":"debit-plan","counterparty":"Invented Shop","amount_minor":10000,
        "currency":"SEK","reference":"123456789","direction":"out","payment_state":"scheduled",
        "evidence_kind":"bank_ui","bank_payment_date":"2030-11-27",**extra}

def bundles(*rows):
    return {pid:{"records":[r for r in rows if r["account_id"]==pid],"collections":[]}
            for pid in ("inbox-plan","debit-plan")}

def test_unknown_debit_account_is_not_an_assumption_about_intake_plan():
    bill=invoice()
    plans,inbox,allocation=project(bundles(bill))
    assert plans["inbox-plan"]["records"]==[]
    assert inbox[0]["account_id"]=="unassigned"
    assert bill["account_id"]=="inbox-plan"
    assert allocation["invoice"]["kind"]=="unassigned"
    assert build_overview(inbox,[],as_of=DAY)["payment_schedule"]["total_outgoing_minor"]==10000

def test_full_reference_match_across_plans_is_order_independent_and_not_counted_twice():
    bill,order=invoice(),payment()
    for rows in [(bill,order),(order,bill)]:
        plans,inbox,allocation=project(bundles(*rows))
        assert not inbox and not plans["inbox-plan"]["records"]
        assert allocation["invoice"]=={"kind":"reference_match","plan_id":"debit-plan"}
        view=build_overview(plans["debit-plan"]["records"],[],as_of=DAY)
        assert view["invoices"][0]["status"]=="scheduled"
        assert view["payment_schedule"]["total_outgoing_minor"]==10000
    assert "linked_invoice_id" not in order

@pytest.mark.parametrize("changes",[{"reference":None},{"reference":"987654321"},
    {"source_user_alias":"other-person"},{"amount_minor":9999},{"payment_state":"draft"},
    {"source":"seb"},{"counterparty":"Different company"},{"bank_payment_date":"2031-01-01"}])
def test_unallocated_without_strong_matching_evidence(changes):
    plans,inbox,allocation=project(bundles(invoice(),payment(**changes)))
    assert len(inbox)==1 and allocation["invoice"]["kind"]=="unassigned"
    assert len(plans["debit-plan"]["records"])==1

def test_ambiguous_match_and_existing_link():
    a=invoice()
    twin=payment(record_id="other-payment",source_record_id="other-order")
    plans,inbox,_=project(bundles(a,payment(),twin))
    assert len(inbox)==1
    plans,inbox,allocation=project(bundles(a,payment(account_id="inbox-plan",linked_invoice_id="invoice")))
    assert not inbox and allocation["invoice"]["kind"]=="confirmed"
    assert len(plans["inbox-plan"]["records"])==2

def test_history_reconstructs_only_covered_reconciled_interval():
    start=DAY;middle=DAY+timedelta(days=1);end=DAY+timedelta(days=2)
    stamp=datetime(2030,11,25,12,tzinfo=timezone.utc)
    snapshots={start:(stamp,stamp,10000),end:(stamp,stamp,8000)}
    coverage=[SimpleNamespace(skipped=0,start_on=start,end_on=end+timedelta(days=1))]
    flows={middle:5000,end:-7000}
    assert _series(snapshots,coverage,flows,start,end)[middle]==(15000,"reconstructed")
    assert middle not in _series(snapshots,[],flows,start,end)
    assert middle not in _series(snapshots,coverage,{middle:1},start,end)

def test_history_is_independent_of_plans_and_does_not_sum_missing_accounts(storage):
    db,_=storage
    aliases=["seb-bank-"+"a"*32,"nordea-bank-"+"b"*32]
    for i,alias in enumerate(aliases):
        import_booked(db,{"version":1,"transport":"enable-banking","account":{"alias":alias,"kind":"bank","currency":"SEK"},
            "transactions":[{"source_id":"invented-in","merchant":"Invented deposit","booked_on":DAY.isoformat(),
                "amount":"200.00","currency":"SEK","type":"unknown"},
                {"source_id":"invented-out","merchant":"Invented transfer","booked_on":DAY.isoformat(),
                "amount":"-50.00","currency":"SEK","type":"transfer"}]})
    with db.session() as session:
        a=session.scalar(select(FinancialAccount).where(FinancialAccount.alias==aliases[0]))
        stamp=datetime(2030,11,25,12,tzinfo=timezone.utc)
        session.add(FinancialBalance(account_id=a.id,observed_at=stamp,effective_at=stamp,
            balance_type="booked",amount_minor=500000))
    report=history_report(db,DAY,30)
    assert len(report["accounts"])==2 and report["total"][-1]["amount_minor"] is None
    assert report["total"][-1]["covered_accounts"]==1
    assert report["months"][0]["incoming_minor"]==40000
    assert report["months"][0]["outgoing_minor"]==10000
    assert report["months"][0]["transfer_out_minor"]==10000
