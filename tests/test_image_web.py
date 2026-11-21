"""Private screenshot HTTP flow against both isolated database engines."""

import io
import logging
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from household_finance.auth import set_password
from household_finance.image_ingest import ImageStore
from household_finance.import_service import load_account_data
from household_finance.models import Account
from household_finance.web import create_app


ORIGIN = "https://finance.example.invalid"
ENV = {"HOUSEHOLD_FINANCE_PUBLIC_ORIGIN": ORIGIN}
PASSWORD = "Entirely-invented-image-test-password"
MARKER = "PRIVATE_MOBILE_TEST_MARKER"


def login(client, username="member-a"):
    response = client.post("/api/login", json={"username": username, "password": PASSWORD},
                           headers={"origin": ORIGIN, "x-household-request": "1"})
    assert response.status_code == 200
    return {"origin": ORIGIN, "x-household-request": "1", "x-csrf-token": response.json()["csrf"]}


@pytest.fixture
def image_panel(storage):
    database, settings = storage
    for name in ("member-a", "member-b"):
        set_password(settings, name, PASSWORD, environ=ENV)
    with database.session() as session:
        account = Account(alias="Invented image plan")
        session.add(account)
    calls = []

    def recognize(path, bank, view_type):
        calls.append((bank, view_type))
        return {"status": "ready", "text": MARKER, "warnings": ["OCR_REVIEW_REQUIRED"],
                "suggestions": [{"record_type": "invoice", "counterparty": MARKER,
                                 "reference": "000123451", "amount_minor": 300000,
                                 "currency": "SEK", "invoice_state": "unknown",
                                 "payment_state": "unknown"}]}

    store = ImageStore(settings, recognizer=recognize)
    app = create_app(settings, database=database, environ=ENV, image_store=store)
    raw = io.BytesIO()
    Image.new("RGB", (80, 120), "white").save(raw, format="PNG")
    with TestClient(app, base_url=ORIGIN) as client:
        yield client, app, database, account.id, raw.getvalue(), calls


def upload(client, headers, account_id, raw, *, bank="seb", **extra):
    params = {"bank": bank, "account_id": account_id, "source_user_alias": "member-a",
              "view_type": "invoices", **extra}
    return client.post("/api/image-import/jobs", params=params, content=raw,
                       headers={**headers, "content-type": "image/png"})


def reviewed(job, amount="300000"):
    return {"observed_at": job["captured_at"], "observation_confirmed": True,
            "review_confirmed": True, "confirm_account_mapping": True,
            "records": [{"client_id": "one", "decision": "new", "existing_record_id": None,
                         "linked_invoice_id": None, "linked_payment_id": None,
                         "record": {"record_type": "invoice", "counterparty": MARKER,
                                    "reference": "000123451", "amount_minor": amount,
                                    "currency": "SEK", "invoice_due_date": "2030-11-25",
                                    "invoice_state": "open", "payment_state": "not_scheduled"}}]}


@pytest.mark.parametrize("bank", ["seb", "nordea"])
def test_image_http_preview_commit_purge_replay_and_exact_reupload(image_panel, bank, caplog):
    client, app, database, account_id, raw, calls = image_panel
    headers = login(client)
    with caplog.at_level(logging.DEBUG):
        response = upload(client, headers, account_id, raw, bank=bank)
        assert response.status_code == 201, response.json()
        job = response.json()["job"]
        assert job["ocr"]["suggestions"][0]["amount_minor"] == "300000"
        assert "actor" not in job and "image_digest" not in job
        url = "/api/image-import/jobs/" + job["id"]
        image = client.get(url + "/image")
        assert image.status_code == 200 and image.headers["content-type"] == "image/png"
        assert "no-store" in image.headers["cache-control"]
        assert image.headers["x-content-type-options"] == "nosniff"
        assert client.get(url + "/candidates", params={"record_type": "invoice"}).json() == {"records": []}
        preview = client.post(url + "/preview", json=reviewed(job), headers=headers)
        assert preview.status_code == 200, preview.json()
        assert load_account_data(database, account_id)["records"] == []
        preview_id = preview.json()["preview_id"]
        assert preview.json()["collections"][0]["coverage"]["state"] == "partial"
        receipt = client.post(url + "/commit", json={"preview_id": preview_id}, headers=headers)
        assert receipt.status_code == 200 and receipt.json()["replayed"] is False
        assert client.get(url + "/image").status_code == 404
        assert list(app.state.image_jobs.directory.iterdir()) == []
        retry = client.post(url + "/commit", json={"preview_id": preview_id}, headers=headers)
        assert retry.status_code == 200 and retry.json()["replayed"] is True
        again = upload(client, headers, account_id, raw, bank=bank)
        assert again.status_code == 200 and again.json()["already_imported"] is True
    assert len(calls) == 1
    assert MARKER not in caplog.text
    rows = load_account_data(database, account_id)["records"]
    assert len(rows) == 1 and rows[0]["reference"] == "000123451"
    assert rows[0]["source"] == bank and rows[0]["amount_minor"] == 300000
    assert rows[0]["source_record_id"].startswith("local-image-v1:")


