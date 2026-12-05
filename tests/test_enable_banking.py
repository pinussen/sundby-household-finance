import json
import stat

import httpx
import pytest

from household_finance.enable_banking import EnableBankingClient, adapt_balances, adapt_transactions, load_session, save_session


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


def test_balance_endpoint_and_strict_types():
    from datetime import datetime, timezone
    observed = datetime(2030, 1, 5, 12, tzinfo=timezone.utc)
    items = [
        {"balance_type":"ITBD","balance_amount":{"amount":"-123.45","currency":"SEK"},"reference_date":"2030-01-05"},
        {"balance_type":"ITAV","balance_amount":{"amount":"90.00","currency":"SEK"},"reference_date":"2030-01-05"},
        {"balance_type":"CLBD","balance_amount":{"amount":"999.99","currency":"SEK"},"reference_date":"2030-01-04"},
        {"balance_type":"INFO","balance_amount":{"amount":"9999","currency":"SEK"}},
        {"balance_type":"ITBD","balance_amount":{"amount":"2.345","currency":"SEK"}},
        {"balance_type":"ITBD","balance_amount":{"amount":"20","currency":"EUR"}},
        {"balance_type":"ITBD","balance_amount":{"amount":"3","currency":"SEK"},"reference_date":"2030-01-06"},
    ]
    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/accounts/synthetic/balances"
        return httpx.Response(200, json={"balances":items})
    client = EnableBankingClient("dummy", transport=httpx.MockTransport(handler), base_url="https://unit.test/")
    try:
        rows = adapt_balances(client.balances({"uid":"synthetic"}), alias="fake", observed_at=observed)
        assert [(row["balance_type"],row["amount_minor"]) for row in rows] == [("booked",-12345),("available",9000)]
        assert rows[0]["effective_at"] is None
        assert rows[0]["reservations_included"] is None
    finally:
        client.close()
    with pytest.raises(ValueError, match="BANKING_BALANCE_CONFLICT"):
        adapt_balances([items[0],{**items[0],"balance_amount":{"amount":"1.00","currency":"SEK"}}],
                       alias="fake", observed_at=observed)
    assert adapt_balances(items[2:3],alias="fake",observed_at=observed) == []


@pytest.mark.parametrize("raw, expected", [
    ("123.450", 12345),
    ("-123.450", -12345),
    ("0.000", 0),
    ("-0.000", 0),
    ("12.30000", 1230),
    ("12.3", 1230),
    ("12", 1200),
    ("00012.3400", 1234),
    ("92233720368547758.0700", 2**63 - 1),
    ("-92233720368547758.0800", -(2**63)),
])
def test_balance_amount_accepts_exact_minor_units_with_trailing_zeroes(raw, expected):
    from datetime import datetime, timezone
    observed = datetime(2030, 1, 5, 12, tzinfo=timezone.utc)
    for kind in ("ITBD", "ITAV"):
        rows = adapt_balances([{"balance_type":kind,
            "balance_amount":{"amount":raw,"currency":"SEK"},
            "reference_date":"2030-01-05"}],
            alias="fake", observed_at=observed)
        assert len(rows) == 1
        assert rows[0]["amount_minor"] == expected


@pytest.mark.parametrize("raw", [
    "123.451", "-123.451", "0.001", "0.00000000000000000000000000000000001",
    "123.45001", "92233720368547758.08", "-92233720368547758.09",
    "1e2", "NaN", "Infinity", "123,450", "123.", ".45", " 123.450",
    "9" * 300, 123.45, None,
])
def test_balance_amount_rejects_fractional_ore_overflow_and_invalid_formats(raw):
    from datetime import datetime, timezone
    observed = datetime(2030, 1, 5, 12, tzinfo=timezone.utc)
    assert adapt_balances([{"balance_type":"ITBD",
        "balance_amount":{"amount":raw,"currency":"SEK"},
        "reference_date":"2030-01-05"}],
        alias="fake", observed_at=observed) == []


def test_remittance_reference_is_preserved_only_when_unambiguous():
    base={"status":"BOOK","entry_reference":"entry","booking_date":"2033-04-17",
          "transaction_amount":{"amount":"12.34","currency":"SEK"},
          "credit_debit_indicator":"DBIT"}
    for remittance, expected in [
        (["OCR: 00012345"],"00012345"), (["00012345","OCR 00012345"],"00012345"),
        (["OCR 00012345","00067890"],None), (["Shop 12345"],None),
        (["123-4567"],None), (["private prose"],None)]:
        row=adapt_transactions([{**base,"remittance_information":remittance}],alias="invented")["transactions"][0]
        assert row.get("payment_reference")==expected
