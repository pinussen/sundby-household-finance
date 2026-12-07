from datetime import datetime, timezone
from copy import deepcopy

from household_finance.bank_reconcile import match_bookings, reconcile_account, commit_reconciliation
from household_finance.import_service import preview_import, commit_import, load_account_data
from household_finance.forecast import build_overview
from household_finance.models import Account


NOW = datetime(2030,11,26,12,tzinfo=timezone.utc)
DAY = "2030-11-25"


def invoice(**extra):
    return {"record_id":"invoice","record_type":"invoice","source_record_id":"bill",
            "source":"kivra","source_user_alias":"member","data_classification":"private",
            "currency":"SEK","counterparty":"Invented Shop","amount_minor":12345,
            "reference":"00012345","invoice_due_date":DAY,"invoice_state":"unknown",
            "payment_state":"unknown","needs_review":True,"warnings":["UNKNOWN_STATUS"],**extra}


def payment(**extra):
    return {"record_id":"payment","record_type":"payment","source_record_id":"order",
            "source":"seb","source_user_alias":"member","data_classification":"private",
            "currency":"SEK","counterparty":"Invented Shop","amount_minor":12345,
            "bank_payment_date":DAY,"payment_state":"scheduled","direction":"out",
            "linked_invoice_id":"invoice",**extra}


def transaction(**extra):
    return {"source_id":"entry","merchant":"Invented Shop","amount":"-123.45",
            "booked_on":DAY,"currency":"SEK","payment_reference":"00012345",**extra}


def match(rows, current):
    return match_bookings(rows,current,alias="invented",plan_id="plan",observed=NOW)


def test_matching_prefers_signed_payment_and_its_invoice():
    records, counts=match([transaction()],[invoice(),payment()])
    assert counts["matched_payment"]==1 and len(records)==1
    assert records[0]["linked_payment"]["source_record_id"]=="order"
    assert records[0]["linked_invoice"]["source_record_id"]=="bill"
    assert records[0]["reference"]=="00012345"


def test_invoice_requires_reference_and_no_plausible_order():
    assert match([transaction()],[invoice()])[1]["matched_invoice"]==1
    assert match([transaction(payment_reference=None)],[invoice()])[0]==[]
    assert match([transaction(payment_reference="98765")],[invoice()])[0]==[]
    assert match([transaction()],[invoice(),payment(source="nordea")])[0]==[]
    assert match([transaction()],[invoice(),payment(payment_state="draft")])[0]==[]


def test_repeated_or_ambiguous_evidence_is_never_applied():
    assert match([transaction(),transaction(source_id="other")],[invoice(),payment()])[0]==[]
    assert match([transaction()],[invoice(),payment(),payment(record_id="other",source_record_id="other")])[0]==[]
    assert match([transaction()],[invoice(),invoice(record_id="other",source_record_id="other")])[0]==[]
    assert match([transaction()],[invoice(),payment(conflicted=True)])[0]==[]
    assert match([transaction()],[invoice(),payment(),{"record_id":"old","record_type":"booked_transaction",
        "linked_invoice_id":"invoice"}])[0]==[]
    assert match([transaction(amount="123.45")],[invoice(),payment()])[1]["ignored_incoming"]==1


def test_signed_payment_without_invoice_can_be_settled_by_name_amount_and_date():
    order=payment(linked_invoice_id=None)
    records,counts=match([transaction(payment_reference=None)],[order])
    assert counts["matched_payment"]==1 and "linked_invoice" not in records[0]
    assert match([transaction(payment_reference=None,booked_on="2030-11-24")],[order])[0]==[]
    assert match([transaction(payment_reference=None,merchant="different")],[order])[0]==[]