def test_image_routes_require_session_csrf_and_job_owner(image_panel):
    client, app, _, account_id, raw, _ = image_panel
    assert upload(client, {}, account_id, raw).status_code == 401
    headers = login(client)
    assert upload(client, {"origin": ORIGIN, "x-household-request": "1"}, account_id, raw).status_code == 403
    job = upload(client, headers, account_id, raw).json()["job"]
    url = "/api/image-import/jobs/" + job["id"]
    with TestClient(app, base_url=ORIGIN) as other:
        other_headers = login(other, "member-b")
        for suffix in ("", "/image", "/candidates?record_type=invoice"):
            assert other.get(url + suffix).status_code == 404
        assert other.post(url + "/preview", json=reviewed(job), headers=other_headers).status_code == 404
        assert other.delete(url, headers=other_headers).status_code == 404
    assert client.get(url + "/image").status_code == 200
    assert client.delete(url, headers=headers).status_code == 200
    assert client.get(url + "/image").status_code == 404


def test_only_latest_review_can_commit_and_cancel_purges_image(image_panel):
    client, app, database, account_id, raw, _ = image_panel
    headers = login(client)
    job = upload(client, headers, account_id, raw).json()["job"]
    url = "/api/image-import/jobs/" + job["id"]
    invalid = reviewed(job)
    invalid["review_confirmed"] = False
    assert client.post(url + "/preview", json=invalid, headers=headers).status_code == 400
    first = client.post(url + "/preview", json=reviewed(job), headers=headers).json()
    second = client.post(url + "/preview", json=reviewed(job, "350050"), headers=headers).json()
    bypass = client.post("/api/import/commit", json={"preview_id": first["preview_id"]}, headers=headers)
    assert bypass.status_code == 400
    assert bypass.json()["error"] == "IMAGE_PREVIEW_REQUIRES_IMAGE_ROUTE"
    rejected = client.post(url + "/commit", json={"preview_id": first["preview_id"]}, headers=headers)
    assert rejected.status_code == 400 and rejected.json()["error"] == "IMAGE_PREVIEW_MISMATCH"
    assert client.delete(url, headers=headers).status_code == 200
    cancelled = client.post(url + "/commit", json={"preview_id": second["preview_id"]}, headers=headers)
    assert cancelled.status_code == 409
    assert cancelled.json()["error"] == "IMAGE_JOB_EXPIRED"
    bypass = client.post("/api/import/commit", json={"preview_id": second["preview_id"]}, headers=headers)
    assert bypass.status_code == 400
    assert bypass.json()["error"] == "IMAGE_PREVIEW_REQUIRES_IMAGE_ROUTE"
    assert load_account_data(database, account_id)["records"] == []
    assert list(app.state.image_jobs.directory.iterdir()) == []


def test_image_http_rejects_bad_media_size_scope_and_expired_job(image_panel):
    client, app, database, account_id, raw, _ = image_panel
    headers = login(client)
    assert upload(client, headers, account_id, b"This is not an image").status_code == 400
    assert upload(client, headers, account_id, b"x" * (8 * 1024 * 1024 + 1)).status_code == 413
    assert upload(client, headers, account_id, raw, view_type="payments").json()["error"] == "IMAGE_SOURCE_ACCOUNT_REQUIRED"
    assert upload(client, headers, account_id, raw, bank="unsupported").status_code == 400
    request = client.post("/api/image-import/jobs", params={"bank": "seb", "account_id": account_id,
                          "source_user_alias": "member-a", "view_type": "invoices"}, content=raw,
                          headers={**headers, "content-type": "application/octet-stream"})
    assert request.status_code == 415
    job = upload(client, headers, account_id, raw).json()["job"]
    app.state.image_jobs.clock = lambda: datetime.now(UTC) + timedelta(minutes=31)
    assert client.get("/api/image-import/jobs/" + job["id"] + "/image").status_code == 404
    assert list(app.state.image_jobs.directory.iterdir()) == []
    assert load_account_data(database, account_id)["records"] == []
