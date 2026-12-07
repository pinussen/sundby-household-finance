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


def _settled_bill(n,day,plan="debit-plan",alias="nordea-bank-"+"b"*32):
    bill=invoice(record_id="past-"+str(n),source_record_id="local-extension-auto-v1:past-"+str(n),
                 account_id=plan,invoice_due_date=day)
    booking={"record_id":"booking-"+str(n),"source_record_id":alias+":entry-"+str(n),
        "record_type":"booked_transaction","source":"enable-banking-nordea",
        "source_user_alias":"local-enable-banking-reconcile","data_classification":"private",
        "account_id":plan,"amount_minor":10000,"currency":"SEK","direction":"out",
        "counterparty":"Invented Shop","booked_date":day,"payment_state":"booked",
        "evidence_kind":"statement_import","linked_invoice_id":bill["record_id"],"match_state":"linked"}
    return bill,booking


def test_learning_requires_two_distinct_verified_bookings_and_stays_provisional():
    alias="nordea-bank-"+"b"*32
    options={"as_of":DAY,"verified_plans":{"debit-plan":alias}}
    one=_settled_bill(1,"2030-09-27")
    two=_settled_bill(2,"2030-10-27")
    plans,inbox,allocation=project(bundles(invoice(),*one),**options)
    assert allocation["invoice"]["kind"]=="unassigned"
    plans,inbox,allocation=project(bundles(invoice(),*one,*two),**options)
    assert not inbox
    assert allocation["invoice"]=={"kind":"learned","plan_id":"debit-plan","evidence_count":2}
    view=build_overview(plans["debit-plan"]["records"],[],as_of=DAY)
    current=next(r for r in view["invoices"] if r["record_id"]=="invoice")
    assert current["status"]=="status_unknown" and current["action_required"]
    assert view["payment_schedule"]["total_outgoing_minor"]==10000
    assert view["payment_schedule"]["estimated_total_minor"]==10000
    assert any(w["code"]=="ESTIMATED_PAYMENT_ACCOUNT" for w in view["warnings"])
    # Actual payment wins; a different or unverified historical debit account
    # suppresses learned allocation.
    _,_,allocation=project(bundles(invoice(),payment(),*one,*two),**options)
    assert allocation["invoice"]["kind"]=="reference_match"
    third=_settled_bill(3,"2030-08-27",plan="inbox-plan",alias="nordea-bank-"+"c"*32)
    _,_,allocation=project(bundles(invoice(),*one,*two,*third),**options)
    assert allocation["invoice"]["kind"]=="unassigned"


def test_unified_bill_status_combines_only_explicitly_linked_evidence():
    bill,booking=_settled_bill(1,"2030-10-27")
    order=payment(record_id="past-order",source_record_id="past-order",account_id="debit-plan",
                  bank_payment_date="2030-10-27",linked_invoice_id=bill["record_id"])
    booking["linked_payment_id"]=order["record_id"]
    other=payment(record_id="distinct-order",source_record_id="distinct-order",account_id="debit-plan",
                  bank_payment_date="2030-11-27",reference="999999999")
    result=build_overview([bill,order,booking,other],[],as_of=DAY)
    rows=result["status_rows"]
    assert len(rows)==2
    paid=next(r for r in rows if r["record_id"]==bill["record_id"])
    assert paid["status"]=="booked" and paid["remaining_minor"]==0
    assert paid["booked_dates"]==["2030-10-27"]
    assert {r["record_type"] for r in paid["evidence"]}=={"invoice","payment","booked_transaction"}
    assert next(r for r in rows if r["record_id"]=="distinct-order")["status"]=="scheduled"
    assert result["payment_schedule"]["total_outgoing_minor"]==10000


