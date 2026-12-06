from copy import deepcopy
from datetime import datetime,timedelta,timezone
from fastapi.testclient import TestClient
from sqlalchemy import select
import pytest

from household_finance import plan_transfer,banking_cli as cli,sync_service
from household_finance.auth import set_password
from household_finance.enable_banking import save_session
from household_finance.import_models import CurrentRecord,ImportReceipt,RecordObservation,PlanTransfer
from household_finance.import_service import load_account_data,record_identity
from household_finance.sync_models import SyncMatch
from household_finance.sync_schema import SyncError
from household_finance.web import create_app
from test_sync_providers import key,provider,bank_payment
from test_sync_automatic import upload,payload
from test_sync_service import ACTOR,_account,_count,_payload
from test_web import ENV,ORIGIN,PASSWORD,login
from test_plan_admin import put

SECRET=b"invented-test-key"
ALIAS="nordea-bank-"+"c"*32


def connect(settings,target):
    root=settings.data_dir/"enable-banking"
    # Match the production bank_lock/CLI setup. mkdir(parents=True)
    # applies mode only to the leaf, not intermediate directories.
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    save_session(cli.bank_directory(root,"nordea"),{"bank":"nordea","session_id":"invented-session",
        "valid_until":(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),
        "balance_access":True,"balance_bindings":{ALIAS:target},
        "accounts":[{"alias":ALIAS,"kind":"bank","currency":"SEK","uid":"invented-private-uid"}]})


def move_preview(db,settings,old,new,source="nordea"):
    return plan_transfer.preview(db,settings,old,new,source,ACTOR,SECRET)


def move_commit(db,settings,old,new,p,source="nordea"):
    return plan_transfer.commit(db,settings,old,new,source,ACTOR,SECRET,p["fingerprint"],p["preview_token"])


def test_move_linked_bank_records_preserves_history_and_edge_identity(storage):
    db,settings=storage
    old,new=_account(db,"Invented old"),_account(db,"Invented Nordea")
    connect(settings,new)
    issued=key(db,"nordea",old,"both")
    assert upload(db,issued,provider("nordea","invoices"))["summary"]["new"]==1
    assert upload(db,issued,provider("nordea","payments",later=1))["summary"]["new"]==1
    unrelated=key(db,"seb",old)
    assert upload(db,unrelated,payload(counterparty="Different supplier"))["summary"]["new"]==1
    data=load_account_data(db,old)
    invoice=next(r for r in data["records"] if r["source"]=="nordea" and r["record_type"]=="invoice")
    payment=next(r for r in data["records"] if r["source"]=="nordea" and r["record_type"]=="payment")
    assert payment["linked_invoice_id"]==invoice["record_id"]
    # Independently recorded booked transaction explicitly belongs to the
    # bank account now connected to the destination.
    put(db,old,"enable-banking-nordea","booked_transaction",[
        {"source_record_id":ALIAS+":invented-entry","counterparty":payment["counterparty"],
         "evidence_kind":"statement_import","amount_minor":payment["amount_minor"],
         "direction":"out","payment_state":"booked","booked_date":"2030-11-22","match_state":"linked",
         "linked_invoice":{"source":"nordea","source_user_alias":invoice["source_user_alias"],
                           "source_record_id":invoice["source_record_id"]},
         "linked_payment":{"source":"nordea","source_user_alias":payment["source_user_alias"],
                           "source_record_id":payment["source_record_id"]}}])
    with db.session() as s:
        original_observations={r.id:deepcopy(r.data) for r in s.scalars(select(RecordObservation))}
        receipt_accounts={r.id:r.account_id for r in s.scalars(select(ImportReceipt))}
        memory_count=_count(db,SyncMatch)
    p=move_preview(db,settings,old,new)
    assert p["blockers"]==[],p
    assert p["counts"]=={"invoice":1,"payment":1,"booked_transaction":1}
    assert p["edge_connections"]==1
    assert len(load_account_data(db,old)["records"])==4
    result=move_commit(db,settings,old,new,p)
    assert result["counts"]==p["counts"]
    assert _count(db,PlanTransfer)==1 and _count(db,CurrentRecord)==4
    remaining=load_account_data(db,old)
    assert len(remaining["records"])==1 and remaining["records"][0]["source"]=="seb"
    moved=load_account_data(db,new)
    by_kind={r["record_type"]:r for r in moved["records"]}
    assert by_kind["invoice"]["record_id"]==invoice["record_id"]
    expected=record_identity("nordea",payment["source_user_alias"],new,"payment",payment["source_record_id"])
    assert by_kind["payment"]["record_id"]==expected
    assert by_kind["payment"]["linked_invoice_id"]==invoice["record_id"]
    assert by_kind["booked_transaction"]["linked_payment_id"]==expected
    assert by_kind["booked_transaction"]["linked_invoice_id"]==invoice["record_id"]
    assert all(r["account_id"]==new for r in moved["records"]+moved["collections"])
    with db.session() as s:
        assert {r.id:r.data for r in s.scalars(select(RecordObservation))}==original_observations
        assert {r.id:r.account_id for r in s.scalars(select(ImportReceipt))}==receipt_accounts
    assert _count(db,SyncMatch)==memory_count
    revealed=sync_service.reveal_capability(db,issued["capability"]["id"],ACTOR)
    assert revealed["token"]==issued["token"] and revealed["capability"]["account_id"]==new
    assert upload(db,issued,provider("nordea","invoices",later=3))["summary"]["unchanged"]==1
    assert upload(db,issued,provider("nordea","payments",later=4))["summary"]["unchanged"]==1
    assert _count(db,CurrentRecord)==4
    with pytest.raises(SyncError,match="PLAN_SOURCE_MOVED"):
        key(db,"nordea",old,"both")


