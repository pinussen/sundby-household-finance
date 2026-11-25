import base64
from datetime import datetime, timedelta, timezone
import json
import subprocess

import httpx
import pytest

from household_finance.banking_cli import Callback, REDIRECT, normalize_session, fetch_batches, jwt
from household_finance.enable_banking import EnableBankingClient, save_session, load_session


def account(uid, h, **extras):
    return {"uid": uid, "identification_hash": h, "cash_account_type": "CARD", "currency": "SEK",
            "name": "SYNTHETIC_PRIVATE_FIELD", **extras}


def session(accounts):
    return {"session_id": "00000000-0000-4000-8000-000000000001",
            "aspsp": {"name":"SEB","country":"SE"}, "psu_type":"personal",
            "access": {"valid_until": (datetime.now(timezone.utc)+timedelta(days=1)).isoformat()},
            "accounts": accounts}


A = "00000000-0000-4000-8000-000000000002"
B = "00000000-0000-4000-8000-000000000003"


def test_callback_exact_state_origin_and_single_use():
    cb = Callback()
    assert cb.take(REDIRECT+"?code=synthetic&state="+cb.state) == "synthetic"
    with pytest.raises(ValueError):
        cb.take(REDIRECT+"?code=synthetic&state="+cb.state)
    for url in ["https://example.invalid/callback?code=x&state=", REDIRECT+"?code=x&state=wrong"]:
        cb = Callback()
        with pytest.raises(ValueError):
            cb.take(url)
    cb = Callback()
    cb.deadline = 0
    with pytest.raises(ValueError):
        cb.take(REDIRECT+"?code=x&state="+cb.state)


def test_session_renewal_retains_identity_and_filters_fields(tmp_path):
    first = normalize_session(session([account(A, "synthetic-hash")]))
    second = normalize_session(session([account(B, "synthetic-hash")]), first)
    assert first["accounts"][0]["alias"] == second["accounts"][0]["alias"]
    assert second["accounts"][0]["uid"] == B
    assert "SYNTHETIC_PRIVATE_FIELD" not in json.dumps(second)
    save_session(tmp_path / "secure", second)
    assert load_session(tmp_path / "secure") == second
    with pytest.raises(ValueError, match="BANKING_ACCOUNT_AMBIGUOUS"):
        normalize_session(session([account(A,"synthetic-hash"), account(B,"synthetic-hash")]), first)


def test_preview_fetches_booked_pages_and_preserves_generic_payments():
    stored = normalize_session(session([account(A,"synthetic-hash")]))
    def response(request):
        assert request.url.params["transaction_status"] == "BOOK"
        assert "session_id" not in request.url.params
        row = {"status":"BOOK", "credit_debit_indicator":"DBIT",
               "booking_date":"2030-01-01", "entry_reference":"synthetic-tx",
               "transaction_amount":{"amount":"1.50","currency":"SEK"}}
        return httpx.Response(200, json={"transactions":[row]})
    client = EnableBankingClient("synthetic", transport=httpx.MockTransport(response), base_url="https://unit.test/")
    try:
        [(payload, report)] = fetch_batches(client, stored)
        assert report["accepted"] == 1
        assert payload["transactions"][0]["amount"] == "-1.50"
        assert payload["transactions"][0]["type"] == "unknown"
    finally:
        client.close()


def test_jwt_has_short_lifetime_and_valid_signature(tmp_path):
    key = tmp_path / "synthetic.pem"
    subprocess.run(["openssl","genpkey","-algorithm","RSA","-pkeyopt","rsa_keygen_bits:2048","-out",str(key)],
                   check=True, capture_output=True)
    key.chmod(0o600)
    head, body, sig = jwt("synthetic-app", key).split(".")
    decode = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    assert json.loads(decode(head))["kid"] == "synthetic-app"
    claims = json.loads(decode(body))
    assert claims["exp"] - claims["iat"] == 300
    pub = tmp_path / "public.pem"
    signature = tmp_path / "sig"
    signature.write_bytes(decode(sig))
    subprocess.run(["openssl","pkey","-in",str(key),"-pubout","-out",str(pub)],check=True,capture_output=True)
    subprocess.run(["openssl","dgst","-sha256","-verify",str(pub),"-signature",str(signature)],
                   input=(head+"."+body).encode(),check=True,capture_output=True)