def test_forecast_continues_only_from_same_observed_account_balance():
    from household_finance.financial_history import _forecast_points
    stamp=datetime(2030,11,25,12,tzinfo=timezone.utc)
    alias="nordea-bank-"+"b"*32
    anchor={"kind":"observed","amount_minor":10000}
    view={"balance":{"amount_minor":10000,"balance_type":"booked","observed_at":stamp.isoformat(),
                     "effective_at":stamp.isoformat(),"source":"enable-banking-nordea",
                     "source_record_id":alias+":booked"},
          "daily_forecast":[{"date":"2030-11-26","balance_minor":9000},
                            {"date":"2030-11-27","balance_minor":12000}]}
    snapshot=(stamp,stamp,10000)
    points=_forecast_points(anchor,view,DAY,alias=alias,snapshot=snapshot)
    assert [p["amount_minor"] for p in points[:3]]==[9000,12000,None]
    assert points[0]["kind"]=="forecast"
    assert all(p["amount_minor"] is None for p in _forecast_points(anchor,view,DAY,
        alias="nordea-bank-"+"c"*32,snapshot=snapshot))
    assert all(p["amount_minor"] is None for p in _forecast_points(
        {"kind":"missing","amount_minor":None},view,DAY,alias=alias,snapshot=snapshot))


def test_internal_transfer_pairs_require_both_classified_and_mutual_uniqueness():
    from household_finance.financial_history import _paired_transfers
    from types import SimpleNamespace
    def entry(id,account,value,day=DAY,kind="transfer"):
        return SimpleNamespace(id=id,account_id=account,amount_minor=value,currency="SEK",booked_on=day),kind
    a=entry("a","one",-10000)
    b=entry("b","two",10000)
    assert _paired_transfers([a,b])=={"a":"b","b":"a"}
    assert not _paired_transfers([a,entry("c","two",10000,kind="unknown")])
    assert not _paired_transfers([a,b,entry("c","three",10000)])
    assert not _paired_transfers([a,entry("c","one",10000)])
    assert not _paired_transfers([a,entry("c","two",10000,DAY+timedelta(days=2))])


def test_flow_report_per_account_and_fixed_forecast_subset(storage):
    from household_finance.financial_history import history_report
    from household_finance.spending import import_booked,FinancialAccount,FinancialBalance,classify_transaction,SpendingTransaction
    from sqlalchemy import select
    db,_=storage
    aliases=["seb-bank-"+"a"*32,"nordea-bank-"+"b"*32]
    for alias,amount in zip(aliases,["-100.00","100.00"]):
        import_booked(db,{"version":1,"transport":"enable-banking","account":{"alias":alias,"kind":"bank","currency":"SEK"},
            "transactions":[{"source_id":"invented-transfer","merchant":"Invented transfer","booked_on":DAY.isoformat(),
                "amount":amount,"currency":"SEK","type":"unknown"}]})
    with db.session() as session:
        ids=[t.id for t in session.scalars(select(SpendingTransaction))]
        account=session.scalar(select(FinancialAccount).where(FinancialAccount.alias==aliases[0]))
        stamp=datetime(2030,11,25,12,tzinfo=timezone.utc)
        session.add(FinancialBalance(account_id=account.id,observed_at=stamp,effective_at=stamp,
            balance_type="booked",amount_minor=100000))
        account_id=account.id
    for id in ids:classify_transaction(db,id,"transfer",None)
    view={"balance":{"amount_minor":100000,"balance_type":"booked","observed_at":stamp.isoformat(),
        "effective_at":stamp.isoformat(),"source":"enable-banking-seb","source_record_id":aliases[0]+":booked"},
        "daily_forecast":[{"date":"2030-11-26","balance_minor":90000}]}
    report=history_report(db,DAY,30,forecasts={aliases[0]:view})
    month=report["months"][0]
    assert month["incoming_minor"]==month["outgoing_minor"]==10000
    assert month["paired_in_minor"]==month["paired_out_minor"]==10000
    assert report["paired_transfer_count"]==1
    assert report["net_points"][-1]["amount_minor"]==0
    assert report["total"][-1]["amount_minor"] is None
    subset=report["forecast_subset"]
    assert subset["account_ids"]==[account_id]
    assert subset["forecast"][0]["amount_minor"]==90000
    assert report["forecast"][0]["amount_minor"] is None
    assert next(a for a in report["accounts"] if a["id"]==account_id)["months"][0]["outgoing_minor"]==10000


