"""Personal access and the reviewed import flow, using private synthetic DBs."""

import json
from copy import deepcopy
from importlib.resources import files
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from household_finance.auth import AuthError, WebSettings, set_password
from household_finance.cli import _demo_init
from household_finance.config import ConfigurationError, Settings
from household_finance.import_schema import ImportError as ImportFailure
from household_finance.import_service import commit_import, load_account_data, preview_import
from household_finance.models import Account
from household_finance.web import COOKIE, create_app


ORIGIN = "https://finance.example.invalid"
ENV = {"HOUSEHOLD_FINANCE_PUBLIC_ORIGIN": ORIGIN}
PASSWORD = "Entirely-invented-test-password"


def login(client, username="member-a"):
    response = client.post("/api/login", json={"username": username, "password": PASSWORD},
                           headers={"origin": ORIGIN, "x-household-request": "1"})
    assert response.status_code == 200
    return {"origin": ORIGIN, "x-household-request": "1", "x-csrf-token": response.json()["csrf"]}


@pytest.fixture
def panel(storage):
    database, settings = storage
    set_password(settings, "member-a", PASSWORD, environ=ENV)
    set_password(settings, "member-b", PASSWORD, environ=ENV)
    with database.session() as session:
        account = Account(alias="demo-account", bank="synthetic")
        session.add(account)
    app = create_app(settings, database=database, environ=ENV)
    with TestClient(app, base_url=ORIGIN) as client:
        yield client, app, database, settings, account.id


def test_personal_logins_share_data_but_anonymous_access_is_denied(panel):
    client, app, _, _, account_id = panel
    assert client.get("/api/accounts").status_code == 401
    assert client.post("/api/import/preview", content=b"{}").status_code == 401
    assert client.get("/").status_code == 200
    assert "no-store" in client.get("/").headers["cache-control"]
    headers = login(client)
    assert client.get("/api/session").json()["username"] == "member-a"
    assert client.get("/api/accounts").json()["accounts"][0]["id"] == account_id
    with TestClient(app, base_url=ORIGIN) as other:
        login(other, "member-b")
        assert other.get("/api/session").json()["username"] == "member-b"
        assert other.get("/api/accounts").json() == client.get("/api/accounts").json()
    token = client.cookies.get(COOKIE)
    assert client.post("/api/logout", json={}, headers=headers).status_code == 200
    assert client.get("/api/accounts", headers={"cookie": f"{COOKIE}={token}"}).status_code == 401


def test_cookie_origin_host_and_csrf_guards(panel):
    client, _, _, _, _ = panel
    response = client.post("/api/login", json={"username":"member-a", "password": PASSWORD},
                           headers={"origin":ORIGIN, "x-household-request":"1"})
    cookie = response.headers["set-cookie"].lower()
    assert all(flag in cookie for flag in ["httponly", "secure", "samesite=strict"])
    csrf = response.json()["csrf"]
    for headers in [
        {"origin": "https://wrong.example.invalid", "x-household-request":"1", "x-csrf-token":csrf},
        {"origin": ORIGIN, "x-household-request":"1"},
    ]:
        assert client.post("/api/accounts", json={"alias":"Must not be created"}, headers=headers).status_code == 403
    assert client.get("/api/accounts", headers={"host":"wrong.example.invalid"}).status_code == 400
    assert client.get("http://finance.example.invalid/api/accounts").status_code == 403
    assert len(client.get("/api/accounts").json()["accounts"]) == 1


def test_every_script_and_stylesheet_in_the_panel_is_served(panel):
    client, _, _, _, _ = panel

    class Assets(HTMLParser):
        def __init__(self):
            super().__init__()
            self.paths = []

        def handle_starttag(self, tag, attrs):
            attributes = dict(attrs)
            if tag == "script" and "src" in attributes:
                self.paths.append(attributes["src"])
            if tag == "link" and attributes.get("rel") == "stylesheet":
                self.paths.append(attributes["href"])

    assets = Assets()
    assets.feed(client.get("/").text)
    assert "/assets/panel-tabs.js" in assets.paths
    for path in assets.paths:
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.content == files("household_finance").joinpath("static", path.rsplit("/", 1)[1]).read_bytes()
        assert response.headers["cache-control"] == "no-store"


