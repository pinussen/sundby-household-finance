from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
import pytest

from household_finance import banking_cli as cli
from household_finance.auth import set_password
from household_finance.enable_banking import save_session,load_session
from household_finance.import_schema import ImportError
from household_finance.import_service import preview_import,commit_import,load_account_data
from household_finance.models import Account
from household_finance.web import create_app
from test_web import ENV,ORIGIN,PASSWORD,login


STAMP="2030-11-24T12:00:00+00:00"
AS_OF="2030-11-25"
A="seb-bank-"+"a"*32
B="seb-bank-"+"b"*32
C="nordea-bank-"+"c"*32


def put(db,plan,source,kind,records,batch_id=None):
    batch={"schema_version":"1","batch_id":batch_id or plan+"-"+source+"-"+kind,
        "source":source,"source_user_alias":"invented-member","captured_at":STAMP,
        "parser_version":"invented-plan-test","data_classification":"private",
        "collections":[{"view_type":{"invoice":"invoices","balance":"balances",
                "booked_transaction":"booked_transactions"}[kind],"observed_at":STAMP,
            "scope":{},"coverage":{"state":"partial","rows_observed":len(records),"pagination_state":"unknown"},
            "records":[{"record_type":kind,"observed_at":STAMP,"currency":"SEK",**r} for r in records]}]}
    p=preview_import(db,batch,plan,"tester",confirm_account_mapping=True)
    commit_import(db,p["preview_id"],"tester")
    return batch