def test_cross_source_invoice_and_pending_drafts_block_without_changes(storage):
    db,settings=storage
    old,new=_account(db,"Invented old"),_account(db,"Invented destination")
    mailbox=key(db,"kivra",old)
    issued=key(db,"nordea",old,"payments")
    upload(db,mailbox,provider())
    upload(db,issued,bank_payment("nordea"))
    before=load_account_data(db,old)["records"]
    report=move_preview(db,settings,old,new)
    assert "PLAN_MOVE_EXTERNAL_LINK" in report["blockers"]
    assert "preview_token" not in report
    assert load_account_data(db,old)["records"]==before
    assert not load_account_data(db,new)["records"]


def test_preview_is_actor_bound_stale_safe_and_admin_only(storage):
    db,settings=storage
    old,new=_account(db,"Invented old"),_account(db,"Invented destination")
    issued=key(db,"nordea",old,"both")
    upload(db,issued,provider("nordea","invoices"))
    env={**ENV,"HOUSEHOLD_FINANCE_BANK_ADMINS":"member-a"}
    set_password(settings,"member-a",PASSWORD,environ=env)
    set_password(settings,"member-b",PASSWORD,environ=env)
    app=create_app(settings,database=db,environ=env)
    body={"source_plan_id":old,"target_plan_id":new,"source":"nordea"}
    with TestClient(app,base_url=ORIGIN) as web:
        assert web.post("/api/bank-admin/plan-move/preview",json=body).status_code==401
        other=login(web,"member-b")
        assert web.post("/api/bank-admin/plan-move/preview",json=body,headers=other).status_code==403
        headers=login(web)
        report=web.post("/api/bank-admin/plan-move/preview",json=body,headers=headers)
        assert report.status_code==200,report.text
        p=report.json()
        assert p["blockers"]==[] and "preview_token" in p
        assert issued["token"] not in report.text
        commit={**body,"fingerprint":p["fingerprint"],"preview_token":p["preview_token"]}
        # An intervening new source observation changes the revision.
        upload(db,issued,provider("nordea","invoices",later=2,counterparty="Another supplier",amount_minor="2222"))
        result=web.post("/api/bank-admin/plan-move/commit",json=commit,headers=headers)
        assert result.status_code==409 and result.json()["error"]=="PLAN_MOVE_STALE",result.text
        assert not load_account_data(db,new)["records"]
        p=web.post("/api/bank-admin/plan-move/preview",json=body,headers=headers).json()
        assert p["blockers"]==[],p
        result=web.post("/api/bank-admin/plan-move/commit",json={**body,"fingerprint":p["fingerprint"],
            "preview_token":p["preview_token"]},headers=headers)
        assert result.status_code==200,result.text
        assert len(load_account_data(db,new)["records"])==2


def test_transfer_refuses_nonprivate_bank_directory(storage):
    db,settings=storage
    old,new=_account(db,"Invented old"),_account(db,"Invented destination")
    root=settings.data_dir/"enable-banking"
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    root.chmod(0o755)
    with pytest.raises(ValueError,match="^SESSION_DIRECTORY_NOT_PRIVATE$"):
        move_preview(db,settings,old,new)
    assert _count(db,PlanTransfer)==0
