from household_finance.amex_import import preview_csv,commit_csv,preview_pdf,commit_pdf
from household_finance.amex_pdf import parse_text
from household_finance.spending import SpendingTransaction,AmexSourceObservation,FinancialAccount
from household_finance.models import Account
from household_finance.import_service import load_account_data,preview_import,commit_import
from household_finance.forecast import build_overview
from datetime import date
from sqlalchemy import select,func
from test_amex_pdf import SUMMARY,COLS
import pytest


def payload(merchant="Invented Shop",amount="-100.50",source_id="csv-one"):
    return {"version":1,"transport":"amex-csv",
            "account":{"alias":"Amex -12345 (0123456789abcdef)","kind":"card","currency":"SEK"},
            "transactions":[{"source_id":source_id,"merchant":merchant,"amount":amount,
                "booked_on":"2030-11-26","currency":"SEK","type":"purchase"}]}


@pytest.mark.parametrize("pdf_first",[True,False])
def test_both_import_orders_share_transactions_and_source_observations(storage,pdf_first):
    db,_=storage
    statement=parse_text(SUMMARY,COLS)
    with db.session() as session:
        plan=Account(alias="Invented plan")
        session.add(plan);session.flush();pid=plan.id
    p=payload()
    def csv():
        report=preview_csv(db,p)
        return commit_csv(db,p,report["fingerprint"])
    def pdf():
        report=preview_pdf(db,statement,pid)
        return commit_pdf(db,statement,pid,"test",report["fingerprint"])
    if pdf_first:
        assert pdf()["inserted"]==3
        assert csv()["linked"]==1
    else:
        assert csv()["inserted"]==1
        assert pdf()["linked"]==1
    assert csv()["unchanged"]==1
    assert pdf()["unchanged"]==3
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(SpendingTransaction))==3
        assert session.scalar(select(func.count()).select_from(AmexSourceObservation))==4
        assert session.scalar(select(func.count()).select_from(FinancialAccount))==2
        tx=session.scalar(select(SpendingTransaction).where(SpendingTransaction.source_id=="csv-one"))
        assert tx.transport=="amex-csv"
    data=load_account_data(db,pid)
    assert len(data["records"])==1
    result=build_overview(data["records"],data["collections"],as_of=date(2030,12,4))
    assert len(result["invoices"])==1
    assert result["payment_schedule"]["total_outgoing_minor"]==12550


def test_overlap_conflict_and_stale_preview_never_inserts(storage):
    db,_=storage
    statement=parse_text(SUMMARY,COLS)
    draft=preview_csv(db,payload("Different Shop"))
    report=preview_pdf(db,statement,None)
    commit_pdf(db,statement,None,"test",report["fingerprint"])
    conflict=preview_csv(db,payload("Different Shop"))
    assert conflict["counts"]["conflict"]==1
    with pytest.raises(ValueError,match="AMEX_OVERLAP_REVIEW_REQUIRED"):
        commit_csv(db,payload("Different Shop"),draft["fingerprint"])
    with pytest.raises(ValueError,match="AMEX_PREVIEW_STALE"):
        commit_csv(db,payload(),draft["fingerprint"])
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(SpendingTransaction))==3