def test_three_plans_history_and_safe_archive(storage):
    db,settings=storage
    env={**ENV,"HOUSEHOLD_FINANCE_BANK_ADMINS":"member-a"}
    set_password(settings,"member-a",PASSWORD,environ=env)
    set_password(settings,"member-b",PASSWORD,environ=env)
    root=settings.data_dir/"enable-banking"
    for bank,aliases in (("seb",[A,B]),("nordea",[C])):
        save_session(cli.bank_directory(root,bank),{"bank":bank,"session_id":"invented-"+bank,
            "valid_until":(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),
            "balance_access":True,"balance_bindings":{},"accounts":[
                {"alias":alias,"kind":"bank","currency":"SEK","uid":"invented-"+str(i),
                 "tail":str(1000+i)} for i,alias in enumerate(aliases)]})
    app=create_app(settings,database=db,environ=env)
    with TestClient(app,base_url=ORIGIN) as web:
        assert web.get("/api/overview?account_id=all").status_code==401
        other=login(web,"member-b")
        assert web.post("/api/bank-admin/plans",json={"alias":"Denied"},headers=other).status_code==403
        headers=login(web)
        plans=[]
        for name in ("Räkningar","Matkonto","Reserv"):
            r=web.post("/api/bank-admin/plans",json={"alias":name},headers=headers)
            assert r.status_code==200,r.text
            plans.append(r.json()["id"])
        p,q,r=plans
        for bank,alias,pid in (("seb",A,p),("seb",B,q),("nordea",C,r)):
            response=web.post("/api/bank-admin/"+bank+"/bind",json={"account_alias":alias,"plan_id":pid},headers=headers)
            assert response.status_code==200,response.text
        bill=put(db,p,"seb","invoice",[{"source_record_id":"bill-1","counterparty":"Invented supplier",
            "evidence_kind":"bank_ui","amount_minor":10000,"invoice_due_date":"2030-11-22",
            "invoice_state":"handled","payment_state":"unknown"}])
        put(db,p,"enable-banking-seb","booked_transaction",[{"source_record_id":A+":booked-entry",
            "counterparty":"Invented supplier","evidence_kind":"statement_import","amount_minor":10000,
            "direction":"out","payment_state":"booked","booked_date":"2030-11-22","match_state":"linked",
            "linked_invoice":{"source":"seb","source_user_alias":"invented-member","source_record_id":"bill-1"}}])
        put(db,p,"enable-banking-seb","balance",[{"source_record_id":A+":booked","evidence_kind":"statement_import",
            "balance_type":"booked","amount_minor":500000,"effective_at":STAMP}])
        put(db,q,"enable-banking-seb","balance",[{"source_record_id":B+":booked","evidence_kind":"statement_import",
            "balance_type":"booked","amount_minor":10000,"effective_at":STAMP}])
        put(db,q,"seb","invoice",[{"source_record_id":"bill-2","counterparty":"Invented service",
            "evidence_kind":"bank_ui","amount_minor":50000,"invoice_due_date":"2030-11-27",
            "invoice_state":"open","payment_state":"not_scheduled"}])
        query={"account_id":"all","as_of":AS_OF,"days":30,"buffer_minor":0}
        all_plans=web.get("/api/overview",params=query).json()
        assert all_plans["view_mode"]=="all_plans" and len(all_plans["plans"])==3
        views={v["id"]:v["overview"] for v in all_plans["plans"]}
        assert views[p]["invoices"][0]["status"]=="booked"
        assert not views[p]["invoices"][0]["action_required"]
        assert len(views[p]["payment_history"])==1
        assert views[p]["payment_history"][0]["linked_invoice"]
        assert all(row["balance_minor"]=="500000" for row in views[p]["daily_forecast"])
        assert views[q]["lowest_balance_minor"]=="-40000"
        assert views[q]["top_up"]["amount_minor"]=="40000"
        assert views[r]["balance"]["amount_minor"] is None
        assert views[r]["payment_schedule"]["total_outgoing_minor"]=="0"
        assert len(views[r]["payment_schedule"]["daily"])==31
        status=web.get("/api/bank-admin").json()
        summaries={x["id"]:x for x in status["all_plans"]}
        assert summaries[p]["record_counts"]=={"invoice":1,"booked_transaction":1,"balance":1}
        assert len(summaries[p]["bank_links"])==1 and not summaries[p]["can_archive"]
        before=load_account_data(db,p)["records"]
        assert web.post("/api/bank-admin/plans/"+p+"/rename",json={"alias":"Räkningar nytt"},headers=headers).status_code==200
        assert load_account_data(db,p)["records"]==before
        assert load_session(root)["balance_bindings"][A]==p
        archive="/api/bank-admin/plans/"+p+"/archive"
        assert web.post(archive,json={"archived":True},headers=headers).json()["error"]=="PLAN_HAS_ACTIVE_CONNECTIONS"
        # Disconnect deliberately, then archive without deleting or remapping data.
        assert web.post("/api/bank-admin/seb/unlink",json={"account_alias":A,"plan_id":p},headers=headers).status_code==200
        old_preview=preview_import(db,{**bill,"batch_id":"invented-new-batch"},p,"tester",confirm_account_mapping=True)
        assert web.post(archive,json={"archived":True},headers=headers).status_code==200
        listed=web.get("/api/accounts").json()
        assert p not in {a["id"] for a in listed["accounts"]}
        assert p in {a["id"] for a in listed["archived_accounts"]}
        assert len(web.get("/api/overview",params=query).json()["plans"])==2
        old_view=web.get("/api/overview",params={**query,"account_id":p}).json()
        assert old_view["invoices"][0]["status"]=="booked"
        assert old_view["payment_history"][0]["linked_invoice"]
        assert load_account_data(db,p)["records"]==before
        with pytest.raises(ImportError,match="PREVIEW_STALE|PLAN_ARCHIVED"):
            commit_import(db,old_preview["preview_id"],"tester")
        with pytest.raises(ImportError,match="PLAN_ARCHIVED"):
            preview_import(db,{**bill,"batch_id":"another"},p,"tester",confirm_account_mapping=True)
        assert web.post("/api/bank-admin/seb/bind",json={"account_alias":A,"plan_id":p},headers=headers).json()["error"]=="BANKING_PLAN_ARCHIVED"
        assert web.post(archive,json={"archived":False},headers=headers).status_code==200
        assert len(web.get("/api/overview",params=query).json()["plans"])==3
        assert load_account_data(db,p)["records"]==before
