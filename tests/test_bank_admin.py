from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from fastapi.testclient import TestClient
from household_finance import bank_admin,banking_cli as cli
from household_finance.enable_banking import save_session,load_session
from household_finance.auth import set_password
from household_finance.web import create_app
from household_finance.models import Account
from household_finance.import_models import CurrentRecord
from test_web import ENV,ORIGIN,PASSWORD,login

A="seb-bank-"+"a"*32
B="nordea-bank-"+"b"*32

def seed(settings):
    root=settings.data_dir/"enable-banking"
    for bank,alias in (("seb",A),("nordea",B)):
        save_session(cli.bank_directory(root,bank),{"bank":bank,"session_id":"invented-secret-"+bank,
            "valid_until":(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),
            "balance_access":True,"balance_bindings":{},"auto_sync":True,
            "accounts":[{"alias":alias,"kind":"bank","currency":"SEK","uid":"invented-private-uid","tail":"1234"}]})
    return root

def test_admin_authorization_bind_pause_manual_sync_and_unlink(storage,monkeypatch):
    database,settings=storage
    env={**ENV,"HOUSEHOLD_FINANCE_BANK_ADMINS":"member-a"}
    set_password(settings,"member-a",PASSWORD,environ=env)
    set_password(settings,"member-b",PASSWORD,environ=env)
    with database.session() as db:
        plan=Account(alias="Invented bills")
        db.add(plan);db.flush();pid=plan.id
    root=seed(settings)
    @contextmanager
    def client(environ=None):
        yield object()
    monkeypatch.setattr(bank_admin,"open_client",client)
    calls=[]
    def fake_sync(_client,_db,directory,session,**kwargs):
        calls.append(session["bank"])
        return {"result":"BANKING_SYNC_DONE","inserted":2,"updated":0,"unchanged":1}
    monkeypatch.setattr(cli,"run_sync",fake_sync)
    app=create_app(settings,database=database,environ=env)
    with TestClient(app,base_url=ORIGIN) as web:
        assert web.get("/api/bank-admin").status_code==401
        other=login(web,"member-b")
        assert web.get("/api/bank-admin").status_code==403
        assert web.post("/api/bank-admin/seb/auto",json={"enabled":False},headers=other).status_code==403
        headers=login(web)
        report=web.get("/api/bank-admin")
        assert report.status_code==200,report.text
        assert "invented-secret" not in report.text and "invented-private-uid" not in report.text
        assert report.json()["banks"]["seb"]["accounts"][0]["tail"]=="1234"
        assert web.post("/api/bank-admin/seb/auto",json={"enabled":False}).status_code==403
        assert web.post("/api/bank-admin/seb/auto",json={"enabled":False},headers=headers).status_code==200
        assert load_session(root)["auto_sync"] is False
        binding={"account_alias":A,"plan_id":pid}
        assert web.post("/api/bank-admin/seb/bind",json=binding,headers=headers).status_code==200
        assert load_session(root)["balance_bindings"]=={A:pid}
        assert web.post("/api/bank-admin/nordea/bind",json={"account_alias":B,"plan_id":pid},headers=headers).status_code==400
        sync=web.post("/api/bank-admin/all/sync",json={},headers=headers)
        assert sync.status_code==200,sync.text
        assert calls==["seb","nordea"]
        assert web.post("/api/bank-admin/seb/unlink",json=binding,headers=headers).status_code==200
        assert load_session(root)["balance_bindings"]=={}
        assert web.post("/api/bank-admin/seb/unlink",json=binding,headers=headers).status_code==400
        # A previous account balance is not silently replaced by another real account.
        with database.session() as db:
            db.add(CurrentRecord(record_id="invented",account_id=pid,record_type="balance",
                observed_at=datetime.now(timezone.utc),data={"source":"enable-banking-seb","source_record_id":A+":booked"}))
        assert web.post("/api/bank-admin/nordea/bind",json={"account_alias":B,"plan_id":pid},headers=headers).json()["error"]=="BANKING_BALANCE_HISTORY_CONFLICT"

def test_bankid_callback_bound_to_admin_and_bank(storage,monkeypatch):
    database,settings=storage
    seed(settings)
    seen={}
    class Client:
        def start_authorization(self,body):
            seen.update(body)
            return {"url":"https://auth.enablebanking.com/synthetic"}
        def exchange_code(self,code):
            assert code=="synthetic"
            return {"session_id":"00000000-0000-4000-8000-000000000001",
                "aspsp":cli.BANKS["seb"],"psu_type":"personal",
                "access":{"valid_until":(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),"balances":True},
                "accounts":[{"uid":"00000000-0000-4000-8000-000000000002",
                    "identification_hash":"invented","cash_account_type":"CACC","currency":"SEK"}]}
    @contextmanager
    def client(environ=None):
        yield Client()
    monkeypatch.setattr(bank_admin,"open_client",client)
    auth=bank_admin.Authorizations()
    auth.start(settings,"seb","member-a")
    callback=cli.REDIRECT+"?code=synthetic&state="+seen["state"]
    import pytest
    with pytest.raises(ValueError,match="BANKING_CALLBACK_EXPIRED_OR_USED"):
        auth.finish(settings,"nordea","member-a",callback)
    with pytest.raises(ValueError,match="BANKING_CALLBACK_EXPIRED_OR_USED"):
        auth.finish(settings,"seb","member-b",callback)
    status=auth.finish(settings,"seb","member-a",callback)
    assert status["connected"] and len(status["accounts"])==1
    with pytest.raises(ValueError,match="BANKING_CALLBACK_EXPIRED_OR_USED"):
        auth.finish(settings,"seb","member-a",callback)
