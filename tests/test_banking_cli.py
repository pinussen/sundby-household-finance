import base64
from datetime import date, datetime, timedelta, timezone
import json
import subprocess

import httpx
import pytest

from household_finance.banking_cli import Callback, REDIRECT, normalize_session, fetch_batches, jwt, balance_binding, balance_batches, sync_window, run_sync, authorization_url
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


def test_balance_binding_and_checkpoint_survive_renewal():
    first_raw = session([account(A,"synthetic-hash",account_id={"iban":"SE000000001234"})])
    first_raw["accounts"][0]["cash_account_type"] = "CACC"
    first_raw["access"]["balances"] = True
    first = normalize_session(first_raw)
    alias = first["accounts"][0]["alias"]
    assert first["accounts"][0]["tail"] == "1234"
    assert "SE000000001234" not in json.dumps(first)
    first["balance_bindings"] = balance_binding(first, alias, A)
    first["last_sync_on"] = "2030-01-05"
    second_raw = session([account(B,"synthetic-hash")])
    second_raw["accounts"][0]["cash_account_type"] = "CACC"
    second_raw["access"]["balances"] = True
    second = normalize_session(second_raw, first)
    assert second["balance_bindings"] == {alias:A}
    assert second["last_sync_on"] == "2030-01-05"
    assert sync_window(second,date(2030,1,20),90,7) == (date(2029,12,29),date(2030,1,20))
    with pytest.raises(ValueError,match="BANKING_BALANCE_BINDING_CONFLICT"):
        balance_binding(second,alias,B)
    with pytest.raises(ValueError,match="BANKING_BALANCE_CONSENT_REQUIRED"):
        balance_batches(None,{**second,"balance_access":False})
    with pytest.raises(ValueError,match="BANKING_BOUND_ACCOUNT_MISSING"):
        balance_batches(None,{**second,"accounts":[]})


def test_scheduled_sync_imports_spending_and_explicitly_bound_balances(storage):
    from household_finance.models import Account
    from household_finance.import_service import load_account_data
    from household_finance.spending import monthly_details
    from zoneinfo import ZoneInfo
    database, settings = storage
    with database.session() as db:
        plan = Account(alias="invented-payment-plan")
        db.add(plan)
        db.flush()
        plan_id = plan.id
    raw = session([account(A,"synthetic-bank"),account(B,"synthetic-card")])
    raw["accounts"][0]["cash_account_type"] = "CACC"
    raw["access"]["balances"] = True
    connected = normalize_session(raw)
    connected["balance_bindings"] = balance_binding(connected, connected["accounts"][0]["alias"], plan_id)
    today = datetime.now(ZoneInfo("Europe/Stockholm")).date()
    class Client:
        def transactions(self, account, *, date_from, date_to):
            assert date_from <= today <= date_to
            return [{"status":"BOOK","credit_debit_indicator":"DBIT",
                     "booking_date":today.isoformat(),"entry_reference":"invented-entry",
                     "transaction_amount":{"amount":"10.00","currency":"SEK"}}]
        def balances(self, account):
            assert account["kind"] == "bank"
            return [{"balance_type":"ITBD","balance_amount":{"amount":"5000.00","currency":"SEK"},
                     "reference_date":today.isoformat()}]
    directory = settings.data_dir / "enable-banking"
    save_session(directory, connected)
    result = run_sync(Client(),database,directory,connected)
    assert result["inserted"] == 2 and result["balance_accounts"] == 1
    records = load_account_data(database,plan_id)["records"]
    assert len(records) == 1 and records[0]["balance_type"] == "booked"
    assert records[0]["amount_minor"] == 500000
    stored = load_session(directory)
    assert stored["last_sync_on"] == today.isoformat()
    second = run_sync(Client(),database,directory,stored)
    assert second["inserted"] == 0 and second["unchanged"] == 2
    assert len(load_account_data(database,plan_id)["records"]) == 1
    assert len(monthly_details(database,today.year,today.month)["rows"]) == 2


@pytest.mark.parametrize("host", ["auth.enablebanking.com", "tilisy.enablebanking.com"])
def test_authorization_accepts_both_documented_enable_banking_hosts(host):
    url = f"https://{host}/synthetic-auth?request=synthetic%2Fvalue"
    assert authorization_url(url) == url


@pytest.mark.parametrize("url", [
    "http://tilisy.enablebanking.com/",
    "https://tilisy.enablebanking.com.example.invalid/",
    "https://other.enablebanking.com/",
    "https://tilisy.enablebanking.com@evil.example/",
    "https://user@auth.enablebanking.com/",
    "https://auth.enablebanking.com:443/",
    "https://auth.enablebanking.com./",
    "https://auth.enablebanking.com/#fragment",
    "https://auth.enablebanking.com/#",
    "https://auth.enablebanking.com/\\evil.example",
    "https://auth.enablebanking.com/\nexample",
    " https://auth.enablebanking.com/",
    "//auth.enablebanking.com/",
    "https://[malformed/",
    None,
    "https://auth.enablebanking.com/" + "a" * 17000,
])
def test_authorization_rejects_untrusted_or_ambiguous_urls(url):
    with pytest.raises(ValueError, match="^BANKING_AUTH_URL_INVALID$"):
        authorization_url(url)


