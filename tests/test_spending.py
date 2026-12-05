import pytest
from sqlalchemy import select

from household_finance.spending import (
    FinancialAccount, SpendingTransaction, import_booked, monthly_spending,
    set_category_rule, set_manual_category,
)


def payload(*transactions, transport="fixture"):
    return {"version": 1, "transport": transport,
            "account": {"alias": "invented-card-01", "kind": "card", "currency": "SEK"},
            "transactions": list(transactions)}


def purchase(source="synthetic-purchase-001", amount="-123.45", **extra):
    return {"source_id": source, "booked_on": "2026-11-02", "merchant": "Example Market", "amount": amount, "currency": "SEK", "type": "purchase", **extra}


def test_import_retry_twins_transport_and_refund_and_bill_payment(storage):
    db, _ = storage
    entries = [purchase(), purchase("synthetic-purchase-002"),
               purchase("synthetic-refund-001", "12.30", type="refund"),
               purchase("synthetic-card-payment-001", "-135.75", type="card_payment")]
    assert import_booked(db, payload(*entries)) == {"inserted": 4, "updated": 0, "unchanged": 0}
    assert import_booked(db, payload(*entries)) == {"inserted": 0, "updated": 0, "unchanged": 4}
    assert import_booked(db, payload(*entries, transport="file")) == {"inserted": 0, "updated": 0, "unchanged": 4}
    spending = monthly_spending(db, 2026, 11)
    assert len(spending) == 3
    assert sum(row["amount_minor"] for row in spending) == -23460


def test_manual_category_survives_reimport_and_rule(storage):
    db, _ = storage
    set_category_rule(db, "Example Market", "Groceries")
    import_booked(db, payload(purchase()))
    with db.session() as session:
        tx = session.scalar(select(SpendingTransaction))
        assert tx.category == "Groceries"
        tx_id = tx.id
    set_manual_category(db, tx_id, "Household")
    import_booked(db, payload(purchase(transport="api")))
    with db.session() as session:
        tx = session.get(SpendingTransaction, tx_id)
        assert tx.category == "Household" and tx.manual_category == "Household"


def test_invalid_input_rolls_back_entire_batch_and_precision(storage):
    db, _ = storage
    good = purchase()
    bad = purchase("synthetic-bad-001", "1.001")
    with pytest.raises(ValueError):
        import_booked(db, payload(good, bad))
    with db.session() as session:
        assert session.scalar(select(SpendingTransaction)) is None
    assert import_booked(db, payload(purchase(amount="-0.01")))["inserted"] == 1
    with db.session() as session:
        assert session.scalar(select(SpendingTransaction)).amount_minor == -1


def test_duplicate_source_in_batch_rejected(storage):
    db, _ = storage
    with pytest.raises(ValueError):
        import_booked(db, payload(purchase(), purchase()))


def test_migration_preserves_existing_bill_data(storage):
    db, _ = storage
    from household_finance.models import Account
    with db.session() as session:
        session.add(Account(alias="synthetic-existing-plan", bank="manual", currency="SEK"))
    from household_finance.migrations import upgrade_database
    upgrade_database(db)
    with db.session() as session:
        assert session.scalar(select(Account).where(Account.alias == "synthetic-existing-plan")) is not None
        assert session.scalar(select(FinancialAccount)) is None


def test_reconciliation_enriches_existing_spending_without_reimport(storage):
    from household_finance.spending import monthly_details, classify_transaction
    from household_finance.import_service import preview_import, commit_import
    from household_finance.models import Account
    db,_=storage
    alias="seb-bank-"+"a"*32
    with db.session() as session:
        plan=Account(alias="Invented bills");session.add(plan);session.flush();pid=plan.id
    cases=[("waste","PREZERO RECYCLING AB BG","purchase","Avfall och återvinning"),
           ("insurance","FOLKSAM","purchase","Försäkring"),
           ("card","AMERICAN EXPRESS 1234/56","card_payment","Kreditkort"),
           ("loan","LÅN 11112222","unknown","Lån"),
           ("other","Invented invoice","unknown",None)]
    transactions=[purchase(source,merchant=name,type="unknown") for source,name,_,_ in cases]
    bank_payload=payload(*transactions,transport="enable-banking")
    bank_payload["account"]={"alias":alias,"kind":"bank","currency":"SEK"}
    import_booked(db,bank_payload)
    assert all(r["event_type"]=="unknown" for r in monthly_details(db,2026,11)["rows"])
    stamp="2026-11-03T12:00:00+00:00"
    def put(source,kind,records,actor="tester"):
        view={"invoice":"invoices","booked_transaction":"booked_transactions"}[kind]
        batch={"schema_version":"1","batch_id":source+"-"+kind,"source":source,
            "source_user_alias":"member" if kind=="invoice" else "local-enable-banking-reconcile",
            "captured_at":stamp,"parser_version":"invented","data_classification":"private",
            "collections":[{"view_type":view,"observed_at":stamp,"scope":{},
                "coverage":{"state":"partial","rows_observed":len(records),"pagination_state":"unknown"},
                "records":[{"record_type":kind,"observed_at":stamp,"amount_minor":12345,
                            "currency":"SEK",**r} for r in records]}]}
        p=preview_import(db,batch,pid,actor,confirm_account_mapping=True)
        commit_import(db,p["preview_id"],actor)
    put("seb","invoice",[{"source_record_id":"bill-"+source,"counterparty":name,
        "evidence_kind":"bank_ui","invoice_due_date":"2026-11-02","invoice_state":"open",
        "payment_state":"unknown"} for source,name,_,_ in cases])
    put("enable-banking-seb","booked_transaction",[{"source_record_id":alias+":"+source,
        "counterparty":name,"evidence_kind":"statement_import","booked_date":"2026-11-02",
        "direction":"out","payment_state":"booked","match_state":"linked",
        "linked_invoice":{"source":"seb","source_user_alias":"member","source_record_id":"bill-"+source}}
        for source,name,_,_ in cases])
    result=monthly_details(db,2026,11)
    rows={r["merchant"]:r for r in result["rows"]}
    for _,name,kind,category in cases:
        row=rows[name]
        assert row["event_type"]==kind
        assert row["category"]==category
        assert row["reconciliation"]["invoice"] is True
        assert row["account"]=="SEB · Invented bills"
    assert len(monthly_spending(db,2026,11))==2
    classify_transaction(db,rows["FOLKSAM"]["id"],"transfer","Custom")
    import_booked(db,bank_payload)
    manual=next(r for r in monthly_details(db,2026,11)["rows"] if r["merchant"]=="FOLKSAM")
    assert manual["event_type"]=="transfer" and manual["category"]=="Custom"
    assert manual["automatic_event_type"]=="purchase" and manual["reconciliation"]["invoice"]


