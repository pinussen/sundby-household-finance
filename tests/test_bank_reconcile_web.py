"""Integration tests for the authenticated reconciliation review."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from fastapi.testclient import TestClient

from test_web import panel, login, ORIGIN
from household_finance import bank_reconcile_web
from household_finance.enable_banking import save_session
from household_finance.import_service import preview_import, commit_import, load_account_data
from household_finance.import_models import ImportPreview
from household_finance.models import Account


def seed(database, settings, account_id, monkeypatch):
    stamp = datetime.now(timezone.utc).isoformat()
    day = (datetime.now(ZoneInfo("Europe/Stockholm")).date()-timedelta(days=1)).isoformat()

    def put(source, kind, records):
        view = {"invoice":"invoices","payment":"payments","balance":"balances"}[kind]
        batch = {"schema_version":"1","batch_id":source+"-"+kind,"source":source,
            "source_user_alias":"member","captured_at":stamp,"parser_version":"invented",
            "data_classification":"private","collections":[{"view_type":view,"observed_at":stamp,
            "scope":{},"coverage":{"state":"partial","rows_observed":len(records),"pagination_state":"unknown"},
            "records":[{"record_type":kind,"observed_at":stamp,"evidence_kind":"bank_ui",
                        "currency":"SEK",**raw} for raw in records]}]}
        p=preview_import(database,batch,account_id,"tester",confirm_account_mapping=True)
        commit_import(database,p["preview_id"],"tester")

    put("kivra","invoice",[
        {"source_record_id":"bill","counterparty":"Invented Shop","amount_minor":12345,
         "reference":"00012345","invoice_due_date":day,"invoice_state":"unknown","payment_state":"unknown"},
        {"source_record_id":"manual-a","counterparty":"Invented Other","amount_minor":5000,
         "invoice_due_date":day,"invoice_state":"unknown","payment_state":"unknown"},
        {"source_record_id":"manual-b","counterparty":"Invented Other","amount_minor":5000,
         "invoice_due_date":day,"invoice_state":"unknown","payment_state":"unknown"},
    ])
    put("seb","payment",[{"source_record_id":"order","counterparty":"Invented Shop",
        "amount_minor":12345,"bank_payment_date":day,"payment_state":"scheduled",
        "match_state":"linked","linked_invoice":{"source":"kivra","source_user_alias":"member","source_record_id":"bill"}}])
    save_session(settings.data_dir/"enable-banking",{
        "bank":"seb","session_id":"invented-session-secret",
        "valid_until":(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),
        "balance_bindings":{"invented":account_id},
        "accounts":[{"alias":"invented","kind":"bank","currency":"SEK","uid":"invented-private-uid"}]})
    class Client:
        def transactions(self,account,**kwargs):
            assert account["alias"]=="invented"
            return [
                {"status":"BOOK","entry_reference":"entry-one","booking_date":day,
                 "credit_debit_indicator":"DBIT","transaction_amount":{"amount":"123.45","currency":"SEK"},
                 "creditor":{"name":"Invented Shop"},"remittance_information":["OCR 00012345"]},
                {"status":"BOOK","entry_reference":"entry-two","booking_date":day,
                 "credit_debit_indicator":"DBIT","transaction_amount":{"amount":"50","currency":"SEK"},
                 "creditor":{"name":"Invented Other"}},
                {"status":"BOOK","entry_reference":"entry-three","booking_date":day,
                 "credit_debit_indicator":"DBIT","transaction_amount":{"amount":"50","currency":"SEK"},
                 "creditor":{"name":"Invented Other"}},
            ]
    @contextmanager
    def fake_client(environ=None):
        yield Client()
    monkeypatch.setattr(bank_reconcile_web,"open_client",fake_client)


def test_web_reconciliation_explicit_choices_auth_and_replay(panel,monkeypatch):
    client,app,database,settings,account_id=panel
    seed(database,settings,account_id,monkeypatch)
    body={"account_id":account_id,"days":90}
    assert client.post("/api/bank-reconcile/preview",json=body).status_code==401
    headers=login(client)
    assert client.post("/api/bank-reconcile/preview",json=body).status_code==403
    before=load_account_data(database,account_id)
    response=client.post("/api/bank-reconcile/preview",json=body,headers=headers)
    assert response.status_code==200,response.text
    report=response.json()
    assert report["counts"]["matched_payment"]==1
    assert report["counts"]["needs_review"]==2
    assert report["rows"][0]["transaction"]["amount_minor"]=="12345"
    assert report["rows"][0]["choices"][0]["matches"][0]["record_type"]=="payment"
    assert len(report["rows"][1]["choices"])==2
    assert "invented-session-secret" not in response.text and "invented-private-uid" not in response.text
    assert "source_record_id" not in response.text and "targets" not in response.text
    assert load_account_data(database,account_id)==before
    commit={"account_id":account_id,"preview_id":report["preview_id"],
            "selections":[{"row":0,"choice":0},{"row":1,"choice":0}]}
    with TestClient(app,base_url=ORIGIN) as other:
        other_headers=login(other,"member-b")
        assert other.post("/api/bank-reconcile/commit",json=commit,headers=other_headers).status_code==400
    assert client.post("/api/import/commit",json={"preview_id":report["preview_id"]},headers=headers).status_code==400
    assert client.post("/api/bank-reconcile/commit",json={**commit,"selections":[{"row":1,"choice":0},{"row":2,"choice":0}]},headers=headers).status_code==409
    assert client.post("/api/bank-reconcile/commit",json={**commit,"selections":[{"row":0,"choice":24}]},headers=headers).status_code==400
    assert load_account_data(database,account_id)==before
    result=client.post("/api/bank-reconcile/commit",json=commit,headers=headers)
    assert result.status_code==200,result.text
    assert result.json()["imported"]==2
    assert client.post("/api/bank-reconcile/commit",json=commit,headers=headers).json()["replayed"] is True
    data=load_account_data(database,account_id)
    assert sum(r["record_type"]=="booked_transaction" for r in data["records"])==2
    with database.session() as db:
        draft=db.get(ImportPreview,report["preview_id"])
        assert draft.plan["bank_review"]==[]


def test_web_reconciliation_stale_and_unbound_plan(panel,monkeypatch):
    client,_,database,settings,account_id=panel
    seed(database,settings,account_id,monkeypatch)
    headers=login(client)
    body={"account_id":account_id,"days":90}
    report=client.post("/api/bank-reconcile/preview",json=body,headers=headers).json()
    with database.session() as db:
        from household_finance.import_models import ImportRevision
        db.get(ImportRevision,1).revision+=1
        other=Account(alias="unbound")
        db.add(other);db.flush();other_id=other.id
    before=load_account_data(database,account_id)
    response=client.post("/api/bank-reconcile/commit",json={"account_id":account_id,
        "preview_id":report["preview_id"],"selections":[{"row":0,"choice":0}]},headers=headers)
    assert response.status_code==409 and response.json()["error"]=="PREVIEW_STALE"
    assert load_account_data(database,account_id)==before
    response=client.post("/api/bank-reconcile/preview",json={"account_id":other_id,"days":90},headers=headers)
    assert response.status_code==400 and response.json()["error"]=="BANKING_RECONCILE_BINDING_REQUIRED"
