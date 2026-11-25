import json
import stat

import httpx
import pytest

from household_finance.enable_banking import EnableBankingClient, adapt_transactions, load_session, save_session


def test_session_storage_is_private_and_roundtrips(tmp_path):
    path = save_session(tmp_path / "secure", {"session_id": "synthetic", "accounts": []})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert load_session(path.parent)["session_id"] == "synthetic"
    path.chmod(0o644)
    with pytest.raises(ValueError, match="SESSION_FILE_NOT_PRIVATE"):
        load_session(path.parent)


def test_pages_are_fully_followed_and_loop_fails_closed():
    calls = []
    def handler(request):
        calls.append(request.url.params.get("continuation_key"))
        page = {None: {"transactions": [{"id": 1}], "continuation_key": "next"},
                "next": {"transactions": [{"id": 2}]}}[calls[-1]]
        return httpx.Response(200, json=page)
    client = EnableBankingClient("dummy", transport=httpx.MockTransport(handler), base_url="https://unit.test/")
    assert len(client.transactions({"uid": "acct", "session_id": "sid"})) == 2
    assert calls == [None, "next"]
    client.close()


def test_adapter_keeps_only_booked_stable_ids_and_supported_currency():
    entries = [
        {"status": "booked", "entry_reference": "stable-1", "transaction_id": "volatile", "booking_date": "2026-11-01", "transaction_amount": {"amount": "-12.34", "currency": "SEK"}, "transaction_type": "card", "remittance_information": ["SHOP"]},
        {"status": "pending", "entry_reference": "pending", "booking_date": "2026-11-01", "transaction_amount": {"amount": "-3", "currency": "SEK"}},
        {"status": "booked", "transaction_id": "no-stable-reference", "booking_date": "2026-11-01", "transaction_amount": {"amount": "-3", "currency": "SEK"}},
        {"status": "booked", "entry_reference": "foreign", "booking_date": "2026-11-01", "transaction_amount": {"amount": "-3", "currency": "EUR"}},
    ]
    payload = adapt_transactions(entries, alias="synthetic", kind="card")
    assert len(payload["transactions"]) == 1
    row = payload["transactions"][0]
    assert row["source_id"] == adapt_transactions(entries[:1], alias="synthetic", kind="card")["transactions"][0]["source_id"]
    assert row["amount"] == "-12.34" and row["type"] == "purchase"

def test_actual_book_status_direction_and_generic_payment():
    base = {"status":"BOOK","entry_reference":"synthetic-1","booking_date":"2033-04-17",
            "transaction_amount":{"amount":"12.34","currency":"SEK"},
            "credit_debit_indicator":"DBIT","transaction_type":"payment"}
    credit = dict(base, entry_reference="synthetic-2", credit_debit_indicator="CRDT")
    missing = dict(base, entry_reference="synthetic-3", credit_debit_indicator=None)
    rows = adapt_transactions([base, base, credit, missing], alias="synthetic")["transactions"]
    assert [(r["amount"],r["type"]) for r in rows] == [("-12.34","unknown"),("12.34","unknown")]
    with pytest.raises(ValueError, match="CONFLICTING_ENTRY_REFERENCE"):
        adapt_transactions([base, dict(base, credit_debit_indicator="CRDT")], alias="synthetic")