def test_reconciliation_requires_exact_account_and_transaction_identity(storage):
    from household_finance.spending import monthly_details
    from household_finance.spending_evidence import evidence_for_month
    from household_finance.import_models import CurrentRecord
    from household_finance.models import Account
    from datetime import datetime,timezone
    db,_=storage
    alias="seb-bank-"+"a"*32
    p=payload(purchase("actual",merchant="FOLKSAM",type="unknown"),transport="enable-banking")
    p["account"]={"alias":alias,"kind":"bank","currency":"SEK"}
    import_booked(db,p)
    with db.session() as session:
        plan=Account(alias="Invented");session.add(plan);session.flush()
        session.add(CurrentRecord(record_id="unrelated",account_id=plan.id,record_type="booked_transaction",
            observed_at=datetime.now(timezone.utc),data={"source":"enable-banking-seb",
                "source_record_id":alias+":different","account_id":plan.id,"record_id":"unrelated",
                "amount_minor":12345,"booked_date":"2026-11-02"}))
    row=monthly_details(db,2026,11)["rows"][0]
    assert row["event_type"]=="unknown" and row["reconciliation"] is None


def test_remember_merchant_is_explicit_scoped_and_retroactive(storage):
    from household_finance.spending import classify_transaction,monthly_details
    db,_=storage
    a=purchase("a",merchant="Invented service",type="unknown")
    b=purchase("b",merchant="  INVENTED   SERVICE ",type="unknown")
    credit=purchase("credit",merchant="Invented service",amount="10.00",type="unknown")
    other=purchase("other",merchant="Invented service annex",type="unknown")
    import_booked(db,payload(a,b,credit,other))
    with db.session() as session:
        ids={r.source_id:r.id for r in session.scalars(select(SpendingTransaction))}
    classify_transaction(db,ids["b"],"fee","Custom")
    classify_transaction(db,ids["a"],"purchase","Sophämtning",remember_merchant=True)
    future=purchase("future",merchant="Invented service",type="unknown",booked_on="2026-12-03")
    import_booked(db,payload(future))
    p=payload(purchase("different-account",merchant="Invented service",type="unknown"))
    p["account"]["alias"]="invented-card-02"
    import_booked(db,p)
    rows={r["id"]:r for r in monthly_details(db,2026,11)["rows"]}
    assert rows[ids["a"]]["learned_rule"]
    assert rows[ids["b"]]["event_type"]=="fee" and rows[ids["b"]]["category"]=="Custom"
    assert rows[ids["b"]]["automatic_category"]=="Sophämtning"
    assert rows[ids["credit"]]["event_type"]=="unknown"
    assert rows[ids["other"]]["event_type"]=="unknown"
    assert next(r for r in rows.values() if r["account"]=="invented-card-02")["event_type"]=="unknown"
    dec=monthly_details(db,2026,12)
    assert dec["rows"][0]["event_type"]=="purchase" and dec["rows"][0]["category"]=="Sophämtning"
    assert "Sophämtning" in dec["categories"] and "Custom" in dec["categories"]
    classify_transaction(db,ids["a"],None,None,forget_merchant=True)
    assert monthly_details(db,2026,12)["rows"][0]["event_type"]=="unknown"
    assert next(r for r in monthly_details(db,2026,11)["rows"] if r["id"]==ids["b"])["category"]=="Custom"


def test_remember_automatic_category_without_individual_override(storage):
    from household_finance.spending import classify_transaction,monthly_details
    db,_=storage
    import_booked(db,payload(purchase("a"),purchase("b")))
    rows=monthly_details(db,2026,11)["rows"]
    classify_transaction(db,rows[0]["id"],None,"New category",remember_merchant=True)
    rows=monthly_details(db,2026,11)["rows"]
    assert all(r["category"]=="New category" and r["learned_rule"] for r in rows)
    assert sum(r["manual_category"] is None for r in rows)==1