def test_distinct_primary_hashes_can_share_alternative_hashes_and_renew():
    first = normalize_session(session([
        account(A, "primary-a", identification_hashes=["primary-a", "shared"]),
        account(B, "primary-b", identification_hashes=["primary-b", "shared"]),
    ]))
    aliases = {b["primary_hash"]: b["alias"] for b in first["bindings"]}
    assert len(set(aliases.values())) == 2
    assert "shared" not in json.dumps(first)
    first["last_sync_on"] = "2030-01-05"
    renewed = normalize_session(session([
        account(A, "primary-b", identification_hashes=["primary-a", "shared"]),
        account(B, "primary-a", identification_hashes=["primary-b", "shared"]),
    ]), first)
    assert [(a["uid"], a["alias"]) for a in renewed["accounts"]] == [
        (A, aliases["primary-b"]), (B, aliases["primary-a"])]
    assert renewed["last_sync_on"] == "2030-01-05"


def test_duplicate_primary_or_session_uid_is_still_ambiguous():
    with pytest.raises(ValueError, match="BANKING_ACCOUNT_AMBIGUOUS"):
        normalize_session(session([account(A,"primary-a"), account(B,"primary-a")]))
    with pytest.raises(ValueError, match="BANKING_ACCOUNT_AMBIGUOUS"):
        normalize_session(session([account(A,"primary-a"), account(A,"primary-b")]))
    first = normalize_session(session([account(A,"primary-a")]))
    changed = account(B,"primary-a")
    changed["cash_account_type"] = "CACC"
    with pytest.raises(ValueError, match="BANKING_ACCOUNT_CONFLICT"):
        normalize_session(session([changed]), first)


def test_legacy_binding_recovers_only_original_primary_from_alias():
    item = account(A, "original")
    item["cash_account_type"] = "CACC"
    first = normalize_session(session([item]))
    alias = first["accounts"][0]["alias"]
    first["balance_bindings"] = balance_binding(first, alias, A)
    first["last_sync_on"] = "2030-01-05"
    first["bindings"][0].pop("primary_hash")
    first["bindings"][0]["hashes"] = ["original","other-primary","shared"]
    new = account(B,"other-primary",identification_hashes=["original","shared"])
    new["cash_account_type"] = "CACC"
    renewed = normalize_session(session([new,item]), first)
    assert renewed["accounts"][1]["alias"] == alias
    assert renewed["accounts"][0]["alias"] != alias
    assert renewed["balance_bindings"] == {alias:A}
    # The newly discovered account has never been synced.
    assert renewed["last_sync_on"] is None
    assert renewed["bindings"][0]["primary_hash"] == "original"
    first["bindings"][0]["hashes"] = ["other-primary","shared"]
    with pytest.raises(ValueError, match="BANKING_ACCOUNT_CONFLICT"):
        normalize_session(session([item]), first)


def test_ambiguous_stored_bindings_are_not_silently_overwritten():
    first = normalize_session(session([account(A,"primary-a")]))
    first["bindings"].append(dict(first["bindings"][0]))
    with pytest.raises(ValueError, match="BANKING_ACCOUNT_AMBIGUOUS"):
        normalize_session(session([account(B,"primary-a")]), first)


def test_multiple_banks_keep_legacy_session_and_identity_separate(tmp_path):
    from household_finance.banking_cli import bank_directory, read_bank_session, _check_plan_bindings
    root=tmp_path/"secure"
    seb=normalize_session(session([account(A,"same-primary")]))
    raw=session([account(A,"same-primary")])
    raw["aspsp"]={"name":"Nordea","country":"SE"}
    nordea=normalize_session(raw,bank="nordea")
    assert seb["accounts"][0]["alias"].startswith("seb-")
    assert nordea["accounts"][0]["alias"].startswith("nordea-")
    assert seb["accounts"][0]["alias"]!=nordea["accounts"][0]["alias"]
    legacy={k:v for k,v in seb.items() if k!="bank"}
    save_session(root,legacy)
    assert read_bank_session(root,"seb")==legacy
    assert read_bank_session(root,"nordea") is None
    save_session(bank_directory(root,"nordea"),nordea)
    assert read_bank_session(root,"seb")==legacy
    assert read_bank_session(root,"nordea")==nordea
    with pytest.raises(ValueError,match="BANKING_WRONG_PROVIDER"):
        normalize_session(raw,legacy,bank="nordea")
    seb["balance_bindings"]={"a":A}
    nordea["balance_bindings"]={"b":A}
    with pytest.raises(ValueError,match="BANKING_BALANCE_BINDING_CONFLICT"):
        _check_plan_bindings([seb,nordea])