def test_reconcile_preview_commit_is_idempotent_and_removes_paid_need(storage):
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    db,_=storage
    today=datetime.now(ZoneInfo("Europe/Stockholm")).date()
    day=(today-timedelta(days=1)).isoformat()
    stamp=datetime.now(timezone.utc).isoformat()
    with db.session() as s:
        plan=Account(alias="invented-plan")
        s.add(plan);s.flush();plan_id=plan.id
        other=Account(alias="other-plan")
        s.add(other);s.flush();other_id=other.id
    def put(plan_id, source, kind, raw):
        view={"invoice":"invoices","payment":"payments","balance":"balances"}[kind]
        batch={"schema_version":"1","batch_id":source+kind+plan_id,"source":source,
            "source_user_alias":"member","captured_at":stamp,"parser_version":"invented",
            "data_classification":"private","collections":[{"view_type":view,"observed_at":stamp,
            "scope":{},"coverage":{"state":"partial","rows_observed":1,"pagination_state":"unknown"},
            "records":[{"record_type":kind,"observed_at":stamp,"evidence_kind":"bank_ui",
                        "currency":"SEK",**raw}]}]}
        p=preview_import(db,batch,plan_id,"tester",confirm_account_mapping=True)
        commit_import(db,p["preview_id"],"tester")
    bill={"source_record_id":"bill","counterparty":"Invented Shop","amount_minor":12345,
          "reference":"00012345","invoice_due_date":day,"invoice_state":"unknown","payment_state":"unknown"}
    put(plan_id,"kivra","invoice",bill)
    put(other_id,"kivra","invoice",{**bill,"source_record_id":"other-bill"})
    put(plan_id,"seb","payment",{"source_record_id":"order","counterparty":"Invented Shop",
        "amount_minor":12345,"bank_payment_date":day,"payment_state":"scheduled",
        "match_state":"linked","linked_invoice":{"source":"kivra","source_user_alias":"member","source_record_id":"bill"}})
    put(plan_id,"manual","balance",{"source_record_id":"balance","balance_type":"booked","amount_minor":500000})
    session={"valid_until":(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),
             "balance_bindings":{"invented":plan_id},
             "accounts":[{"alias":"invented","kind":"bank","currency":"SEK","uid":"invented"}]}
    class Client:
        def transactions(self,account,**kwargs):
            assert account["alias"]=="invented"
            return [{"status":"BOOK","entry_reference":"bank-entry","booking_date":day,
                     "credit_debit_indicator":"DBIT","transaction_amount":{"amount":"123.45","currency":"SEK"},
                     "creditor":{"name":"Invented Shop"},"remittance_information":["OCR 00012345"]}]
    before=load_account_data(db,plan_id)
    preview=reconcile_account(Client(),db,session,"invented-plan")
    assert preview["matched_payment"]==1 and preview["preview_id"] is None
    assert load_account_data(db,plan_id)==before
    saved=reconcile_account(Client(),db,session,"invented-plan",prepare=True)
    assert saved["preview_id"]
    assert load_account_data(db,plan_id)==before
    result=commit_reconciliation(db,saved["preview_id"],session)
    assert result["counts"]["new"]==1
    assert commit_reconciliation(db,saved["preview_id"],session)["replayed"]
    data=load_account_data(db,plan_id)
    shown=build_overview(data["records"],data["collections"],as_of=today)
    assert shown["invoices"][0]["status"]=="booked"
    assert shown["invoices"][0]["remaining_minor"]==0
    assert shown["view_mode"]=="balance"
    assert shown["payment_schedule"] is None
    assert shown["events"] == []
    assert shown["end_balance_minor"]==500000
    assert len(load_account_data(db,other_id)["records"])==1
    assert reconcile_account(Client(),db,session,"invented-plan")["already_imported"]==1


def test_nordea_reconciliation_uses_only_its_bank():
    records,counts=match_bookings([transaction()],[invoice(),payment(source="nordea")],
        alias="nordea-invented",plan_id="plan",observed=NOW,bank="nordea")
    assert counts["matched_payment"]==1
    assert records[0]["linked_payment"]["source"]=="nordea"
    assert match_bookings([transaction()],[invoice(),payment()],
        alias="nordea-invented",plan_id="plan",observed=NOW,bank="nordea")[0]==[]


def test_review_exposes_manual_candidates_without_changing_strict_match():
    rows = [transaction(payment_reference=None)]
    entries = []
    records, counts = match_bookings(rows,[invoice(),invoice(record_id="other",source_record_id="other")],
        alias="invented",plan_id="plan",observed=NOW,review=entries)
    assert records == []
    assert entries[0]["status"] == "needs_review"
    assert len(entries[0]["options"]) == 2
    assert {o["record"]["linked_invoice"]["source_record_id"] for o in entries[0]["options"]} == {"bill","other"}
    blocked = []
    match_bookings([transaction(payment_reference="99999")],[invoice()],
        alias="invented",plan_id="plan",observed=NOW,review=blocked)
    assert blocked[0]["options"] == []


def test_review_never_offers_other_bank_or_unsigned_order():
    for order in [payment(source="nordea"),payment(payment_state="draft")]:
        entries=[]
        match_bookings([transaction()],[invoice(),order],
            alias="invented",plan_id="plan",observed=NOW,review=entries)
        assert not entries[0]["options"]