@pytest.mark.parametrize("reverse_rows", [False, True], ids=["debit-first", "credit-first"])
def test_daily_flows_and_reconstructed_balances_per_account(storage, reverse_rows):
    db, _ = storage
    opening = datetime(2030, 11, 24, 12, tzinfo=timezone.utc)
    closing = opening + timedelta(days=2)
    opening_minor = 50000
    entries = [
        ("seb-bank-" + "a" * 32, "-100.00", -10000),
        ("nordea-bank-" + "b" * 32, "100.00", 10000),
    ]
    if reverse_rows:
        entries.reverse()

    expected_by_id = {}
    for alias, amount, net_minor in entries:
        import_booked(db, {
            "version": 1, "transport": "enable-banking",
            "account": {"alias": alias, "kind": "bank", "currency": "SEK"},
            "transactions": [{"source_id": "invented-booking", "merchant": "Invented transfer",
                              "booked_on": DAY.isoformat(), "amount": amount,
                              "currency": "SEK", "type": "transfer"}],
        })
        with db.session() as session:
            account_id = session.scalar(select(FinancialAccount.id).where(FinancialAccount.alias == alias))
            expected_by_id[account_id] = net_minor
            for stamp, balance in [(opening, opening_minor), (closing, opening_minor + net_minor)]:
                session.add(FinancialBalance(account_id=account_id, observed_at=stamp,
                                             balance_type="booked", amount_minor=balance))
            session.add(FinancialCoverage(account_id=account_id, start_on=opening.date(),
                                          end_on=closing.date() + timedelta(days=1),
                                          observed_at=closing + timedelta(days=1), accepted=1, skipped=0))

    report = history_report(db, closing.date(), 3)
    assert [p["net_minor"] for p in report["net_points"]] == [0, 0, 0]
    assert {a["id"] for a in report["accounts"]} == set(expected_by_id)
    for account in report["accounts"]:
        net_minor = expected_by_id[account["id"]]
        assert [p["net_minor"] for p in account["net_points"]] == [0, net_minor, 0]
        assert [p["amount_minor"] for p in account["net_points"]] == [0, net_minor, net_minor]
        assert account["points"][1] == {
            "date": DAY.isoformat(), "amount_minor": opening_minor + net_minor, "kind": "reconstructed",
        }


def test_flow_review_uses_chart_pairs_and_keeps_shared_references_visible(storage):
    from household_finance.financial_history import flow_transactions

    db, _ = storage
    end = date(2030, 12, 1)
    for bank, letter, day, value in [("seb", "a", "2030-11-30", "-12.00"), ("nordea", "b", "2030-12-01", "12.00")]:
        import_booked(db, {"version": 1, "transport": "enable-banking",
            "account": {"alias": bank + "-bank-" + letter * 32, "kind": "bank", "currency": "SEK"},
            "transactions": [
                {"source_id": "invented-transfer", "merchant": "Invented transfer", "booked_on": day,
                 "amount": value, "currency": "SEK", "type": "transfer"},
                {"source_id": "invented-shared", "merchant": "Invented shop", "booked_on": end.isoformat(),
                 "amount": "-5.00", "currency": "SEK", "type": "purchase"},
            ]})
    report = history_report(db, end, 30)
    debit = next(a for a in report["accounts"] if a["label"].startswith("SEB"))
    page = flow_transactions(db, end, 30, "2030-11", debit["id"], match_filter="paired")
    assert page["total"] == 1
    outgoing = page["rows"][0]
    assert outgoing["amount_minor"] == -1200
    assert outgoing["peer"]["amount_minor"] == 1200
    assert outgoing["peer"]["date"] == "2030-12-01"
    assert outgoing["peer"]["account"].startswith("Nordea")
    shared = flow_transactions(db, end, 30, "", match_filter="shared")
    assert shared["total"] == 2
    assert all(r["shared_reference"] and r["peer"] is None for r in shared["rows"])
    all_rows = flow_transactions(db, end, 30, "")["rows"]
    assert sum(r["amount_minor"] for r in all_rows if not r["peer"]) == -1000
    assert sum(m["outgoing_minor"] - m["paired_out_minor"] for m in report["months"]) == 1000
    assert flow_transactions(db, end, 30, "", offset=2)["rows"] == all_rows[2:]