def test_new_account_resets_initial_history_window():
    first=normalize_session(session([account(A,"primary-a")]))
    first["last_sync_on"]="2030-01-05"
    same=normalize_session(session([account(A,"primary-a")]),first)
    assert same["last_sync_on"]=="2030-01-05"
    added=normalize_session(session([account(A,"primary-a"),account(B,"primary-b")]),first)
    assert added["last_sync_on"] is None
    assert added["accounts"][0]["alias"]==first["accounts"][0]["alias"]


def test_all_bank_sync_continues_when_one_bank_fails(tmp_path,monkeypatch):
    from household_finance import banking_cli as cli
    root=tmp_path/"secure"
    seb=normalize_session(session([account(A,"primary-a")]))
    raw=session([account(B,"primary-b")])
    raw["aspsp"]={"name":"Nordea","country":"SE"}
    nordea=normalize_session(raw,bank="nordea")
    save_session(root,seb)
    save_session(cli.bank_directory(root,"nordea"),nordea)
    calls=[]
    def fake_run(client,db,directory,session,**kwargs):
        calls.append((session["bank"],directory))
        if session["bank"]=="seb":
            raise ValueError("BANKING_SESSION_EXPIRED")
        return {"result":"BANKING_SYNC_DONE"}
    monkeypatch.setattr(cli,"run_sync",fake_run)
    result=cli.run_all_banks(None,None,root)
    assert result["result"]=="BANKING_SYNC_PARTIAL"
    assert result["banks"]["seb"]["error"]=="BANKING_SESSION_EXPIRED"
    assert result["banks"]["nordea"]["result"]=="BANKING_SYNC_DONE"
    assert calls==[("seb",root),("nordea",root/"nordea")]


def test_scheduled_sync_honors_pause_and_manual_sync_overrides(tmp_path,monkeypatch):
    from household_finance import banking_cli as cli
    root=tmp_path/"secure"
    first=normalize_session(session([account(A,"synthetic-a")]))
    first["auto_sync"]=False
    save_session(root,first)
    calls=[]
    def fake(*args,**kwargs):
        calls.append(True)
        return {"result":"BANKING_SYNC_DONE"}
    monkeypatch.setattr(cli,"run_sync",fake)
    assert cli.run_all_banks(None,None,root,scheduled=True)["banks"]["seb"]["result"]=="BANKING_SYNC_SKIPPED"
    assert not calls
    assert cli.run_all_banks(None,None,root)["banks"]["seb"]["result"]=="BANKING_SYNC_DONE"
    assert len(calls)==1
    assert normalize_session(session([account(B,"synthetic-a")]),first)["auto_sync"] is False


def test_rate_limit_persists_skips_without_extending_and_keeps_other_bank_running(tmp_path,monkeypatch):
    from household_finance import banking_cli as cli
    from household_finance.enable_banking import BankRateLimited
    root=tmp_path/"secure"
    seb=normalize_session(session([account(A,"synthetic-a")]))
    raw=session([account(B,"synthetic-b")]);raw["aspsp"]=cli.BANKS["nordea"]
    nordea=normalize_session(raw,bank="nordea")
    save_session(root,seb);save_session(root/"nordea",nordea)
    calls=[]
    def fake(client,db,directory,current,**kwargs):
        calls.append(current["bank"])
        if current["bank"]=="seb":raise BankRateLimited("28800")
        return {"result":"BANKING_SYNC_DONE"}
    monkeypatch.setattr(cli,"run_sync",fake)
    report=cli.run_all_banks(None,None,root)
    assert report["banks"]["seb"]["error"]=="ENABLE_BANKING_HTTP_429"
    stored=load_session(root)
    until=stored["retry_not_before"]
    assert cli._expiry(until)>datetime.now(timezone.utc)+timedelta(hours=7)
    assert calls==["seb","nordea"]
    assert cli.run_all_banks(None,None,root)["banks"]["seb"]["result"]=="BANKING_SYNC_DEFERRED"
    assert calls==["seb","nordea","nordea"]
    assert load_session(root)==stored
    renewed=normalize_session(session([account(A,"synthetic-a")]),stored)
    assert renewed["retry_not_before"]==until
    assert cli.retry_active({"last_sync_result":{"error":"ENABLE_BANKING_HTTP_429",
                            "at":datetime.now(timezone.utc).isoformat()}})
    with pytest.raises(ValueError,match="BANKING_RATE_LIMIT_PAUSED"):
        with cli.account_read_guard(root,stored):
            pytest.fail("A blocked read must not run")
