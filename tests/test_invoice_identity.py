from datetime import date
from household_finance.invoice_identity import canonical_invoices
from household_finance.forecast import build_overview

def invoice(source, rid, **extra):
    return {"record_id":rid,"record_type":"invoice","source_record_id":rid,"source":source,
            "source_user_alias":"invented","account_id":"plan","data_classification":"private",
            "counterparty":"American Express","reference":"123456789","amount_minor":10000,
            "currency":"SEK","invoice_due_date":"2030-12-27","invoice_state":"open",
            "payment_state":"unknown","needs_review":True,"warnings":["UNKNOWN_STATUS"],
            "observed_at":"2030-12-03T12:00:00+00:00","evidence_kind":"issuer_document",
            **extra}

def test_invoice_projection_order_independent_and_bank_status():
    doc=invoice("amex-pdf","pdf")
    bank=invoice("seb","bank",counterparty="American Express 1234/5678",reference=None,
                 payment_state="scheduled",needs_review=False,warnings=[],evidence_kind="bank_ui")
    p={"record_id":"pay","record_type":"payment","source":"seb","source_record_id":"pay",
       "counterparty":"American Express","amount_minor":10000,"currency":"SEK","direction":"out",
       "bank_payment_date":"2030-12-27","payment_state":"scheduled","linked_invoice_id":"pdf",
       "observed_at":"2030-12-03T12:00:00+00:00","evidence_kind":"bank_ui"}
    for rows in ([doc,bank,p],[bank,p,doc]):
        merged=canonical_invoices(rows)
        bill=next(r for r in merged if r["record_type"]=="invoice")
        assert bill["record_id"]=="bank" and bill["reference"]=="123456789"
        assert len(bill["invoice_sources"])==2 and bill["payment_state"]=="scheduled"
        assert next(r for r in merged if r["record_type"]=="payment")["linked_invoice_id"]=="bank"
        result=build_overview(rows,[],as_of=date(2030,12,4))
        assert len(result["invoices"])==1
        assert result["payment_schedule"]["total_outgoing_minor"]==10000
        assert result["invoices"][0]["status"]=="scheduled"
    assert doc["reference"]=="123456789" and bank["reference"] is None

def test_no_merge_conflicting_refs_dates_amounts_plans_and_ambiguity():
    doc=invoice("amex-pdf","doc")
    for changes in ({"reference":"987654321"},{"invoice_due_date":"2030-12-28"},
                    {"amount_minor":10001},{"account_id":"other"},{"invoice_state":"cancelled"}):
        bank=invoice("seb","bank",**changes)
        assert len(canonical_invoices([doc,bank]))==2
    both=[doc,invoice("seb","a"),invoice("seb","b")]
    result=canonical_invoices(both)
    assert len(result)==3
    assert all("INVOICE_IDENTITY_AMBIGUOUS" in r["warnings"] for r in result)

def test_kivra_bank_shared_reference_not_amount_only():
    a=invoice("kivra","a",counterparty="Invented Company")
    b=invoice("nordea","b",counterparty="Invented Company")
    assert len(canonical_invoices([a,b]))==1
    assert len(canonical_invoices([a,{**b,"reference":None}]))==2
