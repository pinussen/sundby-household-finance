"""Managed upload keys and combined scopes; all inputs are independently invented."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib.resources import as_file, files
import json
import logging

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, select, text

from household_finance.database import create_database
from household_finance.import_models import CurrentRecord
from household_finance.import_service import load_account_data
from household_finance.migrations import upgrade_database
from household_finance import sync_service
from household_finance.sync_auto import scope_key
from household_finance.sync_keys import MASTER_FILENAME
from household_finance.sync_models import SyncDraft, SyncMatch, SyncState, UploadCapability
from household_finance.sync_schema import SyncError
from household_finance.sync_service import (
    commit_draft, get_draft, list_capabilities, preview_draft,
    replace_capability, reveal_capability, revoke_capability,
)
from household_finance.web import create_app
from test_sync_automatic import payload, upload
from test_sync_service import ACTOR, _account, _count, _issue, _payload, _review
from test_sync_upcoming import upcoming
from test_sync_web import CAPABILITIES, ORIGIN, PASSWORD, issue, login, sync_panel


def _both(database, account=None, **changes):
    return _issue(database, account, view_type="both", source_account_alias="invented-debit-account", **changes)


def _downgrade(database, revision):
    with as_file(files("household_finance").joinpath("alembic")) as path:
        config = Config()
        config.set_main_option("script_location", str(path).replace("%", "%%"))
        with database.engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, revision)


def test_recovery_reopens_without_plaintext_database_or_log_secrets(storage, caplog):
    database, settings = storage
    with caplog.at_level(logging.DEBUG):
        issued = _both(database, name="Invented shared browser")
        reopened = create_database(settings)
        try:
            recovered = reveal_capability(reopened, issued["capability"]["id"], ACTOR)
        finally:
            reopened.close()
    assert recovered == issued
    master_file = settings.data_dir / MASTER_FILENAME
    assert master_file.stat().st_mode & 0o777 == 0o600
    master = master_file.read_bytes()
    assert len(master) == 32
    metadata = issued["capability"]
    assert metadata["recoverable"] is True and metadata["last_used_at"] is None
    assert metadata["name"] == "Invented shared browser" and metadata["view_type"] == "both"
    assert metadata["replaced_by_id"] is None
    with database.session() as session:
        stored = session.get(UploadCapability, metadata["id"])
        assert stored.token_hash == sha256(issued["token"].encode()).hexdigest()
        assert issued["token"] not in repr(stored.__dict__)
        assert master.hex() not in repr(stored.__dict__)
        assert session.get(SyncState, 1).recovery_key_check is not None
    assert issued["token"] not in json.dumps(list_capabilities(database, ACTOR))
    assert issued["token"] not in caplog.text and master.hex() not in caplog.text


@pytest.mark.parametrize("damage", ["missing", "wrong", "permissions", "symlink"])
def test_unavailable_master_never_replaced_and_existing_auth_still_works(storage, damage):
    database, settings = storage
    issued = _both(database)
    account = issued["capability"]["account_id"]
    identifier = issued["capability"]["id"]
    path = settings.data_dir / MASTER_FILENAME
    original = path.read_bytes()
    if damage == "missing":
        path.unlink()
    elif damage == "wrong":
        path.write_bytes(b"x" * 32)
    elif damage == "permissions":
        path.chmod(0o644)
    else:
        target = settings.data_dir / "invented-other-secret"
        target.write_bytes(original)
        target.chmod(0o600)
        path.unlink()
        path.symlink_to(target)
    for operation in (
        lambda: reveal_capability(database, identifier, ACTOR),
        lambda: _both(database, account),
        lambda: replace_capability(database, identifier, {}, ACTOR),
    ):
        with pytest.raises(SyncError, match="^SYNC_KEY_UNAVAILABLE$"):
            operation()
    assert _count(database, UploadCapability) == 1
    assert list_capabilities(database, ACTOR)[0]["revoked_at"] is None
    assert upload(database, issued, payload())["summary"]["new"] == 1
    assert list_capabilities(database, ACTOR)[0]["last_used_at"] is not None
    if damage == "missing":
        assert not path.exists()
    elif damage == "wrong":
        assert path.read_bytes() == b"x" * 32
    elif damage == "permissions":
        assert path.stat().st_mode & 0o777 == 0o644
    else:
        assert path.is_symlink()
    revoke_capability(database, identifier, ACTOR)
    assert list_capabilities(database, ACTOR)[0]["revoked_at"] is not None


def test_sticky_master_check_survives_key_history_purge(storage, monkeypatch):
    database, settings = storage
    issued = _both(database)
    account = issued["capability"]["account_id"]
    future = datetime.now(UTC) + timedelta(days=99)
    monkeypatch.setattr(sync_service, "_now", lambda: future)
    sync_service.purge_expired(database)
    assert list_capabilities(database, ACTOR) == []
    (settings.data_dir / MASTER_FILENAME).unlink()
    with pytest.raises(SyncError, match="^SYNC_KEY_UNAVAILABLE$"):
        _both(database, account)
    assert not (settings.data_dir / MASTER_FILENAME).exists()


@pytest.mark.parametrize("invoice_alias", [None, "invented-old-invoice-scope"])
def test_combined_replacement_preserves_invoice_matching_alias_and_pending_drafts(storage, invoice_alias):
    database, _ = storage
    account = _account(database)
    old = _issue(database, account, source_account_alias=invoice_alias, name="Invented old connection")
    imported = upload(database, old, payload())
    pending = upload(database, old, _payload())
    with database.session() as session:
        old_scope = scope_key(session.get(UploadCapability, old["capability"]["id"]))
        match_before = [(row.scope_hash, row.record_id) for row in session.scalars(select(SyncMatch))]
    payment_alias = invoice_alias or "invented-new-debit-scope"
    replacement = replace_capability(database, old["capability"]["id"], {
        "source_account_alias": payment_alias, "name": "Invented combined connection",
    }, ACTOR)
    assert replacement["capability"]["invoice_source_account_alias"] == invoice_alias
    assert replacement["capability"]["source_account_alias"] == payment_alias
    assert replacement["capability"]["view_type"] == "both"
    assert upload(database, replacement, payload(later=2))["summary"]["unchanged"] == 1
    with database.session() as session:
        assert [(row.scope_hash, row.record_id) for row in session.scalars(select(SyncMatch))] == match_before
        assert match_before[0][0] == old_scope
    with database.session() as session:
        assert session.get(SyncDraft, imported["draft_id"]).resolved_view_type == "invoices"
    job = get_draft(database, pending["draft_id"], ACTOR)
    assert job["view_type"] == "invoices" and job["source_account_alias"] == invoice_alias
    preview = preview_draft(database, job["id"], _review(job), ACTOR)
    assert commit_draft(database, job["id"], preview["preview_id"], ACTOR)["counts"]["new"] == 1
    with pytest.raises(SyncError, match="^SYNC_AUTH_REQUIRED$"):
        upload(database, old, payload())
    assert reveal_capability(database, replacement["capability"]["id"], ACTOR)["token"] == replacement["token"]


def test_one_key_routes_all_legacy_invoice_versions_and_upcoming_payments(storage):
    database, _ = storage
    issued = _both(database)
    account = issued["capability"]["account_id"]
    legacy = _payload()
    legacy["observation"]["records"][0].update(
        displayed_date="2034-07-17", date_kind="bank_payment_date")
    first = upload(database, issued, legacy)
    assert set(first) == {"draft_id", "status", "replayed"}
    current = payload(later=1)
    current["observation"]["records"][0]["counterparty"] = legacy["observation"]["records"][0]["counterparty"]
    assert upload(database, issued, current)["summary"]["unchanged"] == 1
    paid = upcoming(later=2)
    paid["observation"]["records"][0]["counterparty"] = current["observation"]["records"][0]["counterparty"]
    result = upload(database, issued, paid)
    assert result["summary"]["new"] == 1
    assert upload(database, issued, paid) == {**result, "replayed": True}
    data = load_account_data(database, account)
    invoice = next(row for row in data["records"] if row["record_type"] == "invoice")
    payment = next(row for row in data["records"] if row["record_type"] == "payment")
    assert len(data["records"]) == 2 and payment["linked_invoice_id"] == invoice["record_id"]
    with database.session() as session:
        stored = session.get(SyncDraft, result["draft_id"])
        assert stored.resolved_view_type == "payments"
        assert stored.resolved_source_account_alias == "invented-debit-account"
    assert {collection["view_type"] for collection in data["collections"]} == {"invoices", "payments"}


def test_legacy_payment_key_replacement_keeps_payment_memory_and_rejects_scope_change(storage):
    database, _ = storage
    old = _issue(database, view_type="payments", source_account_alias="invented-payment-scope")
    upload(database, old, upcoming())
    with pytest.raises(SyncError, match="^SYNC_SCOPE_CHANGE_DENIED$"):
        replace_capability(database, old["capability"]["id"], {"source_account_alias": "invented-other"}, ACTOR)
    replacement = replace_capability(database, old["capability"]["id"], {}, ACTOR)
    assert replacement["capability"]["invoice_source_account_alias"] is None
    assert replacement["capability"]["source_account_alias"] == "invented-payment-scope"
    assert upload(database, replacement, upcoming(later=2))["summary"]["unchanged"] == 1
    assert _count(database, CurrentRecord) == _count(database, SyncMatch) == 1
    with pytest.raises(SyncError, match="^SYNC_SCOPE_CHANGE_DENIED$"):
        replace_capability(database, replacement["capability"]["id"], {"source_account_alias": None}, ACTOR)


def test_missing_account_alias_and_foreign_owner_cannot_replace_or_reveal(storage):
    database, _ = storage
    issued = _issue(database)
    identifier = issued["capability"]["id"]
    with pytest.raises(SyncError, match="^SYNC_SOURCE_ACCOUNT_REQUIRED$"):
        replace_capability(database, identifier, {}, ACTOR)
    for operation in (lambda: reveal_capability(database, identifier, "invented-other-owner"),
                      lambda: replace_capability(database, identifier, {}, "invented-other-owner")):
        with pytest.raises(SyncError, match="^SYNC_CAPABILITY_NOT_FOUND$"):
            operation()
    assert list_capabilities(database, "invented-other-owner") == []
    assert _count(database, UploadCapability) == 1
    scoped = _issue(database, issued["capability"]["account_id"], source_account_alias="invented-existing-account")
    with pytest.raises(SyncError, match="^SYNC_SCOPE_CHANGE_DENIED$"):
        replace_capability(database, scoped["capability"]["id"], {"source_account_alias": "invented-different-account"}, ACTOR)
    with pytest.raises(SyncError, match="^SYNC_INVALID_INPUT$"):
        _both(database, issued["capability"]["account_id"], invoice_source_account_alias="invented-different-account")
    assert _count(database, UploadCapability) == 2


def test_combined_payment_review_remembers_resolved_scope(storage):
    database, _ = storage
    issued = _both(database)
    account = issued["capability"]["account_id"]
    upload(database, issued, payload())
    invoice = load_account_data(database, account)["records"][0]
    received = upload(database, issued, upcoming(counterparty="Invented alternate display label"))
    assert received["summary"]["needs_review"] == 1
    job = get_draft(database, received["draft_id"], ACTOR)
    assert job["view_type"] == "payments" and job["source_account_alias"] == "invented-debit-account"
    assert job["review_reasons"] == {"1": "CROSS_VIEW_AMBIGUOUS"}
    reviewed = _review(job)
    reviewed["records"][0]["record"].update(payment_state="scheduled", bank_payment_date="2034-07-17")
    reviewed["records"][0]["linked_invoice_id"] = invoice["record_id"]
    preview = preview_draft(database, job["id"], reviewed, ACTOR)
    commit_draft(database, job["id"], preview["preview_id"], ACTOR)
    repeated = upload(database, issued, upcoming(later=3, counterparty="Invented alternate display label"))
    assert repeated["summary"] == dict(new=0, updated=0, unchanged=1, needs_review=0)
    assert upload(database, issued, payload(later=4))["summary"]["unchanged"] == 1
    assert _count(database, CurrentRecord) == _count(database, SyncMatch) == 2


def test_replacement_is_atomic_and_concurrent_retry_creates_one_successor(storage, monkeypatch):
    database, _ = storage
    old = _both(database)
    identifier = old["capability"]["id"]
    original = sync_service._new_capability
    def fail_after_creation(*args, **kwargs):
        original(*args, **kwargs)
        raise SyncError("INVENTED_REPLACEMENT_FAILURE")
    monkeypatch.setattr(sync_service, "_new_capability", fail_after_creation)
    with pytest.raises(SyncError, match="^INVENTED_REPLACEMENT_FAILURE$"):
        replace_capability(database, identifier, {}, ACTOR)
    assert _count(database, UploadCapability) == 1
    assert list_capabilities(database, ACTOR)[0]["revoked_at"] is None
    monkeypatch.setattr(sync_service, "_new_capability", original)
    def replace(_):
        try:
            return replace_capability(database, identifier, {}, ACTOR)
        except SyncError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(replace, range(2)))
    assert outcomes.count("SYNC_CAPABILITY_REPLACED") == 1
    successor = next(value for value in outcomes if isinstance(value, dict))
    rows = list_capabilities(database, ACTOR)
    assert len(rows) == 2 and sum(row["revoked_at"] is None for row in rows) == 1
    assert next(row for row in rows if row["id"] == identifier)["replaced_by_id"] == successor["capability"]["id"]


def test_replacement_at_active_limit_and_inactive_key_recovery_rules(storage, monkeypatch):
    database, _ = storage
    account = _account(database)
    issued = [_both(database, account) for _ in range(5)]
    replacement = replace_capability(database, issued[0]["capability"]["id"], {}, ACTOR)
    with pytest.raises(SyncError, match="^SYNC_CAPABILITY_LIMIT$"):
        _both(database, account)
    with pytest.raises(SyncError, match="^SYNC_CAPABILITY_INACTIVE$"):
        reveal_capability(database, issued[0]["capability"]["id"], ACTOR)
    later = datetime.now(UTC) + timedelta(days=91)
    monkeypatch.setattr(sync_service, "_now", lambda: later)
    with pytest.raises(SyncError, match="^SYNC_CAPABILITY_INACTIVE$"):
        reveal_capability(database, replacement["capability"]["id"], ACTOR)
    renewed = replace_capability(database, replacement["capability"]["id"], {}, ACTOR)
    assert renewed["capability"]["view_type"] == "both"
    assert reveal_capability(database, renewed["capability"]["id"], ACTOR)["token"] == renewed["token"]


def test_0005_upgrade_keeps_old_tokens_finances_drafts_and_matching(storage):
    database, settings = storage
    old = _issue(database, source_account_alias="invented-migration-scope")
    account = old["capability"]["account_id"]
    uploaded = upload(database, old, payload())
    pending = upload(database, old, _payload())
    finances = load_account_data(database, account)
    _downgrade(database, "0004_automatic_sync")
    assert "recovery_nonce" not in {column["name"] for column in inspect(database.engine).get_columns("upload_capabilities")}
    upgrade_database(database)
    assert load_account_data(database, account) == finances
    metadata = list_capabilities(database, ACTOR)[0]
    assert metadata["recoverable"] is False and metadata["last_used_at"] is not None
    with pytest.raises(SyncError, match="^SYNC_KEY_NOT_RECOVERABLE$"):
        reveal_capability(database, metadata["id"], ACTOR)
    assert upload(database, old, payload(later=3))["summary"]["unchanged"] == 1
    with database.session() as session:
        assert session.get(SyncDraft, uploaded["draft_id"]).status == "committed"
    job = get_draft(database, pending["draft_id"], ACTOR)
    assert job["view_type"] == "invoices" and job["source_account_alias"] == "invented-migration-scope"
    preview = preview_draft(database, job["id"], _review(job), ACTOR)
    commit_draft(database, job["id"], preview["preview_id"], ACTOR)
    replacement = replace_capability(database, old["capability"]["id"], {}, ACTOR)
    assert replacement["capability"]["recoverable"] is True
    assert replacement["capability"]["invoice_source_account_alias"] == "invented-migration-scope"
    assert (settings.data_dir / MASTER_FILENAME).stat().st_mode & 0o777 == 0o600
    with database.session() as session:
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == "0010_learned_spending_rules"
    if database.engine.dialect.name == "sqlite":
        with database.engine.connect() as connection:
            assert list(connection.execute(text("PRAGMA foreign_key_check"))) == []


def test_payment_fallback_never_merges_another_source_account(storage):
    database, _ = storage
    account = _account(database)
    first = _issue(database, account, view_type="payments", source_account_alias="invented-debit-one")
    second = _issue(database, account, view_type="payments", source_account_alias="invented-debit-two")
    assert upload(database, first, upcoming())["summary"]["new"] == 1
    with pytest.raises(SyncError, match="^SOURCE_ACCOUNT_SCOPE_CONFLICT$"):
        upload(database, second, upcoming(later=2))
    assert _count(database, CurrentRecord) == _count(database, SyncMatch) == 1
    assert upload(database, first, upcoming(later=3))["summary"]["unchanged"] == 1
    with pytest.raises(SyncError, match="^SOURCE_ACCOUNT_SCOPE_CONFLICT$"):
        upload(database, second, upcoming(later=4))


def test_concrete_capture_omissions_and_pending_review_survive_into_collections(storage):
    database, _ = storage
    issued = _both(database)
    value = payload(2)
    value["observation"]["warnings"] = ["TRUNCATED"]
    value["observation"]["diagnostics"].update(truncated=True, rejected_rows=2)
    value["observation"]["records"][1].update(displayed_date=None, date_kind="unknown")
    received = upload(database, issued, value)
    assert received["summary"]["new"] == received["summary"]["needs_review"] == 1
    collection = load_account_data(database, issued["capability"]["account_id"])["collections"][0]
    assert {"TRUNCATED", "ROWS_REJECTED", "IMPORT_REVIEW_PENDING"} <= set(collection["warnings"])
    job = get_draft(database, received["draft_id"], ACTOR)
    assert job["view_type"] == "invoices" and job["source_account_alias"] is None
    preview = preview_draft(database, job["id"], _review(job), ACTOR)
    commit_draft(database, job["id"], preview["preview_id"], ACTOR)
    collection = load_account_data(database, issued["capability"]["account_id"])["collections"][0]
    assert {"TRUNCATED", "ROWS_REJECTED"} <= set(collection["warnings"])


def test_key_http_reveal_and_replace_require_owner_csrf_and_bounded_body(sync_panel):
    client, sender, app, database, account = sync_panel
    headers = login(client)
    issued = issue(client, headers, account, view_type="both", source_account_alias="invented-http-account", name="Invented browser")
    path = f"{CAPABILITIES}/{issued['capability']['id']}"
    response = client.post(path + "/reveal", json={}, headers=headers)
    assert response.status_code == 200 and response.json() == issued
    assert response.headers["cache-control"] == "no-store"
    for endpoint in ("reveal", "replace"):
        assert client.post(f"{path}/{endpoint}", json={}, headers={"origin": ORIGIN, "x-household-request": "1"}).status_code == 403
        assert client.post(f"{path}/{endpoint}", json={}, headers={**headers, "origin": "https://invented-wrong.invalid"}).status_code == 403
        assert sender.post(f"{path}/{endpoint}", json={}, headers={"authorization": f"Bearer {issued['token']}"}).status_code == 401
        assert client.post(f"{path}/{endpoint}", json={"token": "invented-forbidden"}, headers=headers).status_code == 400
        assert client.post(f"{path}/{endpoint}", content=" " * 8193,
                           headers={**headers, "content-type": "application/json"}).status_code == 413
    other_headers = login(sender, "member-b")
    assert sender.get(CAPABILITIES).json()["capabilities"] == []
    assert sender.post(path + "/reveal", json={}, headers=other_headers).status_code == 404
    assert sender.post(path + "/replace", json={}, headers=other_headers).status_code == 404
    replaced = client.post(path + "/replace", json={"name": "Invented successor"}, headers=headers)
    assert replaced.status_code == 201
    assert replaced.json()["capability"]["name"] == "Invented successor"
    assert client.post(path + "/replace", json={}, headers=headers).json() == {"error": "SYNC_CAPABILITY_REPLACED"}
    assert client.post(path + "/reveal", json={}, headers=headers).json() == {"error": "SYNC_CAPABILITY_INACTIVE"}


def test_new_secret_endpoints_refuse_local_plain_http(sync_panel, storage):
    client, _sender, _app, database, account = sync_panel
    headers = login(client)
    issued = issue(client, headers, account)
    settings = storage[1]
    origin = "http://127.0.0.1:8000"
    app = create_app(settings, database=database, environ={"HOUSEHOLD_FINANCE_PUBLIC_ORIGIN": origin})
    with TestClient(app, base_url=origin) as local:
        login_headers = {"origin": origin, "x-household-request": "1"}
        response = local.post("/api/login", json={"username": "member-a", "password": PASSWORD}, headers=login_headers)
        secure_headers = {**login_headers, "x-csrf-token": response.json()["csrf"]}
        path = f"{CAPABILITIES}/{issued['capability']['id']}"
        for action in ("reveal", "replace"):
            reply = local.post(f"{path}/{action}", json={}, headers=secure_headers)
            assert reply.status_code == 403 and reply.json() == {"error": "SYNC_HTTPS_REQUIRED"}
