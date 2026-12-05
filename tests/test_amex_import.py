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


@pytest.mark.parametrize("bank_first",[True,False])
@pytest.mark.parametrize("bank",["seb","nordea"])
def test_invoice_bank_and_pdf_import_order(storage,bank_first,bank):
    db,_=storage
    statement=parse_text(SUMMARY,COLS)
    with db.session() as session:
        plan=Account(alias="Invented plan")
        session.add(plan);session.flush();pid=plan.id
    stamp="2030-12-03T12:00:00+00:00"
    bank_batch={"schema_version":"1","batch_id":"invented-bank-invoice","source":bank,
        "source_user_alias":"invented-owner","captured_at":stamp,"parser_version":"invented",
        "data_classification":"private","collections":[{"view_type":"invoices","observed_at":stamp,
            "scope":{},"coverage":{"state":"partial","rows_observed":1,"pagination_state":"unknown"},
            "records":[{"record_type":"invoice","source_record_id":"bank-invoice","observed_at":stamp,
                "evidence_kind":"bank_ui","counterparty":"American Express 1234/5678",
                "amount_minor":12550,"invoice_due_date":"2030-12-27","invoice_state":"open",
                "payment_state":"not_scheduled"}]}]}
    def bank_import():
        draft=preview_import(db,bank_batch,pid,"test",confirm_account_mapping=True)
        commit_import(db,draft["preview_id"],"test")
    def pdf_import():
        report=preview_pdf(db,statement,pid)
        assert report["invoice"]["action"]==("linked" if bank_first else "new")
        commit_pdf(db,statement,pid,"test",report["fingerprint"])
    if bank_first:
        bank_import();pdf_import()
    else:
        pdf_import();bank_import()
    data=load_account_data(db,pid)
    assert len(data["records"])==2 # preserve both source observations
    result=build_overview(data["records"],data["collections"],as_of=date(2030,12,4))
    assert len(result["invoices"])==1
    assert {s["source"] for s in result["invoices"][0]["sources"]}=={bank,"amex-pdf"}
    assert result["payment_schedule"]["total_outgoing_minor"]==12550
