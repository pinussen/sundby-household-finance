"""Integration tests for the authenticated reconciliation review."""
from contextlib import contextmanager
import pytest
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


@pytest.mark.parametrize("order_state", ["scheduled", "draft"])
def test_foreign_inbox_invoice_settles_on_real_bank_account_and_late_invoice_enriches(storage,monkeypatch,order_state):
    from household_finance.invoice_allocation import project
    from household_finance.forecast import build_overview
    from household_finance.import_schema import ImportError
    from household_finance.plan_admin import summaries
    from test_plan_admin import put
    import pytest
    database,settings=storage
    today=datetime.now(ZoneInfo("Europe/Stockholm")).date()
    day=(today-timedelta(days=1)).isoformat()
    stamp=datetime.now(timezone.utc).isoformat()
    alias="nordea-bank-"+"a"*32
    other_alias="nordea-bank-"+"b"*32
    with database.session() as db:
        inbox=Account(alias="Invented inbox");debit=Account(alias="Invented debit")
        db.add_all([inbox,debit]);db.flush();inbox_id,debit_id=inbox.id,debit.id
    root=settings.data_dir/"enable-banking"
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    session={"bank":"nordea","session_id":"invented-session",
        "valid_until":(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),
        "balance_bindings":{alias:debit_id,other_alias:inbox_id},
        "accounts":[{"alias":a,"kind":"bank","currency":"SEK","uid":"invented-"+str(n)}
                    for n,a in enumerate((alias,other_alias))]}
    save_session(root/"nordea",session)
    def bill(id,name,amount,ref):
        return {"source_record_id":id,"counterparty":name,"amount_minor":amount,
            "reference":ref,"invoice_due_date":day,"invoice_state":"unknown",
            "payment_state":"unknown","evidence_kind":"issuer_document"}
    put(database,inbox_id,"kivra","invoice",[
        bill("bill-one","Invented Optics",20300,"12345678901"),
        bill("bill-two","Invented Optics",16200,"12345678902")])
    batch={"schema_version":"1","batch_id":"invented-order","source":"nordea",
        "source_user_alias":"invented-member","captured_at":stamp,"parser_version":"invented",
        "data_classification":"private","collections":[{"view_type":"payments","observed_at":stamp,
            "scope":{},"coverage":{"state":"partial","rows_observed":1,"pagination_state":"unknown"},
            "records":[{"record_type":"payment","source_record_id":"order","observed_at":stamp,
                "evidence_kind":"bank_ui","counterparty":"Invented broadband","amount_minor":72600,
                "currency":"SEK","direction":"out","payment_state":order_state,"bank_payment_date":day}]}]}
    p=preview_import(database,batch,debit_id,"tester",confirm_account_mapping=True)
    commit_import(database,p["preview_id"],"tester")
    def tx(entry,name,amount,reference):
        return {"status":"BOOK","entry_reference":entry,"booking_date":day,
            "credit_debit_indicator":"DBIT","transaction_amount":{"amount":amount,"currency":"SEK"},
            "creditor":{"name":name},"remittance_information":[reference]}
    booked=[tx("one","Invented Optics","203.00","12345678901"),
            tx("two","Invented Optics","162.00","12345678902"),
            tx("three","Invented broadband","726.00","12345678903")]
    class Client:
        def transactions(self,account,**kwargs):
            return booked if account["alias"]==alias else [tx("other-one","Invented Optics","203.00","12345678901")]
    @contextmanager
    def fake_client(environ=None):
        yield Client()
    monkeypatch.setattr(bank_reconcile_web,"open_client",fake_client)
    def review(plan):
        return bank_reconcile_web.preview_review(database,settings,plan,"tester")
    def approve(report):
        return bank_reconcile_web.commit_review(database,settings,debit_id,"tester",report["preview_id"],
            [{"row":row["index"],"choice":row["choices"][0]["index"]}
             for row in report["rows"] if row["status"].startswith("matched_") or row["reason"]=="review_booked_draft"])
    first=review(debit_id)
    assert first["counts"]["matched_invoice"]==2,first
    assert first["counts"]["matched_payment"] == (1 if order_state == "scheduled" else 0)
    if order_state == "draft":
        row = first["rows"][2]
        assert row["status"] == "needs_review" and row["reason"] == "review_booked_draft"
        assert len(row["choices"]) == 1
        assert row["choices"][0]["matches"][0]["payment_state"] == "draft"
    assert approve(first)["imported"]==3
    if order_state == "draft":
        records = load_account_data(database, debit_id)["records"]
        assert next(r for r in records if r["record_type"]=="payment")["payment_state"] == "draft"
        overview = build_overview(records, [], as_of=today)
        settled = next(r for r in overview["status_rows"] if r["kind"]=="payment")
        assert settled["status"] == "booked" and settled["remaining_minor"] == 0
        assert [e["payment_state"] for e in settled["evidence"]] == ["draft", "booked"]
        assert "UNCONFIRMED_PAYMENT" not in settled["warnings"]
    assert len(load_account_data(database,inbox_id)["records"])==2
    assert len(load_account_data(database,debit_id)["records"])==4
    # Another real account cannot claim the same already settled invoice.
    other=review(inbox_id)
    assert all(not row["choices"] for row in other["rows"])
    # The invoice arrived after the debit was reconciled to its order.
    put(database,inbox_id,"kivra","invoice",[bill("late","Invented broadband",72600,"12345678903")],
        batch_id="invented-late-invoice")
    later=review(debit_id)
    assert later["counts"]["matched_invoice"]==1,later
    assert later["counts"]["already_imported"]==2
    assert approve(later)["imported"]==1
    stored={pid:load_account_data(database,pid) for pid in (inbox_id,debit_id)}
    assert len(stored[debit_id]["records"])==4
    assert len(stored[inbox_id]["records"])==3
    # A verified, reviewed cross-plan link survives loss of current consent.
    plans,unassigned,allocations=project(stored,as_of=today,verified_plans={})
    assert not unassigned and not plans[inbox_id]["records"]
    shown=build_overview(plans[debit_id]["records"],[],as_of=today)
    assert len(shown["invoices"])==3 and all(r["status"]=="booked" for r in shown["invoices"])
    assert len(shown["status_rows"])==3
    assert shown["payment_schedule"]["total_outgoing_minor"]==0
    assert len(review(debit_id)["rows"])==3
    assert review(debit_id)["counts"]["already_imported"]==3
    with database.session() as db:
        assert all(not p["can_archive"] for p in summaries(db,{}))
    # The inverse arrival order also preserves the original cross-plan invoice.
    batch["batch_id"] = "invented-late-draft"
    batch["collections"][0]["records"][0].update(source_record_id="late-order",
        counterparty="Invented Optics", amount_minor=20300, payment_state="draft")
    new_draft = preview_import(database,batch,debit_id,"tester",confirm_account_mapping=True)
    commit_import(database,new_draft["preview_id"],"tester")
    later = review(debit_id)
    row = later["rows"][0]
    assert row["status"] == "needs_review" and row["reason"] == "existing_booking_order"
    assert [target["record_type"] for target in row["linked"]] == ["invoice"]
    assert len(row["choices"]) == 1
    bank_reconcile_web.commit_review(database,settings,debit_id,"tester",later["preview_id"],
                                     [{"row":row["index"], "choice":0}])
    final = review(debit_id)["rows"][0]
    assert final["status"] == "already_imported" and not final["choices"]
    assert [target["record_type"] for target in final["linked"]] == ["payment","invoice"]
    stored = {pid:load_account_data(database,pid) for pid in (inbox_id,debit_id)}
    assert sum(r["record_type"]=="booked_transaction" for r in stored[debit_id]["records"]) == 3
    projected,_,_ = project(stored,as_of=today,verified_plans={})
    final_rows = build_overview(projected[debit_id]["records"],[],as_of=today)["status_rows"]
    assert len(final_rows) == 3 and all(r["status"]=="booked" for r in final_rows)
    assert {e["record_type"] for e in next(r for r in final_rows if r["amount_minor"]==20300)["evidence"]} == {
        "booked_transaction","invoice","payment"}
    # Generic imports still cannot forge a cross-plan settlement.
    with pytest.raises(ImportError,match="ACCOUNT_CONFLICT"):
        put(database,debit_id,"enable-banking-nordea","booked_transaction",
            [{"source_record_id":alias+":fake","counterparty":"Invented Optics","amount_minor":20300,
              "evidence_kind":"statement_import","direction":"out","payment_state":"booked",
              "booked_date":day,"match_state":"linked",
              "linked_invoice":{"source":"kivra","source_user_alias":"invented-member","source_record_id":"bill-one"}}],
            batch_id="invented-forged-link")