def test_preview_is_reviewable_and_bound_to_its_person(panel):
    client, app, database, _, account_id = panel
    headers = login(client)
    payload = files("household_finance").joinpath("demo/household-demo.json").read_bytes()
    response = client.post("/api/import/preview", params={"account_id":account_id, "confirm_account_mapping":"true"},
                           content=payload, headers={**headers,"content-type":"application/json"})
    assert response.status_code == 200, response.json()
    preview = response.json()
    assert preview["counts"]["records"] == 15
    assert load_account_data(database, account_id)["records"] == []
    with TestClient(app, base_url=ORIGIN) as other:
        other_headers = login(other, "member-b")
        denied = other.post("/api/import/commit", json={"preview_id":preview["preview_id"]}, headers=other_headers)
        assert denied.status_code == 400
        assert load_account_data(database, account_id)["records"] == []
    committed = client.post("/api/import/commit", json={"preview_id":preview["preview_id"]}, headers=headers)
    assert committed.status_code == 200
    assert committed.json()["replayed"] is False
    repeated = client.post("/api/import/commit", json={"preview_id":preview["preview_id"]}, headers=headers)
    assert repeated.status_code == 200
    assert repeated.json()["receipt_id"] == committed.json()["receipt_id"]
    overview = client.get("/api/overview", params={"account_id":account_id,"as_of":"2030-11-21","days":30}).json()
    assert overview["synthetic_only"] is True
    assert overview["balance"]["amount_minor"] == "1000000"
    assert overview["lowest_balance_minor"] == "-345000"
    assert overview["top_up"]["amount_minor"] == "545000"
    assert overview["provisional"] is True


def test_rejected_inputs_do_not_echo_private_content(panel):
    client, _, database, _, account_id = panel
    headers = login(client)
    marker = "SYNTHETIC-PRIVATE-MARKER"
    invalid = client.post("/api/import/commit", json={"preview_id":{"private":marker}}, headers=headers)
    assert invalid.status_code == 400
    assert marker not in invalid.text
    params = {"account_id":account_id,"confirm_account_mapping":"true"}
    too_large = client.post("/api/import/preview", params=params, content=b" "*(2*1024*1024+1),
                            headers={**headers,"content-type":"application/json"})
    assert too_large.status_code == 413
    assert load_account_data(database, account_id)["records"] == []
    invalid_forecast = client.get("/api/overview", params={"account_id":account_id,"days":365000})
    assert invalid_forecast.status_code == 400


def test_password_change_revokes_existing_session_and_no_plaintext_is_saved(panel):
    client, _, _, settings, _ = panel
    login(client)
    path = WebSettings.from_env(settings, ENV).auth_file
    assert PASSWORD not in path.read_text()
    assert path.stat().st_mode & 0o077 == 0
    set_password(settings, "member-a", "Another-invented-test-password", environ=ENV)
    assert client.get("/api/accounts").status_code == 401


def test_demo_init_is_repeatable_and_does_not_import_into_real_accounts(storage):
    database, _ = storage
    first = _demo_init(database)
    repeated = _demo_init(database)
    assert first["account_id"] == repeated["account_id"]
    assert first["replayed"] is False and repeated["replayed"] is True
    with database.session() as session:
        session.add(Account(alias="An independently invented non-demo account"))
    with pytest.raises(ImportFailure, match="DEMO_REQUIRES_EMPTY_DATABASE"):
        _demo_init(database)


def test_web_config_and_accounts_fail_closed(tmp_path):
    settings = Settings.from_env({"HOUSEHOLD_FINANCE_DATA_DIR":str(tmp_path/"private")})
    with pytest.raises(ConfigurationError):
        WebSettings.from_env(settings, {"HOUSEHOLD_FINANCE_PUBLIC_ORIGIN":"http://finance.example.invalid"})
    with pytest.raises(AuthError):
        create_app(settings, environ=ENV)
    with pytest.raises(AuthError, match="AUTH_PASSWORD_LENGTH"):
        set_password(settings,"member-a","short",environ=ENV)