def test_recipient_variants_and_weekend_bookings():
    def order(name, id="order", day="2030-11-25"):
        return payment(record_id=id,source_record_id=id,counterparty=name,
                       bank_payment_date=day,linked_invoice_id=None)
    def tx(name, id="entry", day="2030-11-25"):
        return transaction(merchant=name,source_id=id,booked_on=day,payment_reference=None)
    # Synthetic identifiers only; the two names have a known bank UI suffix.
    for left,right in [
        ("PREZERO RECYCLING AB BG","Prezero recycling AB |bg 123-4567"),
        ("AMERICAN EXPRESS 1234/56","American express 1234/5678"),
        ("FOLKSAM","Folksam"),
    ]:
        records,counts=match([tx(left)],[order(right)])
        assert counts["matched_payment"]==1, (left,right)
    for left,right in [
        ("PREZERO RECYCLING AB |bg 123-4567","PREZERO RECYCLING AB |bg 123-4568"),
        ("LÅN 11112222","Lån 11112223"),
        ("AMERICAN EXPRESS 1234/56","American express 1234/569999"),
        ("Invented Shop","Invented Shop Extra"),
    ]:
        assert match([tx(left)],[order(right)])[0]==[]
    # The 23rd is Saturday and 22nd Friday in November 2030.
    # Instead use known calendar dates explicitly: 2030-11-23 Saturday.
    records,counts=match(
        [tx("LÅN 11112222","a","2030-11-22"),tx("LÅN 11112223","b","2030-11-22")],
        [order("Lån 11112223","other","2030-11-23"),
         order("Lån 11112222","correct","2030-11-23")])
    assert counts["matched_payment"]==2
    assert [r["linked_payment"]["source_record_id"] for r in records]==["correct","other"]
    assert match([tx("LÅN 11112222",day="2030-11-24")],
                 [order("Lån 11112222",day="2030-11-25")])[0]==[]
    # A truncated recipient must never choose between two plausible full names.
    assert match([tx("AMERICAN EXPRESS 1234/56")],
                 [order("American express 1234/5678","a"),
                  order("American express 1234/5699","b")])[0]==[]


def test_identical_loan_amounts_stay_distinct_even_after_partial_reconciliation():
    a=payment(record_id="a",source_record_id="a",counterparty="Lån 11112222",linked_invoice_id=None)
    b=payment(record_id="b",source_record_id="b",counterparty="Lån 11112223",linked_invoice_id=None)
    booked={"record_id":"prior","record_type":"booked_transaction","source":"enable-banking-seb",
            "source_user_alias":"local-enable-banking-reconcile","linked_payment_id":"a",
            "counterparty":"LÅN 11112222","amount_minor":12345,"booked_date":DAY,"direction":"out","currency":"SEK"}
    row=transaction(merchant="LÅN 11112223",payment_reference=None)
    records,counts=match([row],[a,b,booked])
    assert counts["matched_payment"]==1
    assert records[0]["linked_payment"]["source_record_id"]=="b"
    entries=[]
    match_bookings([row],[a],alias="invented",plan_id="plan",observed=NOW,review=entries)
    assert entries[0]["options"]==[]


def test_nordea_payment_recipient_prefix_and_known_display_aliases():
    cases=[
        ("Nordea Gold","Nordea Gold"),
        ("Trygg Hansa","Trygg-Hansa Försäkring filial"),
        ("ETC Elhandeln i Stockholm","ETC El - Elhandeln i Stockholm AB"),
    ]
    for merchant,label in cases:
        order=payment(source="nordea",counterparty="Konto : PERSONKONTO 000000-0001. "+label,
                      reference=None,linked_invoice_id=None)
        tx=transaction(merchant=merchant,payment_reference=None)
        review=[]
        records,counts=match_bookings([tx],[order],alias="invented",plan_id="plan",
                                      observed=NOW,bank="nordea",review=review)
        assert counts["matched_payment"]==1 and len(records)==1
        assert review[0]["reason"]=="recipient_nordea"
        assert not match_bookings([tx],[order],alias="invented",plan_id="plan",
                                  observed=NOW,bank="seb")[0]
        conflicting={**order,"reference":"987654"}
        assert not match_bookings([{**tx,"payment_reference":"123456"}],[conflicting],
                    alias="invented",plan_id="plan",observed=NOW,bank="nordea")[0]
        twin={**order,"record_id":"twin","source_record_id":"twin"}
        assert not match_bookings([tx],[order,twin],alias="invented",plan_id="plan",
                                  observed=NOW,bank="nordea")[0]