def test_review_draft_of_already_settled_order(storage, monkeypatch):
    from household_finance.forecast import build_overview
    db, settings = storage
    now = datetime.now(timezone.utc)
    today = now.astimezone(ZoneInfo("Europe/Stockholm")).date()
    friday = today - timedelta(days=(today.weekday()-4)%7+7)
    saturday = friday + timedelta(days=1)
    alias = "nordea-bank-"+"d"*32
    with db.session() as session:
        plan = Account(alias="Invented clearing"); session.add(plan); session.flush()
        pid = plan.id
    (settings.data_dir/"enable-banking").mkdir(mode=0o700,parents=True,exist_ok=True)
    save_session(settings.data_dir/"enable-banking"/"nordea", {
        "bank":"nordea","session_id":"invented-session","valid_until":(now+timedelta(days=1)).isoformat(),
        "balance_bindings":{alias:pid}, "accounts":[{"alias":alias,"kind":"bank","currency":"SEK","uid":"invented-uid"}]})
    class Client:
        def transactions(self, account, **kwargs):
            return [{"status":"BOOK","entry_reference":"invented-entry","credit_debit_indicator":"DBIT",
                     "booking_date":friday.isoformat(),"transaction_amount":{"amount":"84.37","currency":"SEK"},
                     "creditor":{"name":"Invented Lamps"}}]
    @contextmanager
    def client(environ=None):
        yield Client()
    monkeypatch.setattr(bank_reconcile_web,"open_client",client)
    def put_order(state, payment_day, name):
        stamp = datetime.now(timezone.utc).isoformat()
        item = {"record_type":"payment","observed_at":stamp,"source_record_id":state,"payment_state":state,
                "counterparty":name,"amount_minor":8437,"bank_payment_date":payment_day.isoformat(),
                "currency":"SEK","direction":"out","evidence_kind":"bank_ui"}
        batch = {"schema_version":"1","batch_id":"invented-"+state,"source":"nordea","source_user_alias":"member",
                 "captured_at":stamp,"parser_version":"invented","data_classification":"private",
                 "collections":[{"view_type":"payments","observed_at":stamp,"scope":{},
                                 "coverage":{"state":"partial","rows_observed":1,"pagination_state":"unknown"},
                                 "records":[item]}]}
        preview = preview_import(db,batch,pid,"tester",confirm_account_mapping=True)
        commit_import(db,preview["preview_id"],"tester")
    def review():
        return bank_reconcile_web.preview_review(db,settings,pid,"tester")
    def approve(report):
        return bank_reconcile_web.commit_review(db,settings,pid,"tester",report["preview_id"],[{"row":0,"choice":0}])
    put_order("scheduled",friday,"Invented Lamps")
    assert approve(review())["imported"] == 1
    put_order("draft",saturday,"Konto : PERSONKONTO 000000-0000. Invented Lamps")
    pending = review()
    row = pending["rows"][0]
    assert row["status"] == "needs_review" and row["reason"] == "same_payment_draft"
    assert [r["payment_state"] for r in row["linked"]] == ["scheduled"]
    assert [r["payment_state"] for r in row["choices"][0]["matches"]] == ["draft"]
    assert approve(pending)["imported"] == 1
    assert approve(pending)["replayed"]
    done = review()["rows"][0]
    assert done["status"] == "already_imported" and done["choices"] == []
    assert [r["payment_state"] for r in done["linked"]] == ["scheduled","draft"]
    records = load_account_data(db,pid)["records"]
    overview = build_overview(records,[],as_of=today)
    assert len(overview["status_rows"]) == len(overview["payment_history"]) == 1
    assert overview["status_rows"][0]["status"] == "booked"
    assert {e["payment_state"] for e in overview["status_rows"][0]["evidence"]} == {"scheduled","draft","booked"}
    assert overview["payment_schedule"]["total_outgoing_minor"] == 0
    # A new conflicting observation makes the draft visible again.
    for record in records:
        if record.get("payment_state")=="draft":
            record["amount_minor"] += 1
    assert len(build_overview(records,[],as_of=today)["status_rows"]) == 2