def test_demo_rejects_private_classification_even_in_an_existing_demo(storage):
    database, _ = storage
    demo = _demo_init(database)
    payload = json.loads(files("household_finance").joinpath("demo/household-demo.json").read_text())
    payload["data_classification"] = "private"
    payload["batch_id"] = "synthetic-payload-labelled-private"
    preview = preview_import(database, payload, demo["account_id"], "synthetic-reviewer",
                             confirm_account_mapping=True)
    commit_import(database, preview["preview_id"], "synthetic-reviewer")
    with pytest.raises(ImportFailure, match="DEMO_REQUIRES_EMPTY_DATABASE"):
        _demo_init(database)


def test_local_plan_shows_payments_without_balance_then_accepts_balance(panel):
    client, _, _, _, _ = panel
    headers = login(client)
    created = client.post("/api/accounts", json={"alias": "Påhittad räkningsplan"}, headers=headers)
    assert created.status_code == 201
    account_id = created.json()["id"]
    payload = json.loads(files("household_finance").joinpath("demo/household-demo.json").read_text())
    balances = [item for item in payload["collections"] if item["view_type"] == "balances"]
    payload["collections"] = [item for item in payload["collections"] if item["view_type"] != "balances"]
    payload["batch_id"] = "synthetic-plan-without-balance"
    params = {"account_id": account_id, "confirm_account_mapping": "true"}

    def import_payload():
        preview = client.post("/api/import/preview", params=params, json=payload, headers=headers)
        assert preview.status_code == 200
        result = client.post("/api/import/commit", json={"preview_id": preview.json()["preview_id"]}, headers=headers)
        assert result.status_code == 200

    import_payload()
    query = {"account_id": account_id, "as_of": "2030-11-21", "days": 30}
    response = client.get("/api/overview", params=query)
    assert response.status_code == 200
    overview = response.json()
    assert overview["view_mode"] == "payments_only"
    assert overview["balance"]["amount_minor"] is None
    assert overview["top_up"]["amount_minor"] is None
    assert all(row["balance_minor"] is None for row in overview["daily_forecast"])
    schedule = overview["payment_schedule"]
    assert schedule["total_outgoing_minor"] == "1345000"
    assert schedule["provisional"] is True
    due = next(row for row in schedule["daily"] if row["date"] == "2030-11-24")
    assert due["outgoing_minor"] == due["cumulative_outgoing_minor"] == "1345000"
    assert any(item["status"] == "booked" for item in overview["invoices"])

    payload["batch_id"] = "synthetic-plan-balance-added"
    payload["collections"] = balances
    import_payload()
    overview = client.get("/api/overview", params=query).json()
    assert overview["view_mode"] == "balance"
    assert overview["payment_schedule"] is None
    assert overview["balance"]["amount_minor"] == "1000000"
    assert overview["top_up"]["amount_minor"] == "545000"

def test_spending_report_is_private_and_classification_survives_import(panel):
    from household_finance.spending import import_booked
    client, _, database, _, _ = panel
    payload = {"version": 1, "account": {"alias":"synthetic-card", "kind":"card", "currency":"SEK"},
               "transactions":[{"source_id":"invented-001","merchant":"Invented Shop","booked_on":"2030-01-01",
                                "amount":"-12.34","currency":"SEK","type":"unknown"}]}
    import_booked(database,payload)
    assert client.get("/api/spending?month=2030-01").status_code == 401
    headers = login(client)
    response = client.get("/api/spending?month=2030-01")
    assert response.status_code == 200
    row = response.json()["rows"][0]
    assert row["amount_minor"] == "-1234" and row["event_type"] == "unknown"
    url = "/api/spending/" + row["id"] + "/classification"
    assert client.post(url,json={"event_type":"purchase","category":"Invented category"}).status_code == 403
    assert client.post(url,headers=headers,json={"event_type":"refund","category":None}).status_code == 400
    assert client.post(url,headers=headers,json={"event_type":"purchase","category":"Invented category"}).status_code == 200
    import_booked(database,payload)
    row = client.get("/api/spending?month=2030-01").json()["rows"][0]
    assert row["event_type"] == "purchase" and row["category"] == "Invented category"
    assert client.post(url,headers=headers,json={"event_type":None,"category":None}).status_code == 200
    assert client.get("/api/spending?month=2030-01").json()["rows"][0]["event_type"] == "unknown"