def test_nordea_recipient_does_not_guess_different_accounts_or_names():
    from household_finance.bank_reconcile import _recipient_match,_different_loans
    prefix="Konto : PERSONKONTO 000000-0001. "
    assert _recipient_match("Nordea Gold",prefix+"Nordea Gold extra",bank="nordea") is None
    assert _recipient_match(prefix+"Nordea Gold","Konto : PERSONKONTO 000000-0002. Nordea Gold",bank="nordea") is None
    assert _recipient_match("Invented Shop","123456. Invented Shop",bank="nordea") is None
    assert _different_loans("Lån 11111111",prefix+"Lån 22222222")


def test_nordea_executed_order_without_statement_entry_can_be_enriched():
    p=payment(source="nordea",linked_invoice_id=None,payment_state="booked",
              counterparty="Konto : PERSONKONTO 000000-0001. Invented Shop",
              bank_payment_date="2030-11-24")
    entries=[]
    records,counts=match_bookings([transaction(payment_reference=None)],[p],
        alias="invented",plan_id="plan",observed=NOW,bank="nordea",review=entries)
    assert counts["matched_payment"]==1 and len(records)==1
    assert records[0]["linked_payment"]["source_record_id"]=="order"
    blocked=[]
    match_bookings([transaction(payment_reference=None)],[{**p,"payment_state":"draft"}],
        alias="invented",plan_id="plan",observed=NOW,bank="nordea",review=blocked)
    assert blocked[0]["reason"]=="unsigned_order" and not blocked[0]["options"]


def test_nordea_unknown_order_status_allows_only_strong_manual_booking():
    order=payment(source="nordea",linked_invoice_id=None,payment_state="unknown",
        evidence_kind="bank_ui",needs_review=True,warnings=["UNKNOWN_STATUS"],
        counterparty="Konto : PERSONKONTO 000000-0001. Invented Shop",
        bank_payment_date="2030-11-24")
    entries=[]
    records,counts=match_bookings([transaction(payment_reference=None)],[order],
        alias="invented",plan_id="plan",observed=NOW,bank="nordea",review=entries)
    assert not records and counts["needs_review"]==1
    assert len(entries[0]["options"])==1
    assert entries[0]["options"][0]["record"]["linked_payment"]["source_record_id"]=="order"
    for variant,tx in [
        ({**order,"warnings":["UNKNOWN_STATUS","OBSERVATION_CONFLICT"]},transaction(payment_reference=None)),
        ({**order,"reference":"999999"},transaction()),
        ({**order,"payment_state":"draft"},transaction(payment_reference=None)),
        (order,transaction(merchant="Different supplier",payment_reference=None)),
        (order,transaction(booked_on="2030-11-23",payment_reference=None))]:
        blocked=[]
        match_bookings([tx],[variant],alias="invented",plan_id="plan",observed=NOW,bank="nordea",review=blocked)
        assert not blocked[0]["options"]
    booking={"record_id":"actual","record_type":"booked_transaction","counterparty":"Invented Shop",
        "source_record_id":"invented:entry","source":"enable-banking-nordea","amount_minor":12345,
        "currency":"SEK","direction":"out","payment_state":"booked","booked_date":DAY,
        "evidence_kind":"statement_import","linked_payment_id":"payment"}
    result=build_overview([order,booking],[],as_of=NOW.date())
    assert len(result["status_rows"])==1
    assert result["status_rows"][0]["status"]=="booked"
    assert result["payment_schedule"]["total_outgoing_minor"]==0
    assert order["needs_review"] is True


def test_nordea_not_scheduled_order_can_be_reviewed_with_independent_debit():
    p=payment(source="nordea",linked_invoice_id=None,payment_state="not_scheduled",
              evidence_kind="bank_ui",status_original="Ej inlagd för betalning",
              counterparty="Konto : PERSONKONTO 000000-0001. Invented Shop",
              bank_payment_date="2030-11-24")
    entries=[]
    records,counts=match_bookings([transaction(payment_reference=None)],[p],
        alias="invented",plan_id="plan",observed=NOW,bank="nordea",review=entries)
    assert not records and counts["needs_review"]==1
    assert len(entries[0]["options"])==1
    assert entries[0]["options"][0]["matches"][0]["payment_state"]=="not_scheduled"
    assert entries[0]["options"][0]["matches"][0]["status_original"]=="Ej inlagd för betalning"


def test_unsigned_nordea_order_requires_unique_independent_debit_and_manual_choice():
    order = payment(source="nordea", payment_state="draft", linked_invoice_id=None, evidence_kind="bank_ui",
                    reference=None, bank_payment_date="2030-11-24",
                    counterparty="Konto : PERSONKONTO 000000-0001. Invented Shop")
    debit = transaction()
    def choices(rows, orders, **kwargs):
        review = []
        automatic, _ = match_bookings(rows, orders, alias="invented", plan_id="plan", bank="nordea",
                                      observed=NOW, review=review, **kwargs)
        assert not automatic
        return [option for entry in review for option in entry["options"]]
    assert len(choices([debit], [order])) == 1
    assert len(choices([{**debit, "payment_reference":None}], [order])) == 1
    assert not choices([debit], [order, {**order, "record_id":"another-order"}])
    assert not choices([debit, {**debit, "source_id":"another-debit"}], [order])
    assert not choices([debit], [order], reserved_targets={"payment"})
    assert not choices([debit], [{**order, "reference":"987654"}])
    assert not choices([{**debit, "merchant":"Elsewhere"}], [order])
    assert not choices([{**debit, "booked_on":"2030-11-15"}], [order])
    assert not choices([debit], [{**order, "conflicted":True}])
    assert not choices([debit], [{**order, "payment_state":"failed"}])
    assert not choices([debit], [{**order, "source":"seb"}])


def test_late_draft_cannot_replace_or_share_a_reviewed_booking():
    from household_finance.bank_reconcile import ACTOR
    from household_finance.import_service import record_identity
    source = "enable-banking-nordea"
    booking = {"record_type":"booked_transaction","record_id":record_identity(source,ACTOR,"plan","booked_transaction","invented:entry"),
               "source":source,"source_record_id":"invented:entry","source_user_alias":ACTOR,
               "data_classification":"private","evidence_kind":"statement_import","direction":"out",
               "payment_state":"booked","currency":"SEK","amount_minor":12345,"booked_date":DAY,"linked_invoice_id":"invoice"}
    order = payment(source="nordea",payment_state="draft",linked_invoice_id=None,evidence_kind="bank_ui")
    def options(records, rows=None):
        review = []
        automatic,_ = match_bookings(rows or [transaction()], records, alias="invented",plan_id="plan",
                                     bank="nordea",observed=NOW,review=review)
        assert not automatic
        return review[0]["options"]
    assert len(options([booking, invoice(), order])) == 1
    assert not options([{**booking,"linked_payment_id":"older"},invoice(),order])
    assert not options([booking,invoice(),order,payment(record_id="older",source_record_id="older")])
    assert not options([booking,invoice(),order],[transaction(),transaction(source_id="second")])
    assert not options([booking,invoice(),{**order,"reference":"998877"}],[transaction(payment_reference=None)])
    assert not options([booking,invoice(),{**order,"conflicted":True}])


def test_secondary_draft_requires_one_compatible_order_and_debit_on_same_account():
    from household_finance.bank_reconcile import ACTOR
    from household_finance.import_service import record_identity
    source = "enable-banking-nordea"
    order = payment(source="nordea",account_id="plan",linked_invoice_id=None,evidence_kind="bank_ui")
    draft = {**order,"record_id":"draft","source_record_id":"other-view","payment_state":"draft"}
    booking = {"record_id":record_identity(source,ACTOR,"plan","booked_transaction","invented:entry"),
               "source_record_id":"invented:entry","source_user_alias":ACTOR,"source":source,"account_id":"plan",
               "record_type":"booked_transaction","data_classification":"private","evidence_kind":"statement_import",
               "linked_payment_id":"payment","counterparty":"Invented Shop","currency":"SEK","direction":"out",
               "payment_state":"booked","amount_minor":12345,"booked_date":DAY}
    def choices(current,rows=None):
        review = []
        automatic,_ = match_bookings(rows or [transaction()],current,alias="invented",plan_id="plan",
                                     bank="nordea",observed=NOW,review=review)
        assert not automatic
        return review[0]["options"]
    assert choices([booking,order,draft])[0]["reviewed_draft_id"] == "draft"
    for changed in ({"source":"seb"},{"account_id":"other"},{"linked_invoice_id":"invoice"},
                    {"reference":"1234567"},{"bank_payment_date":"2030-12-12"},
                    {"counterparty":"Invented Boats"},{"payment_state":"scheduled"},{"conflicted":True}):
        assert not choices([booking,order,{**draft,**changed}])
    assert not choices([booking,order,draft,{**draft,"record_id":"competing"}])
    assert not choices([booking,order,draft],[transaction(),transaction(source_id="other")])
    assert not choices([booking,order,draft,{**booking,"record_id":"another","linked_payment_id":"draft"}])
